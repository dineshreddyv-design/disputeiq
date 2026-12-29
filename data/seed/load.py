"""Load synthetic seed data. Idempotent: running it twice leaves the same data.

Rows carry fixed ids and are upserted (session.merge). Audit events can never be updated or
deleted, so a seed audit event is only inserted if one with the same case + action is not there yet.

Run:  .\\scripts\\seed.ps1   (or  python -m data.seed.load)
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from data.seed.generate import build
from services.api.models import AuditEvent, Dispute, Instrument, Member, Merchant, Transaction


def load(session: Session) -> dict[str, int]:
    data = build()
    groups = (
        data.members,
        data.merchants,
        data.instruments,
        data.transactions,
        data.disputes,
    )
    for group in groups:  # parents before children (foreign keys)
        model = type(group[0])
        with session.no_autoflush:
            # Load existing rows once: new rows are added, existing ones merged in memory.
            existing = {row.id for row in session.scalars(select(model))}
            for obj in group:
                if obj.id in existing:
                    session.merge(obj)
                else:
                    session.add(obj)
        session.flush()

    for ev in data.audit_events:
        exists = session.scalar(
            select(AuditEvent.id).where(
                AuditEvent.case_id == ev.case_id, AuditEvent.action == ev.action
            )
        )
        if exists is None:
            session.add(ev)
    session.commit()
    return counts(session)


def counts(session: Session) -> dict[str, int]:
    models = (Member, Merchant, Instrument, Transaction, Dispute, AuditEvent)
    return {m.__tablename__: session.query(m).count() for m in models}


def main() -> None:
    from data.seed.demo_late_cases import load_late_cases
    from services.api.db import SessionLocal

    with SessionLocal() as session:
        for table, n in load(session).items():
            print(f"  {table:<14}{n:>5}")
        print(f"  late demo cases added: {load_late_cases(session)}")


if __name__ == "__main__":
    main()
