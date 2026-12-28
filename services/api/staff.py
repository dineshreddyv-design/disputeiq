"""Demo staff sign-in for the bank workbench (no real login in the MVP).

The web app sends the chosen demo person in the `X-Demo-Staff` header (e.g. "analyst:a.rao").
The API accepts only people listed in services/rules/config/review.yaml, and checks their role.
"""

from typing import Annotated

from fastapi import Depends, Header

from services.api.cases.service import CaseError
from services.rules.config_loader import ReviewConfig, StaffMember, StaffRole, review_config

STAFF_HEADER = "X-Demo-Staff"


def get_review_config() -> ReviewConfig:
    return review_config()


def current_staff(
    config: Annotated[ReviewConfig, Depends(get_review_config)],
    x_demo_staff: Annotated[str | None, Header()] = None,
) -> StaffMember:
    staff = config.staff_by_id(x_demo_staff or "")
    if staff is None:
        raise CaseError("SIGN_IN_REQUIRED", "Sign in as a demo staff member.", status=401)
    return staff


def current_analyst(staff: Annotated[StaffMember, Depends(current_staff)]) -> StaffMember:
    if staff.role is not StaffRole.ANALYST:
        raise CaseError("ANALYSTS_ONLY", "Only analysts can decide cases.", status=403)
    return staff
