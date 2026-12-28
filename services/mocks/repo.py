"""Read-only access to seeded transactions for the mocks."""

from collections.abc import Collection

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from services.api.enums import InstrumentType
from services.api.models import Instrument, Member, Transaction


def member_transactions(
    session: Session, member_id: int, types: Collection[InstrumentType]
) -> list[Transaction]:
    """Newest first. 404 if the member does not exist."""
    if session.get(Member, member_id) is None:
        raise HTTPException(status_code=404, detail="member not found")
    stmt = (
        select(Transaction)
        .join(Instrument)
        .where(Instrument.member_id == member_id, Instrument.type.in_(list(types)))
        .options(joinedload(Transaction.instrument), joinedload(Transaction.merchant))
        .order_by(Transaction.txn_date.desc(), Transaction.id.desc())
    )
    return list(session.scalars(stmt))
