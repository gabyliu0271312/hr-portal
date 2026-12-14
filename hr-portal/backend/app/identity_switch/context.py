from dataclasses import replace
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.identity_switch.service import SwitchCall, current_switch, validate_session
from app.performance.models import PerformanceIdentityLink
from app.users.models import User


async def load_switched_target(db, employee):
    from app.auth.performance_employee import eligible_employee_identities, login_allowed, trusted_portal_user
    from app.core.deps import user_has_op
    from app.performance.auth_context import (
        PERFORMANCE_PORTAL_ADMIN_PERMISSIONS, PerformanceAccessContext, load_active_authorization,
        performance_feishu_context,
    )

    employee_no = employee["employee_no"]
    try:
        roster, eligible = eligible_employee_identities()
    except HTTPException as exc:
        if exc.status_code != 503:
            raise
    else:
        person = (await db.execute(eligible.where(roster.c.employee_no == employee_no))).one_or_none()
        if person is not None:
            return await performance_feishu_context(db, person, await trusted_portal_user(db, person))

    portal_id = await db.scalar(select(PerformanceIdentityLink.portal_user_id).where(
        PerformanceIdentityLink.employee_no == employee_no, PerformanceIdentityLink.is_active.is_(True),
    ))
    target = await db.get(User, portal_id) if portal_id else None
    grants, permissions = (), ()
    entries = ("performance.app",)
    if target and login_allowed(target):
        grants, permissions = await load_active_authorization(db, "PORTAL_USER", target.id)
        if await user_has_op(target, db, "performance.admin", "V"):
            entries += ("performance.admin",)
            permissions = tuple(dict.fromkeys((*permissions, *PERFORMANCE_PORTAL_ADMIN_PERMISSIONS)))
    else:
        target = None
    return PerformanceAccessContext(
        subject_type="PORTAL_USER" if target else "EMPLOYEE", subject_id=target.id if target else 0,
        display_name=employee["display_name"], account_type=None,
        portal_entry_permissions=entries, role_grants=grants, permission_codes=permissions,
        effective_employee_no=employee_no,
    )


async def reload_switched_target(db, call):
    from datetime import UTC, datetime

    from app.auth.performance_employee import login_allowed
    from app.identity_switch.models import IdentitySwitchSession
    from app.identity_switch.service import can_switch, find_employee, get_setting

    setting = await get_setting(db, lock=True, shared=True)
    session = await db.get(IdentitySwitchSession, call.session_id, populate_existing=True)
    operator = await db.get(User, call.operator_user_id, populate_existing=True)
    if (session is None or session.operator_user_id != call.operator_user_id
            or session.target_employee_no != call.employee_no or session.revoked_at is not None
            or session.expires_at <= datetime.now(UTC) or operator is None or not login_allowed(operator)):
        raise HTTPException(403, "REMINDER_OWNER_FORBIDDEN")
    if not await can_switch(db, operator, setting) or (
        operator.id != setting.admin_operator_user_id and session.generation != setting.generation
    ):
        raise HTTPException(403, "REMINDER_OWNER_FORBIDDEN")
    target = await load_switched_target(db, await find_employee(db, call.employee_no))
    return replace(target, operator_user_id=operator.id, switch_session_id=session.id, can_switch_to_portal=False)


async def switched_context(db, user, secret, request):
    session, employee = await validate_session(db, user, secret)
    context = await load_switched_target(db, employee)
    call = SwitchCall(session.id, user.id, employee["employee_no"],
                      request.headers.get("X-App-Switch-Request", str(uuid4()))[:64], request.url.path[:256])
    current_switch.set(call)
    return replace(context, operator_user_id=user.id, switch_session_id=session.id, can_switch_to_portal=False)
