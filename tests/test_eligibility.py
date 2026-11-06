"""Dispute eligibility rule: every outcome and window boundary, using the real config."""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from services.api.enums import DisputeState, InstrumentType, RefundStatus, TxnStatus
from services.rules.config_loader import EligibilityConfig, eligibility_config
from services.rules.eligibility import (
    Eligibility,
    TxnFacts,
    decide_eligibility,
    is_active_case,
)

TODAY = date(2026, 11, 6)
CFG = eligibility_config()

BASE = TxnFacts(
    instrument_type=InstrumentType.UPI,
    txn_date=TODAY,
    status=TxnStatus.SETTLED,
    refund_status=RefundStatus.NONE,
    refunded_on=None,
    open_case_id=None,
)


def decide(**changes: object) -> Eligibility:
    return decide_eligibility(replace(BASE, **changes), TODAY, CFG).status


def test_config_has_a_window_for_every_instrument_type() -> None:
    assert set(CFG.dispute_window_days) == set(InstrumentType)
    assert all(days > 0 for days in CFG.dispute_window_days.values())


def test_settled_recent_transaction_is_eligible() -> None:
    assert decide() is Eligibility.ELIGIBLE


@pytest.mark.parametrize("refund", [RefundStatus.PENDING, RefundStatus.PARTIAL])
def test_pending_or_partial_refund_is_still_eligible(refund: RefundStatus) -> None:
    assert decide(refund_status=refund) is Eligibility.ELIGIBLE


def test_failed_payment_is_eligible() -> None:
    assert decide(status=TxnStatus.FAILED) is Eligibility.ELIGIBLE


def test_full_refund_is_refunded_with_date() -> None:
    result = decide_eligibility(
        replace(BASE, refund_status=RefundStatus.FULL, refunded_on=date(2026, 11, 4)), TODAY, CFG
    )
    assert result.status is Eligibility.REFUNDED
    assert result.refunded_on == date(2026, 11, 4)


def test_reversed_counts_as_refunded() -> None:
    assert decide(status=TxnStatus.REVERSED) is Eligibility.REFUNDED


def test_open_dispute_wins_and_carries_case_id() -> None:
    result = decide_eligibility(
        replace(BASE, open_case_id="DSP-2026-000001", refund_status=RefundStatus.FULL), TODAY, CFG
    )
    assert result.status is Eligibility.DISPUTE_OPEN
    assert result.case_id == "DSP-2026-000001"


def test_authorised_only_is_not_settled() -> None:
    assert decide(status=TxnStatus.AUTHORIZED) is Eligibility.NOT_SETTLED


@pytest.mark.parametrize("instrument", list(InstrumentType))
def test_window_boundary_per_instrument(instrument: InstrumentType) -> None:
    window = CFG.window_for(instrument)
    last_ok = TODAY - timedelta(days=window)
    assert decide(instrument_type=instrument, txn_date=last_ok) is Eligibility.ELIGIBLE
    assert (
        decide(instrument_type=instrument, txn_date=last_ok - timedelta(days=1))
        is Eligibility.TOO_OLD
    )


def test_old_refund_is_still_shown_as_refunded() -> None:
    old = TODAY - timedelta(days=CFG.window_for(InstrumentType.UPI) + 10)
    assert decide(txn_date=old, refund_status=RefundStatus.FULL) is Eligibility.REFUNDED


def test_windows_are_read_from_config_not_hard_coded() -> None:
    tight = EligibilityConfig(dispute_window_days={t: 1 for t in InstrumentType})
    facts = replace(BASE, txn_date=TODAY - timedelta(days=2))
    assert decide_eligibility(facts, TODAY, tight).status is Eligibility.TOO_OLD
    assert decide_eligibility(facts, TODAY, CFG).status is Eligibility.ELIGIBLE


@pytest.mark.parametrize("state", list(DisputeState))
def test_only_closed_or_withdrawn_cases_stop_blocking(state: DisputeState) -> None:
    finished = state in (DisputeState.CLOSED, DisputeState.WITHDRAWN)
    assert is_active_case(state) is not finished
