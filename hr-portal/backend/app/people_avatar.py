"""Avatar presentation for already-authorized Portal users and roster employees."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlsplit

import httpx
from sqlalchemy import Column, DateTime, Index, String, Table, Text, and_, cast, func, literal, or_, select, tuple_, union
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.db import Base
from app.data.employee_roster_contract import EmployeeRosterContractError, employee_roster_table
from app.integrations.feishu.feishu_client import FEISHU_OPEN_API, FeishuClientError, get_feishu_client
from app.performance.models import PerformanceIdentityLink, PerformanceProjectMember
from app.users.models import User


logger = logging.getLogger(__name__)
KIND = "people_avatar_refresh"
_LOCK_KEY = int.from_bytes(hashlib.blake2b(KIND.encode(), digest_size=8).digest(), "big", signed=True)
_BATCH_SIZE = 50
_SCAN_LIMIT = 100
_REFRESH_AFTER = timedelta(hours=24)
_RETRY_AFTER = timedelta(minutes=30)
_SCOPE_ERRORS = {99991663, 99991668, 99991672}
_CACHE = Table(
    "people_avatar_cache", Base.metadata,
    Column("app_id", String(128), primary_key=True),
    Column("subject_kind", String(16), primary_key=True),
    Column("subject_ref", String(64), primary_key=True),
    Column("binding_key", String(72)),
    Column("open_id", String(128)),
    Column("avatar_url", Text),
    Column("next_refresh_at", DateTime(timezone=True), nullable=False),
    Index("ix_people_avatar_cache_due", "app_id", "next_refresh_at"),
)


@dataclass(frozen=True)
class _Subject:
    open_id: str | None = None
    contacts: tuple = ()
    fallback: str | None = None

    @property
    def binding_key(self):
        if not self.open_id and not self.contacts:
            return None
        kind, value = ("portal", self.open_id) if self.open_id else ("roster", self.contacts)
        return f"{kind}:{hashlib.sha256(json.dumps(value).encode()).hexdigest()}"

    @property
    def sso_binding_key(self):
        return self.binding_key.replace("portal:", "sso:", 1) if self.open_id else None


def _matches_binding(row, key, subject):
    return row["binding_key"] == subject.binding_key or (
        key[0] == "portal" and subject.open_id and row["binding_key"] == subject.sso_binding_key
    )


def _employee_nos(values):
    return {value.strip() for value in values if isinstance(value, str) and 0 < len(value.strip()) <= 64}


def _open_id(value):
    return value if isinstance(value, str) and re.fullmatch(r"ou_[A-Za-z0-9_-]{1,125}", value) else None


def _fallback(name):
    if isinstance(name, str):
        return next((char for char in unicodedata.normalize("NFC", name)
                     if not char.isspace() and unicodedata.category(char)[0] not in "CZM"), None)
    return None


def _avatar_url(value):
    if not isinstance(value, str) or not 0 < len(value) <= 4096 or "\\" in value:
        return None
    if any(char.isspace() or unicodedata.category(char)[0] == "C" for char in value):
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme == "https" and not parsed.username and not parsed.password
                and "@" not in parsed.netloc and parsed.port != 0
                and re.fullmatch(r"[a-z0-9.-]+", parsed.hostname or "")):
            return value
    except ValueError:
        pass
    return None


def _roster():
    try:
        table = employee_roster_table()
    except EmployeeRosterContractError:
        return None
    return table if "employee_no" in table.c else None


def _contact_columns(roster):
    columns = {}
    if "corporate_email" in roster.c:
        columns["email"] = func.lower(func.trim(cast(roster.c.corporate_email, String))).label("email")
    if "mobile_phone" in roster.c:
        columns["mobile"] = func.trim(cast(roster.c.mobile_phone, String)).label("mobile")
    return columns


async def _roster_rows(db, employee_nos, explicit, *, with_avatar=True):
    roster = _roster()
    if roster is None or not employee_nos:
        return {}, {}
    no = func.trim(cast(roster.c.employee_no, String)).label("employee_no")
    name = roster.c.full_name if "full_name" in roster.c else literal(None).label("full_name")
    columns = _contact_columns(roster) if with_avatar else {}
    rows = (await db.execute(select(no, name, *columns.values()).where(no.in_(employee_nos)))).mappings().all()
    by_no = defaultdict(list)
    for row in rows:
        by_no[row["employee_no"]].append(row)
    unique_rows = {no: result[0] for no, result in by_no.items() if len(result) == 1}
    contacts = defaultdict(list)
    for field, column in columns.items():
        candidates = {row[field] for no, row in unique_rows.items() if no not in explicit and row[field]}
        if not candidates:
            continue
        unique_values = set((await db.execute(select(column).where(column.in_(candidates))
                            .group_by(column).having(func.count() == 1))).scalars())
        for employee_no, row in unique_rows.items():
            if employee_no not in explicit and row[field] in unique_values:
                contacts[employee_no].append((field, row[field]))
    return {no: _fallback(row["full_name"]) for no, row in unique_rows.items()}, contacts


async def _subjects(db, employee_nos, portal_user_ids, *, with_avatar=True):
    link = PerformanceIdentityLink
    rows = []
    if with_avatar or portal_user_ids:
        rows = (await db.execute(
            select(User.id, User.is_active, User.feishu_user_id, link.employee_no).select_from(User)
            .outerjoin(link, and_(link.portal_user_id == User.id, link.is_active.is_(True)))
            .where(or_(User.id.in_(portal_user_ids), link.employee_no.in_(employee_nos if with_avatar else ())))
        )).all()
    requested = employee_nos | {no for user_id, _, _, no in rows if user_id in portal_user_ids and no}
    explicit = {no: open_id for _, active, value, no in rows if no and active and (open_id := _open_id(value))}
    names, contacts = await _roster_rows(db, requested, explicit, with_avatar=with_avatar)
    subjects = {("employee", no): _Subject(explicit.get(no), tuple(contacts.get(no, ())), names.get(no))
                for no in requested}
    portal_links = {}
    for user_id, active, value, no in rows:
        if user_id not in portal_user_ids:
            continue
        subjects["portal", str(user_id)] = _Subject(_open_id(value) if active else None, fallback=names.get(no))
        if active and no:
            portal_links[user_id] = no
    return subjects, portal_links


async def _cached_rows(db, app_id, keys):
    if not app_id or not keys:
        return {}
    rows = (await db.execute(select(_CACHE).where(
        _CACHE.c.app_id == app_id, tuple_(_CACHE.c.subject_kind, _CACHE.c.subject_ref).in_(list(keys)),
    ))).mappings()
    return {(row["subject_kind"], row["subject_ref"]): row for row in rows}


async def _explicit_owners(db, open_ids):
    if not open_ids:
        return {}
    link = PerformanceIdentityLink
    rows = (await db.execute(select(User.feishu_user_id, link.employee_no).join(link, link.portal_user_id == User.id)
                            .where(User.feishu_user_id.in_(open_ids), User.is_active.is_(True), link.is_active.is_(True)))).all()
    return dict(rows)


async def load_avatar_fields(db, *, employee_nos=(), portal_user_ids=()) -> dict:
    employee_nos = _employee_nos(employee_nos)
    portal_user_ids = {value for value in portal_user_ids if type(value) is int and value > 0}
    if not employee_nos and not portal_user_ids:
        return {}
    app_id = settings.FEISHU_APP_ID
    empty = {"avatar_url": None, "avatar_fallback_text": None}
    if not app_id and ((roster := _roster()) is None or "full_name" not in roster.c):
        return {key: empty.copy() for key in employee_nos | portal_user_ids}
    subjects, portal_links = await _subjects(db, employee_nos, portal_user_ids, with_avatar=bool(app_id))
    cached = await _cached_rows(db, app_id, [key for key, subject in subjects.items() if subject.binding_key])
    owners = await _explicit_owners(db, {row["open_id"] for key, row in cached.items()
                                         if subjects[key].contacts and row["avatar_url"] and row["open_id"]})
    fields = {}
    for key, subject in subjects.items():
        row = cached.get(key)
        url = None
        if (row and _matches_binding(row, key, subject)
                and (not subject.open_id or row["open_id"] == subject.open_id)
                and (not subject.contacts or owners.get(row["open_id"], key[1]) == key[1])):
            url = _avatar_url(row["avatar_url"])
        fields[key] = {"avatar_url": url, "avatar_fallback_text": subject.fallback}
    result = {no: fields.get(("employee", no), empty.copy()) for no in employee_nos}
    for user_id in portal_user_ids:
        key = ("portal", str(user_id))
        record = fields.get(key, empty.copy())
        no = portal_links.get(user_id)
        if no and not record["avatar_url"]:
            record["avatar_url"] = fields[("employee", no)]["avatar_url"]
        result[user_id] = record
    return result


async def cache_login_avatar(db, portal_user_id, open_id, avatar_url):
    app_id = settings.FEISHU_APP_ID
    open_id, url = _open_id(open_id), _avatar_url(avatar_url)
    if not app_id or not open_id or not url:
        return
    await db.flush()
    try:
        async with db.begin_nested():
            statement = insert(_CACHE).values(
                app_id=app_id, subject_kind="portal", subject_ref=str(portal_user_id),
                binding_key=_Subject(open_id=open_id).sso_binding_key, open_id=open_id,
                avatar_url=url, next_refresh_at=datetime.now(UTC) + _REFRESH_AFTER,
            )
            await db.execute(statement.on_conflict_do_update(
                index_elements=list(_CACHE.primary_key),
                set_={name: statement.excluded[name] for name in ("binding_key", "open_id", "avatar_url", "next_refresh_at")},
            ))
    except SQLAlchemyError as exc:
        logger.warning("Login avatar cache unavailable (%s)", type(exc).__name__)


async def queue_avatar_refresh(db, employee_nos):
    app_id = settings.FEISHU_APP_ID
    employee_nos = sorted(_employee_nos(employee_nos))
    if not app_id or not employee_nos:
        return
    await db.flush()
    try:
        async with db.begin_nested():
            for offset in range(0, len(employee_nos), 500):
                statement = insert(_CACHE).values([
                    {"app_id": app_id, "subject_kind": "employee", "subject_ref": no,
                     "next_refresh_at": func.now()}
                    for no in employee_nos[offset:offset + 500]
                ])
                await db.execute(statement.on_conflict_do_update(
                    index_elements=list(_CACHE.primary_key),
                    set_={"next_refresh_at": statement.excluded.next_refresh_at},
                    where=_CACHE.c.next_refresh_at > statement.excluded.next_refresh_at,
                ))
    except SQLAlchemyError as exc:
        logger.warning("Avatar refresh hint unavailable (%s)", type(exc).__name__)


async def _due_subjects(db, app_id, now):
    link = PerformanceIdentityLink
    sources = [
        select(literal("employee").label("kind"), link.employee_no.label("ref")).where(link.is_active.is_(True)),
        select(literal("employee"), PerformanceProjectMember.employee_no),
        select(literal("portal"), cast(User.id, String)).where(
            User.is_active.is_(True), User.feishu_user_id.startswith("ou_")),
    ]
    roster = _roster()
    if roster is not None and (columns := _contact_columns(roster)):
        sources.append(select(literal("employee"), func.trim(cast(roster.c.employee_no, String)))
                       .where(or_(*(column != "" for column in columns.values()))))
    source = union(*sources).cte("avatar_sources")
    cache = _CACHE.c
    candidates = union(
        select(source.c.kind, source.c.ref),
        select(cache.subject_kind, cache.subject_ref).where(cache.app_id == app_id, cache.next_refresh_at <= now),
    ).subquery()
    kind, ref = candidates.c.kind, candidates.c.ref
    rows = (await db.execute(select(kind, ref, source.c.ref.is_not(None).label("has_source")).select_from(candidates)
        .outerjoin(source, and_(source.c.kind == kind, source.c.ref == ref))
        .outerjoin(_CACHE, and_(cache.app_id == app_id, cache.subject_kind == kind, cache.subject_ref == ref))
        .where(func.length(ref).between(1, 64), or_(cache.next_refresh_at.is_(None), cache.next_refresh_at <= now))
        .order_by(func.coalesce(cache.next_refresh_at, now), kind, ref).limit(_SCAN_LIMIT))).all()
    return {(kind, ref): has_source for kind, ref, has_source in rows}


async def _contact_matches(transport, token, contacts):
    matches = {}
    for field, values in contacts.items():
        values = sorted(values)
        for offset in range(0, len(values), _BATCH_SIZE):
            batch = values[offset:offset + _BATCH_SIZE]
            data, denied = await _feishu_contact_request(
                transport, token, "POST", "batch_get_id", {"user_id_type": "open_id"},
                {f"{field}s": batch, "include_resigned": True},
            )
            if data is None or not isinstance(rows := data.get("user_list"), list):
                return {}, True, denied
            batch_matches = defaultdict(set)
            for row in rows:
                if not isinstance(row, dict) or not (open_id := _open_id(row.get("user_id"))):
                    continue
                value = row.get(field)
                if not isinstance(value, str):
                    # Never infer identity from response order.
                    return {}, True, False
                value = value.strip().lower() if field == "email" else value.strip()
                if value in batch:
                    batch_matches[value].add(open_id)
            matches.update({(field, value): ids for value, ids in batch_matches.items()})
    return matches, False, False


def _avatar_from_user(row, open_id):
    if not isinstance(row, dict) or row.get("open_id") != open_id or not isinstance(avatar := row.get("avatar"), dict):
        return None
    return next((url for key in ("avatar_72", "avatar_240", "avatar_640", "avatar_origin")
                 if (url := _avatar_url(avatar.get(key)))), None)


async def _feishu_contact_request(transport, token, method, path, params, body=None):
    # AsyncClient INFO logs the complete GET URL, including open IDs.
    request = httpx.Request(method, f"{FEISHU_OPEN_API}/contact/v3/users/{path}", params=params, json=body,
                            headers={"Authorization": f"Bearer {token}"},
                            extensions={"timeout": dict.fromkeys(("connect", "read", "write", "pool"), 10.0)})
    try:
        response = await transport.handle_async_request(request)
        try:
            if response.status_code in (401, 403):
                return None, True
            if response.is_success:
                await response.aread()
                payload = response.json()
                if isinstance(payload, dict):
                    code = payload.get("code")
                    if code == 0 and isinstance(payload.get("data"), dict):
                        return payload["data"], False
                    return None, isinstance(code, int) and code in _SCOPE_ERRORS
        finally:
            await response.aclose()
    except (httpx.HTTPError, ValueError):
        pass
    return None, False


async def _refresh_urls(transport, token, open_ids):
    urls = {}
    missing = []
    unavailable = set()
    open_ids = sorted(open_ids)
    params = {"user_id_type": "open_id"}
    for offset in range(0, len(open_ids), _BATCH_SIZE):
        batch = open_ids[offset:offset + _BATCH_SIZE]
        data, denied = await _feishu_contact_request(transport, token, "GET", "batch", {**params, "user_ids": batch})
        if data is None or not isinstance(data.get("items"), list):
            return ({} if denied else urls), True, denied, unavailable
        items = {row.get("open_id"): row for row in data["items"]
                 if isinstance(row, dict) and _open_id(row.get("open_id")) in batch}
        for open_id in batch:
            if open_id not in items:
                missing.append(open_id)
            if url := _avatar_from_user(items.get(open_id), open_id):
                urls[open_id] = url
            else:
                unavailable.add(open_id)
    for open_id in missing[:3]:
        data, denied = await _feishu_contact_request(transport, token, "GET", quote(open_id, safe=""), params)
        if denied or data is None:
            break
        if url := _avatar_from_user(data.get("user"), open_id):
            urls[open_id] = url
            unavailable.discard(open_id)
    return urls, False, False, unavailable


def _paused(pause, endpoint, now):
    try:
        return datetime.fromisoformat(pause.get(endpoint, "")) > now
    except (ValueError, TypeError):
        return False


async def refresh_avatar_cache(db, job):
    from app.identity_switch.service import current_switch

    app_id = settings.FEISHU_APP_ID
    if not app_id or not settings.FEISHU_APP_SECRET or current_switch.get() is not None:
        return 0, "avatar refresh disabled or unavailable"
    if not await db.scalar(select(func.pg_try_advisory_xact_lock(_LOCK_KEY))):
        return 0, "avatar refresh already running"
    await db.refresh(job, ["enabled", "payload"])
    if not job.enabled:
        return 0, "avatar refresh job is not active"
    now = datetime.now(UTC)
    retry_at = now + _RETRY_AFTER
    may_refresh = or_(
        ~func.coalesce(_CACHE.c.binding_key, "").startswith("sso:"),
        _CACHE.c.avatar_url.is_(None),
        _CACHE.c.next_refresh_at <= now,
    )
    payload = job.payload if isinstance(job.payload, dict) else {}
    previous_pause = payload.get("_avatar_retry_after")
    pause = dict(previous_pause) if isinstance(previous_pause, dict) else {}
    if _paused(pause, "avatars", now):
        return 0, "avatar refresh: upstream retry deferred"
    due = await _due_subjects(db, app_id, now)
    orphans = [key for key, has_source in due.items() if not has_source]
    if orphans:
        await db.execute(_CACHE.delete().where(
            _CACHE.c.app_id == app_id, tuple_(_CACHE.c.subject_kind, _CACHE.c.subject_ref).in_(orphans), may_refresh,
        ))
    keys = {key for key, has_source in due.items() if has_source}
    if not keys:
        return 0, "avatar refresh: no due rows"
    subjects, _ = await _subjects(db, _employee_nos(ref for kind, ref in keys if kind == "employee"),
                                 {int(ref) for kind, ref in keys if kind == "portal"})
    cached = await _cached_rows(db, app_id, keys)
    contacts = defaultdict(set)
    bindings = {}
    for key in keys:
        subject = subjects.get(key, _Subject())
        if subject.open_id:
            bindings[key] = subject.open_id
        for field, value in subject.contacts:
            contacts[field].add(value)
    contact_failed = _paused(pause, "contacts", now)
    contact_denied = avatar_denied = False
    unavailable = set()
    urls = {}
    if bindings or (contacts and not contact_failed):
        try:
            token = await get_feishu_client()._ensure_token()
        except (FeishuClientError, httpx.HTTPError, ValueError, TypeError, KeyError):
            token = None
            pause["avatars"] = retry_at.isoformat()
            contact_failed = True
        if token:
            async with httpx.AsyncHTTPTransport() as transport:
                if contacts and not contact_failed:
                    matches, contact_failed, contact_denied = await _contact_matches(transport, token, contacts)
                    if contact_failed:
                        pause["contacts"] = retry_at.isoformat()
                    else:
                        indirect = {}
                        for key in keys:
                            subject = subjects.get(key, _Subject())
                            resolved = set().union(*(matches.get(contact, ()) for contact in subject.contacts))
                            if len(resolved) == 1:
                                indirect[key] = next(iter(resolved))
                        owners = await _explicit_owners(db, set(indirect.values()))
                        claims = Counter(indirect.values())
                        bindings.update({key: value for key, value in indirect.items()
                                         if claims[value] == 1 and owners.get(value, key[1]) == key[1]})
                urls, avatar_failed, avatar_denied, unavailable = await _refresh_urls(transport, token, set(bindings.values()))
                if avatar_failed:
                    pause["avatars"] = retry_at.isoformat()
    if pause and pause != previous_pause:
        job.payload = {**payload, "_avatar_retry_after": pause}
    invalidated = []
    if avatar_denied:
        invalidated.append(_CACHE.c.app_id == app_id)
    else:
        if contact_denied:
            invalidated.append(_CACHE.c.binding_key.startswith("roster:"))
        if unavailable:
            invalidated.append(_CACHE.c.open_id.in_(unavailable))
    if invalidated:
        await db.execute(_CACHE.update().where(_CACHE.c.app_id == app_id, or_(*invalidated), may_refresh)
                         .values(avatar_url=None, next_refresh_at=retry_at))
    rows = []
    retries = 0
    for key in sorted(keys):
        subject = subjects.get(key, _Subject())
        previous = cached.get(key)
        open_id = bindings.get(key)
        unresolved = bool(subject.contacts) and contact_failed
        if unresolved and previous and previous["binding_key"] == subject.binding_key:
            open_id = previous["open_id"]
        url = urls.get(open_id) if not unresolved else None
        invalid = avatar_denied or (unresolved and contact_denied) or open_id in unavailable
        retry = unresolved or (open_id is not None and url is None)
        if retry and not invalid and previous and _matches_binding(previous, key, subject) and previous["open_id"] == open_id:
            url = _avatar_url(previous["avatar_url"])
        retries += retry
        rows.append({"app_id": app_id, "subject_kind": key[0], "subject_ref": key[1],
                     "binding_key": subject.binding_key, "open_id": open_id, "avatar_url": url,
                     "next_refresh_at": retry_at if retry else now + _REFRESH_AFTER})
    statement = insert(_CACHE).values(rows)
    await db.execute(statement.on_conflict_do_update(
        index_elements=list(_CACHE.primary_key),
        set_={name: statement.excluded[name] for name in ("binding_key", "open_id", "avatar_url", "next_refresh_at")},
        where=may_refresh,
    ))
    return len(urls), f"avatar refresh: checked={len(rows)} updated={len(urls)} retry={retries} unavailable={len(unavailable)} denied={int(avatar_denied or contact_denied)}"
