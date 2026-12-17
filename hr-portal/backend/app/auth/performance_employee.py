"""Bind only same-app contact lookup evidence to a unique live employee."""
import asyncio
import hmac
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
from fastapi import HTTPException
from sqlalchemy import BigInteger, Column, DateTime, String, Table, UniqueConstraint, case, cast, delete, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.core.db import Base

from app.core.config import settings
from app.data.employee_roster_contract import EmployeeRosterContractError, employee_roster_table, require_employee_roster_columns
from app.integrations.feishu.feishu_client import FeishuClientError, get_performance_feishu_client
from app.performance.models import PerformanceIdentityLink
from app.users.models import User


DIRECTORY = Table("performance_feishu_directory", Base.metadata,
                  Column("app_id", String(128), primary_key=True), Column("roster_id", BigInteger, primary_key=True),
                  Column("open_id_hash", String(64), nullable=False), Column("roster_binding", String(64), nullable=False),
                  Column("verified_until", DateTime(timezone=True), nullable=False),
                  UniqueConstraint("app_id", "open_id_hash", name="uq_perf_directory_open_id"))
REFRESH = Table("performance_feishu_directory_refresh", Base.metadata,
                Column("app_id", String(128), primary_key=True), Column("lease", String(32), nullable=False),
                Column("retry_after", DateTime(timezone=True), nullable=False))


def employee_identity_roster():
    try:
        table = employee_roster_table()
        cols = require_employee_roster_columns(table, ("employee_no", "display_name", "employment_status"))
    except EmployeeRosterContractError:
        raise HTTPException(503, "绩效员工身份源不可用") from None
    if "id" not in table.c or not {"corporate_email", "mobile_phone"}.intersection(table.c.keys()):
        raise HTTPException(503, "绩效员工身份源不可用")
    mobile = func.trim(cast(table.c.get("mobile_phone", literal(None)), String))
    mobile = case(((func.length(mobile) == 14) & (mobile.like("+86%")), func.substr(mobile, 4)), else_=mobile)
    return select(table.c.id, func.trim(cast(cols["employee_no"], String)).label("employee_no"), cols["display_name"].label("name"),
                  cols["employment_status"].label("status"), func.lower(func.trim(table.c.get("corporate_email", literal(None)))).label("email"),
                  mobile.label("mobile")).subquery()


def _binding(person):
    data = json.dumps([settings.PERFORMANCE_FEISHU_APP_ID, person.id, person.employee_no, person.email, person.mobile], ensure_ascii=True)
    return hmac.digest(settings.JWT_SECRET.encode(), data.encode(), "sha256").hex()


def _denied():
    return HTTPException(403, "未能唯一匹配在职员工")


def eligible_employee_identities():
    roster = employee_identity_roster()
    other = roster.alias()
    identity_conflict = select(other.c.id).where(other.c.id != roster.c.id, or_(
        other.c.employee_no == roster.c.employee_no,
        (roster.c.email != "") & (other.c.email == roster.c.email),
        (roster.c.mobile != "") & (other.c.mobile == roster.c.mobile),
    )).exists()
    return roster, select(roster).where(
        roster.c.employee_no != "", roster.c.status == "在职",
        or_(roster.c.email != "", roster.c.mobile != ""), ~identity_conflict,
    )


async def live_employee(db, roster_id, binding=None):
    roster, eligible = eligible_employee_identities()
    person = (await db.execute(eligible.where(roster.c.id == roster_id))).one_or_none()
    if not person or (binding is not None and not hmac.compare_digest(binding, _binding(person))):
        raise _denied()
    return person


def _open_hash(open_id):
    return hmac.digest(settings.JWT_SECRET.encode(), f"{settings.PERFORMANCE_FEISHU_APP_ID}\0{open_id}".encode(), "sha256").hex()


def _session_binding(row):
    return hmac.digest(settings.JWT_SECRET.encode(), (row.roster_binding + row.open_id_hash).encode(), "sha256").hex()


def _directory_query():
    return select(DIRECTORY).where(DIRECTORY.c.app_id == settings.PERFORMANCE_FEISHU_APP_ID,
                                   DIRECTORY.c.verified_until > datetime.now(UTC))


async def session_employee(db, roster_id, binding):
    row = (await db.execute(_directory_query().where(DIRECTORY.c.roster_id == roster_id))).one_or_none()
    if row is None or not hmac.compare_digest(binding, _session_binding(row)):
        raise _denied()
    return await live_employee(db, roster_id, row.roster_binding)


async def match_open_id(db, open_id):
    row = (await db.execute(_directory_query().where(DIRECTORY.c.open_id_hash == _open_hash(open_id)))).one_or_none()
    if row is None:
        raise _denied()
    person = await live_employee(db, row.roster_id, row.roster_binding)
    return person, _session_binding(row)


