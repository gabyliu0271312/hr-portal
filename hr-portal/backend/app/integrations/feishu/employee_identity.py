import re
from collections import defaultdict

from sqlalchemy import String, case, cast, func, literal, select

from app.data.employee_roster_contract import resolve_employee_roster_source_column
from app.performance.models import PerformanceIdentityLink
from app.users.models import User


def open_id(value):
    return value if isinstance(value, str) and re.fullmatch(r"ou_[A-Za-z0-9_-]{1,125}", value) else None


def normalize_contact(field, value):
    value = value.strip()
    if field == 'email':
        return value.lower()
    return value[3:] if len(value) == 14 and value.startswith('+86') else value


def contact_columns(roster):
    columns = {}
    if 'corporate_email' in roster.c:
        columns['email'] = func.lower(func.trim(cast(roster.c.corporate_email, String))).label('email')
    if 'mobile_phone' in roster.c:
        mobile = func.trim(cast(roster.c.mobile_phone, String))
        columns['mobile'] = case(((func.length(mobile) == 14) & mobile.like('+86%'), func.substr(mobile, 4)),
                                 else_=mobile).label('mobile')
    return columns


async def roster_people(db, roster, employee_nos, *, with_contacts=True):
    if roster is None or not employee_nos:
        return {}
    no = func.trim(cast(roster.c.employee_no, String)).label('employee_no')
    name = roster.c.get('full_name', literal(None)).label('full_name')
    status_key = resolve_employee_roster_source_column(roster, 'employment_status')
    status = func.trim(cast(roster.c.get(status_key, literal(None)), String)).label('status')
    columns = contact_columns(roster) if with_contacts else {}
    rows = (await db.execute(select(no, name, status, *columns.values()).where(no.in_(employee_nos)))).mappings().all()
    grouped = defaultdict(list)
    for row in rows:
        grouped[row['employee_no']].append(row)
    people = {key: (items[0]['full_name'], items[0]['status'], []) if len(items) == 1 else (None, 'DUPLICATE_EMPLOYEE', [])
              for key, items in grouped.items()}
    for field, column in columns.items():
        candidates = {row[field] for row in rows if row[field] and row['status'] in ('在职', '离职')}
        if not candidates:
            continue
        unique = set((await db.execute(select(column).where(column.in_(candidates))
                     .group_by(column).having(func.count() == 1))).scalars())
        for row in rows:
            _, state, contacts = people[row['employee_no']]
            if state in ('在职', '离职') and row[field] in unique:
                contacts.append((field, row[field]))
    return people


async def explicit_owners(db, open_ids):
    if not open_ids:
        return {}
    link = PerformanceIdentityLink
    rows = (await db.execute(select(User.feishu_user_id, link.employee_no).join(link, link.portal_user_id == User.id)
                            .where(User.feishu_user_id.in_(open_ids), User.is_active.is_(True), link.is_active.is_(True)))).all()
    return dict(rows)


def resolve_candidate(status, current, historical, explicit=None, *, history_confirmed=False):
    if status == '在职':
        if len(current) != 1:
            return None, 'MULTIPLE_ACTIVE_IDENTITIES' if current else 'NO_ACTIVE_IDENTITY'
        uid = next(iter(current))
    elif status == '离职':
        if current or len(historical) != 1:
            return None, 'HISTORICAL_IDENTITY_CONFLICT' if current or historical else 'CONTACT_NOT_MATCHED'
        uid = next(iter(historical))
        if not explicit and not history_confirmed:
            return None, 'HISTORICAL_IDENTITY_UNVERIFIED'
    else:
        return None, 'UNKNOWN_EMPLOYMENT_STATUS'
    if not open_id(uid) or (explicit and explicit != uid):
        return None, 'IDENTITY_OWNER_CONFLICT'
    return uid, 'IDENTITY_RESOLVED'
