"""Serialize money decisions per member, portably (SQLite and Postgres).

`lock_member` writes to the member's own row without changing it. On Postgres that takes a row lock;
on SQLite it takes the database write lock. Either way, a second credit check or withdrawal for the
same member waits until the first one commits, and then sees its result. Hold it briefly: commit
or roll back soon after.
"""

from sqlalchemy import update
from sqlalchemy.orm import Session

from services.api.models import Member


def lock_member(session: Session, member_id: int) -> None:
    session.execute(
        update(Member)
        .where(Member.id == member_id)
        .values(display_name=Member.display_name)
        .execution_options(synchronize_session=False)
    )
