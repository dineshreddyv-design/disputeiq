"""Audit log repository: the only way application code writes audit events, and it only appends.

Two guards keep the log append-only:
1. Database triggers (migration 0001) reject UPDATE and DELETE on audit_events.
2. A session hook rejects any flush that modifies or deletes an AuditEvent, so bugs fail fast.
"""

from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

from services.api.enums import ActorType
from services.api.models import AuditEvent


class AuditLogImmutableError(RuntimeError):
    pass


def record_event(
    session: Session,
    *,
    actor_type: ActorType,
    actor_id: str,
    action: str,
    case_id: str | None = None,
    inputs: dict[str, Any] | None = None,
    outputs: dict[str, Any] | None = None,
    rationale: str | None = None,
) -> AuditEvent:
    """Append one audit event. The caller commits."""
    ev = AuditEvent(
        case_id=case_id,
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        inputs=inputs or {},
        outputs=outputs or {},
        rationale=rationale,
    )
    session.add(ev)
    return ev


@event.listens_for(Session, "before_flush")
def _block_audit_changes(session: Session, _ctx: object, _instances: object) -> None:
    for obj in session.dirty:
        if isinstance(obj, AuditEvent) and session.is_modified(obj):
            raise AuditLogImmutableError("audit events cannot be updated")
    for obj in session.deleted:
        if isinstance(obj, AuditEvent):
            raise AuditLogImmutableError("audit events cannot be deleted")