async def refresh_directory(db):
    from app.auth.performance_feishu_oauth import require_app
    from app.identity_switch.service import current_switch
    if current_switch.get() is not None:
        raise HTTPException(403, "模拟身份不可刷新员工索引")
    require_app()
    app_id, lease, now = settings.PERFORMANCE_FEISHU_APP_ID, uuid4().hex, datetime.now(UTC)
    claim = insert(REFRESH).values(app_id=app_id, lease=lease, retry_after=now + timedelta(minutes=15))
    claimed = await db.scalar(claim.on_conflict_do_update(index_elements=[REFRESH.c.app_id],
        set_={"lease": lease, "retry_after": claim.excluded.retry_after}, where=REFRESH.c.retry_after <= now).returning(REFRESH.c.lease))
    await db.commit()
    if claimed != lease:
        raise HTTPException(429, "员工索引刷新中或尚在冷却期")
    roster = employee_identity_roster()
    people = (await db.execute(select(roster))).all()
    await db.commit()
    active = [p for p in people if p.status == "在职" and p.employee_no]
    matches = defaultdict(set)
    try:
        client = get_performance_feishu_client()
        for field in ("email", "mobile"):
            values = sorted({p._mapping[field] for p in active if p._mapping[field]})
            for offset in range(0, len(values), 50):
                if datetime.now(UTC) >= now + timedelta(minutes=14):
                    raise HTTPException(503, "员工索引刷新超时")
                await asyncio.sleep(0.1)
                batch = values[offset:offset + 50]
                result = await client.resolve_user_ids({f"{field}s": batch, "include_resigned": False})
                users = result["data"]["user_list"]
                if not isinstance(users, list):
                    raise ValueError
                for user in users:
                    uid = user.get("user_id")
                    if not uid:
                        continue
                    value = user[field].strip()
                    if field == "mobile" and len(value) == 14 and value.startswith("+86"):
                        value = value[3:]
                    if field == "email":
                        value = value.lower()
                    if value not in batch or not isinstance(uid, str):
                        raise ValueError
                    matches[field, value].add(uid)
    except (FeishuClientError, httpx.HTTPError, AttributeError, TypeError, ValueError, KeyError):
        raise HTTPException(502, "绩效飞书通讯录校验失败") from None
    owners = defaultdict(set)
    counts = {f: Counter(p._mapping[f] for p in people if p._mapping[f]) for f in ('employee_no', 'email', 'mobile')}
    for p in active:
        for uid in matches['email', p.email] | matches['mobile', p.mobile]:
            owners[uid].add(p.id)
    verified_until = now + timedelta(days=1)
    rows = []
    for p in active:
        ids = matches['email', p.email] | matches['mobile', p.mobile]
        if len(ids) != 1 or any(counts[f][p._mapping[f]] > 1 for f in counts):
            continue
        uid = next(iter(ids))
        if owners[uid] == {p.id}:
            rows.append(dict(app_id=app_id, roster_id=p.id, open_id_hash=_open_hash(uid), roster_binding=_binding(p), verified_until=verified_until))
    if not await db.scalar(update(REFRESH).where(REFRESH.c.app_id == app_id, REFRESH.c.lease == lease).values(
            retry_after=datetime.now(UTC) + timedelta(minutes=5)).returning(REFRESH.c.lease)):
        raise HTTPException(409, "员工索引刷新已被替代")
    await db.execute(delete(DIRECTORY).where(DIRECTORY.c.app_id == app_id))
    for offset in range(0, len(rows), 500):
        await db.execute(DIRECTORY.insert(), rows[offset:offset + 500])
    await db.commit()
    return {"matched": len(rows), "unmatched": len(active) - len(rows), "verified_until": verified_until}


def login_allowed(user):
    until = getattr(user, "locked_until", None)
    if until and until.tzinfo is None:
        until = until.replace(tzinfo=UTC)
    return user.is_active and (until is None or until <= datetime.now(UTC))


async def trusted_portal_user(db, person):
    link = PerformanceIdentityLink
    binding = (await db.execute(select(link).where(link.employee_no == person.employee_no))).scalar_one_or_none()
    if binding and not binding.is_active:
        return None
    ids = {binding.portal_user_id} if binding else set()
    if person.email:
        ids.update((await db.scalars(select(User.id).where(func.lower(func.trim(User.email)) == person.email))).all())
    if len(ids) != 1:
        return None
    user = await db.get(User, ids.pop())
    if not user or not login_allowed(user):
        return None
    user_link = (await db.execute(select(link).where(link.portal_user_id == user.id))).scalar_one_or_none()
    if user_link and (not user_link.is_active or user_link.employee_no != person.employee_no):
        return None
    if user.email and binding:
        roster = employee_identity_roster()
        if await db.scalar(select(roster.c.id).where(roster.c.email == user.email.strip().lower(), roster.c.id != person.id).limit(1)) is not None:
            return None
    return user


async def can_enter_independently(db, user):
    from app.auth.performance_feishu_oauth import require_app
    if not settings.PERFORMANCE_FEISHU_ENABLED or not login_allowed(user):
        return False
    try:
        require_app()
        async with db.begin_nested():
            roster = employee_identity_roster()
            link = await db.scalar(select(PerformanceIdentityLink.employee_no).where(
                PerformanceIdentityLink.portal_user_id == user.id, PerformanceIdentityLink.is_active.is_(True)))
            conditions = []
            if link:
                conditions.append(roster.c.employee_no == link)
            if user.email:
                conditions.append(roster.c.email == user.email.strip().lower())
            if not conditions:
                return False
            row = (await db.execute(_directory_query().join(roster, roster.c.id == DIRECTORY.c.roster_id).where(or_(*conditions)))).one_or_none()
            if row is None:
                return False
            person = await live_employee(db, row.roster_id, row.roster_binding)
            target = await trusted_portal_user(db, person)
            return target is not None and target.id == user.id
    except (HTTPException, SQLAlchemyError):
        return False
