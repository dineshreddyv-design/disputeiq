"""The hourly deadline check (CLAUDE.md "TAT clock").

    .\\.venv\\Scripts\\python -m services.scheduler.tat_job          # keeps running (up.ps1)
    .\\.venv\\Scripts\\python -m services.scheduler.tat_job --once   # one check, then stop

Each round:
1. Marks every open case past its resolve-by date, once, in the audit log (TAT_BREACHED).
2. Asks payments for the compensation on late cases that were approved. Above the automatic limit,
   or with automatic resolution switched off, it flags the case for an analyst instead.
It never posts money itself. Running it twice, or two at once, pays once (payments' key per case).
"""

import argparse
import logging
import time
from dataclasses import dataclass, field
from datetime import date

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from services.api.audit import record_event
from services.api.cases.compensation import CompensationStatus, compensation_view, unpaid_cases
from services.api.cases.state_machine import DECIDED_STATES
from services.api.db import SessionLocal
from services.api.enums import ActorType, CreditType
from services.api.locks import lock_member
from services.api.models import AuditEvent, Dispute
from services.http import service_client
from services.payments.client import HttpPaymentsClient, PaymentsClient
from services.rules.compensation import late_days
from services.rules.config_loader import (
    CompensationConfig,
    automation_config,
    compensation_config,
)
from services.settings import get_settings

ACTOR = "tat-job"
log = logging.getLogger("disputeiq.tat")


@dataclass
class RoundResult:
    breached: list[str] = field(default_factory=list)
    paid: list[str] = field(default_factory=list)
    flagged: list[str] = field(default_factory=list)  # newly waiting for an analyst
    failed: list[str] = field(default_factory=list)  # not finished: try again sooner


def run_once(
    factory: sessionmaker[Session],
    payments: PaymentsClient,
    today: date,
    config: CompensationConfig,
    *,
    automatic: bool,
) -> RoundResult:
    result = RoundResult()
    with factory() as session:
        late = list(
            session.scalars(
                select(Dispute.case_id)
                .where(Dispute.tat_due_date < today, Dispute.state.not_in(DECIDED_STATES))
                .order_by(Dispute.id)
            )
        )
        unpaid = [d.case_id for d in unpaid_cases(session, config)]
    for case_id in late:
        with factory() as session:
            if _mark_breached(session, case_id, today):
                result.breached.append(case_id)
    for case_id in unpaid:
        try:
            with factory() as session:
                _settle(session, case_id, payments, today, config, automatic, result)
        except Exception:  # noqa: BLE001 - one bad case must not stop the others
            log.exception("compensation for %s failed", case_id)
            result.failed.append(case_id)
    return result


def _locked(session: Session, case_id: str) -> Dispute:
    """The case, holding its member's lock, so two jobs can't both write a once-only event."""
    member_id = session.scalar(select(Dispute.member_id).where(Dispute.case_id == case_id))
    lock_member(session, member_id)
    session.expire_all()
    return session.scalars(select(Dispute).where(Dispute.case_id == case_id)).one()


def _not_yet(session: Session, case_id: str, action: str) -> bool:
    found = session.scalar(
        select(AuditEvent.id)
        .where(AuditEvent.case_id == case_id, AuditEvent.action == action)
        .limit(1)
    )
    return found is None


def _mark_breached(session: Session, case_id: str, today: date) -> bool:
    if not _not_yet(session, case_id, "TAT_BREACHED"):  # cheap check first, without the lock
        return False
    dispute = _locked(session, case_id)
    if dispute.state in DECIDED_STATES or not _not_yet(session, case_id, "TAT_BREACHED"):
        session.rollback()
        return False
    record_event(
        session,
        case_id=case_id,
        actor_type=ActorType.SYSTEM,
        actor_id=ACTOR,
        action="TAT_BREACHED",
        inputs={"tat_due_date": dispute.tat_due_date.isoformat(), "today": today.isoformat()},
        outputs={"late_days": late_days(dispute.tat_due_date, today)},
        rationale="The case is past its resolve-by date",
    )
    session.commit()
    return True


def _settle(
    session: Session,
    case_id: str,
    payments: PaymentsClient,
    today: date,
    config: CompensationConfig,
    automatic: bool,
    result: RoundResult,
) -> None:
    dispute = session.scalars(select(Dispute).where(Dispute.case_id == case_id)).one()
    view = compensation_view(session, dispute, today, config, automatic=automatic)
    if view is None or view.status is CompensationStatus.PAID:
        return
    if view.status is CompensationStatus.NEEDS_ANALYST:
        if _flag(session, case_id, view.late_days, view.amount_paise):
            result.flagged.append(case_id)
        return
    session.rollback()  # hold nothing open while payments works
    try:
        answer = payments.request_credit(
            {
                "case_id": case_id,
                "credit_type": CreditType.TAT_COMPENSATION.value,
                "amount_paise": view.amount_paise,
                "requested_by_type": ActorType.SYSTEM.value,
                "requested_by": ACTOR,
                "rationale": f"Resolved {view.late_days} day(s) after the resolve-by date",
            }
        )
    except httpx.HTTPError as exc:
        log.warning("payments unreachable for %s: %s", case_id, type(exc).__name__)
        result.failed.append(case_id)
        return
    if answer["outcome"] == "POSTED":
        result.paid.append(case_id)
    elif answer["outcome"] == "PENDING":
        result.failed.append(case_id)
    else:  # e.g. today's budget is used up: the next rounds ask again
        log.warning("payments refused compensation for %s: %s", case_id, answer["reasons"])


def _flag(session: Session, case_id: str, days: int, amount_paise: int) -> bool:
    if not _not_yet(session, case_id, "COMPENSATION_NEEDS_APPROVAL"):
        return False
    _locked(session, case_id)
    if not _not_yet(session, case_id, "COMPENSATION_NEEDS_APPROVAL"):
        session.rollback()
        return False
    record_event(
        session,
        case_id=case_id,
        actor_type=ActorType.SYSTEM,
        actor_id=ACTOR,
        action="COMPENSATION_NEEDS_APPROVAL",
        outputs={"late_days": days, "amount_paise": amount_paise},
        rationale="Above the automatic limit, or automatic resolution is off",
    )
    session.commit()
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="check once and stop")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings, config = get_settings(), compensation_config()
    with service_client(settings.payments_url, 30.0) as http:
        payments = HttpPaymentsClient(http)
        while True:
            wait = config.check_every_minutes
            try:
                r = run_once(SessionLocal, payments, settings.today(), config,
                             automatic=automation_config().auto_resolution)  # fmt: skip
                log.info("late: %s | compensated: %s | for an analyst: %s | to retry: %s",
                         r.breached, r.paid, r.flagged, r.failed)  # fmt: skip
                if r.failed:
                    wait = config.retry_after_failure_minutes
            except Exception:  # noqa: BLE001 - e.g. database busy: keep the job alive
                log.exception("deadline check failed")
                wait = config.retry_after_failure_minutes
            if args.once:
                return
            time.sleep(wait * 60)


if __name__ == "__main__":
    main()
