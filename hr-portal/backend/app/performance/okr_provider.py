"""绩效参考内容 · OKR 数据源接入。

内容设置里配置的 OKR 参考内容（`reference_kind='more'`, `reference_value='okr'`）
只登记了「要展示 OKR」，真实的目标/KR/进度必须在填写页按被评估人实时取。

数据源由配置决定：

    PERFORMANCE_OKR_PROVIDER = none | feishu

- ``none``（默认）：不接外部系统，``fetch`` 返回 ``None``，前端展示空态；
- ``feishu``：调用飞书开放平台 OKR v1 接口（周期目录使用应用身份，正文使用查看人身份）。

身份按员工实时花名册的邮箱、手机号解析为当前应用的 Open ID；
只核对绩效应用目录，不复用 Portal 应用的 Open ID。
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from collections import Counter, OrderedDict, defaultdict
import re

import httpx
from urllib.parse import quote
from typing import Any
from datetime import UTC, datetime
from zoneinfo import ZoneInfo
from time import monotonic

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.performance_feishu_oauth import okr_enabled, viewer_credentials
from app.auth.performance_employee import DIRECTORY, _open_hash
from app.core.config import settings
from app.data.employee_roster_contract import EmployeeRosterContractError, employee_roster_table
from app.integrations.feishu.feishu_client import FeishuClient, FeishuClientError, bind_okr_open_id, get_performance_feishu_client, validate_okr_employee
from app.integrations.feishu.employee_identity import normalize_contact, open_id as valid_open_id, resolve_candidate, roster_people
from app.performance.models import PerformanceCycle
from app.identity_switch.service import current_switch
from app.performance.auth_context import performance_admin_preview_enabled
from app.performance import okr_profile
from app.performance.okr_profile import OPEN_ID


logger = logging.getLogger("performance.okr")

#: 飞书 progress_rate.status 既有枚举字符串也有数字码，统一成语义值
_STATUS_ALIASES = {"-1": "unset", "0": "normal", "1": "risk", "2": "extended"}


class OkrTextPart(BaseModel):
    text: str
    open_id: str | None = None


class OkrKeyResultView(BaseModel):
    """关键结果（KR）"""

    id: str = ""
    content: str = ""
    content_parts: list[OkrTextPart] | None = None
    weight: float | None = None
    percent: float | None = None
    status: str | None = None


class OkrObjectiveView(BaseModel):
    """目标（O）"""

    id: str = ""
    content: str = ""
    content_parts: list[OkrTextPart] | None = None
    weight: float | None = None
    percent: float | None = None
    status: str | None = None
    key_results: list[OkrKeyResultView] = Field(default_factory=list)


class OkrPeriod(BaseModel):
    period_id: str
    period_label: str


class OkrView(BaseModel):
    """一个 OKR（某周期下的一组目标）"""

    source: str = "feishu"
    okr_id: str = ""
    period_id: str | None = None
    period_label: str = ""
    objectives: list[OkrObjectiveView] = Field(default_factory=list)


def _as_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _status(value: Any) -> str | None:
    if value is None or value == "":
        return None
    text = str(value).strip().lower()
    return _STATUS_ALIASES.get(text, text)


def _percent(progress_rate: Any) -> float | None:
    if not isinstance(progress_rate, dict):
        return None
    return _as_float(progress_rate.get("percent"))


def _mentioned_users(node: dict[str, Any]) -> set[str]:
    raw = node.get("mentioned_user_list")
    if not isinstance(raw, list) or not isinstance(node.get("content"), str) or "@" not in node["content"]:
        return set()
    ids = set()
    for item in raw:
        open_id = item.get("open_id") if isinstance(item, dict) else None
        if not isinstance(open_id, str) or not OPEN_ID.fullmatch(open_id):
            return set()
        ids.add(open_id)
    return ids


def _content_parts(node: dict[str, Any], names: dict[str, str]) -> list[OkrTextPart] | None:
    ids = _mentioned_users(node)
    if not ids or not ids.issubset(names) or len({names[open_id] for open_id in ids}) != len(ids):
        return None
    content = node["content"]
    mentions = []
    for open_id in ids:
        matches = list(re.finditer(re.escape(f"@{names[open_id]}") + r"(?=$|[\s,，、。；;！!？?：:（()）【】\[\]“”‘’]|\.(?=\s|$))", content))
        if len(matches) != 1:
            return None
        match = matches[0]
        mentions.append((match.start(), match.end(), open_id))
    if {match.start() for match in re.finditer("@", content)} != {start for start, _, _ in mentions}:
        return None
    parts = []
    end = 0
    for start, stop, open_id in sorted(mentions):
        if start < end:
            return None
        if start > end:
            parts.append(OkrTextPart(text=content[end:start]))
        parts.append(OkrTextPart(text=content[start:stop], open_id=open_id))
        end = stop
    if end < len(content):
        parts.append(OkrTextPart(text=content[end:]))
    return parts


def _map_feishu_okr(okr: dict[str, Any], *, source: str = "feishu", names: dict[str, str] | None = None) -> OkrView:
    names = names or {}
    objectives: list[OkrObjectiveView] = []
    for objective in okr.get("objective_list") or []:
        if not isinstance(objective, dict):
            continue
        progress = objective.get("progress_rate")
        key_results: list[OkrKeyResultView] = []
        for kr in objective.get("kr_list") or []:
            if not isinstance(kr, dict):
                continue
            kr_progress = kr.get("progress_rate")
            key_results.append(OkrKeyResultView(
                id=str(kr.get("id") or ""),
                content=str(kr.get("content") or ""),
                content_parts=_content_parts(kr, names) if names else None,
                weight=_as_float(kr.get("kr_weight") if kr.get("kr_weight") is not None else kr.get("weight")),
                percent=_percent(kr_progress),
                status=_status(kr_progress.get("status")) if isinstance(kr_progress, dict) else None,
            ))
        objectives.append(OkrObjectiveView(
            id=str(objective.get("id") or ""),
            content=str(objective.get("content") or ""),
            content_parts=_content_parts(objective, names) if names else None,
            weight=_as_float(objective.get("weight")),
            percent=_percent(progress),
            status=_status(progress.get("status")) if isinstance(progress, dict) else None,
            key_results=key_results,
        ))

    return OkrView(
        source=source,
        okr_id=str(okr.get("id") or ""),
        period_id=str(okr.get("period_id") or "") or None,
        period_label=str(okr.get("name") or ""),
        objectives=objectives,
    )


def map_feishu_okrs(payload: dict[str, Any], *, source: str = "feishu", names: dict[str, str] | None = None) -> list[OkrView]:
    """把一个飞书分页响应中的全部 OKR 归一化。"""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return []
    return [_map_feishu_okr(visible, source=source, names=names) for row in data.get("okr_list") or []
            if isinstance(row, dict) and (visible := _visible_row(row))]


def map_feishu_okr(payload: dict[str, Any], *, source: str = "feishu", names: dict[str, str] | None = None) -> OkrView | None:
    return next(iter(map_feishu_okrs(payload, source=source, names=names)), None)


BEIJING = ZoneInfo("Asia/Shanghai")
_period_lock = asyncio.Lock()
_period_cache = None
_warm_people = OrderedDict()
_identities = OrderedDict()
_names = OrderedDict()
_pending = {}


def _remember(cache, key, value):
    cache[key] = value
    cache.move_to_end(key)
    if len(cache) > 10000:
        cache.popitem(last=False)


def queue_okr_people(employee_nos):
    if current_switch.get() is not None or not okr_enabled():
        return
    until = monotonic() + 1800
    for no in employee_nos:
        if no and isinstance(no, str) and no.strip():
            _remember(_warm_people, no.strip(), until)


def _binding(status, contacts):
    return hashlib.sha256(repr((status, tuple(contacts))).encode()).digest()


async def _conflicts(db, candidates):
    if not candidates:
        return set()
    roster = employee_roster_table()
    hashes = {no: _open_hash(uid) for no, uid in candidates.items()}
    rows = (await db.execute(select(roster.c.employee_no, DIRECTORY.c.open_id_hash)
        .select_from(DIRECTORY.outerjoin(roster, roster.c.id == DIRECTORY.c.roster_id))
        .where(DIRECTORY.c.app_id == settings.PERFORMANCE_FEISHU_APP_ID,
               DIRECTORY.c.verified_until > datetime.now(UTC),
               (DIRECTORY.c.open_id_hash.in_(list(hashes.values()))) | func.trim(roster.c.employee_no).in_(list(hashes))))).all()
    owners = {digest: str(no).strip() for no, digest in rows}
    bindings = {str(no).strip(): digest for no, digest in rows}
    return {no for no, digest in hashes.items() if owners.get(digest, no) != no or bindings.get(no, digest) != digest}


async def _shared_read(key, read):
    pending = _pending.get(key)
    if pending is not None:
        try:
            return await asyncio.shield(pending)
        except asyncio.CancelledError:
            if not pending.cancelled() or asyncio.current_task().cancelling():
                raise
            return await read()
    future = asyncio.get_running_loop().create_future()
    _pending[key] = future
    try:
        result = await read()
        future.set_result(result)
        return result
    except asyncio.CancelledError:
        future.cancel()
        raise
    except Exception as exc:
        future.set_exception(exc)
        future.exception()
        raise
    finally:
        _pending.pop(key, None)


async def _period_catalog(client, *, refresh=False):
    global _period_cache
    if not refresh and _period_cache and _period_cache[0] is client and monotonic() < _period_cache[1]:
        return _period_cache[2]
    async with _period_lock:
        if not refresh and _period_cache and _period_cache[0] is client and monotonic() < _period_cache[1]:
            return _period_cache[2]
        params = {"page_size": 10}
        seen = set()
        periods = {}
        while True:
            data = (await client.get_json("/okr/v1/periods", params.copy()))["data"]
            for item in data["items"]:
                if item.get("status") != 0 or not item.get("id"):
                    continue
                try:
                    start, end = (datetime.fromtimestamp(int(item[k]) / 1000, BEIJING).date()
                                  for k in ("period_start_time", "period_end_time"))
                except (KeyError, TypeError, ValueError, OverflowError, OSError):
                    continue
                if start <= end:
                    name = item.get("name")
                    label = name.strip() if isinstance(name, str) else ""
                    periods[str(item["id"])] = (start, end, label or f"{start:%Y.%m.%d}–{end:%Y.%m.%d}")
            if not data.get("has_more"):
                break
            token = data.get("page_token")
            if not token or token in seen:
                raise FeishuClientError("Invalid OKR period pagination")
            seen.add(token)
            params["page_token"] = token
        if _period_cache and _period_cache[0] is client and _period_cache[2] == periods:
            periods = _period_cache[2]
        else:
            _cycle_periods.clear()
        _period_cache = (client, monotonic() + 60, periods)
        return periods


def matching_periods(periods, cycle, allowed, today):
    start = cycle.start_at.astimezone(BEIJING).date()
    end = cycle.end_at.astimezone(BEIJING).date()
    return sorted((key for key, (first, last, _) in periods.items()
                   if start <= first <= today and first <= last <= end and (not allowed or key in allowed)),
                  key=lambda key: (periods[key][:2], key), reverse=True)


_cycle_periods = OrderedDict()


async def _cycle_period_options(provider, cycle):
    periods = await _period_catalog(provider._client)
    today = datetime.now(BEIJING).date()
    key = (cycle.start_at, cycle.end_at, tuple(provider._period_ids), today)
    cached = _cycle_periods.get(key)
    if cached and cached[0] is periods:
        return cached[1]
    ids = matching_periods(periods, cycle, provider._period_ids, today)
    options = [OkrPeriod(period_id=pid, period_label=periods[pid][2]) for pid in ids]
    _remember(_cycle_periods, key, (periods, options))
    return options


async def warm_cycle_periods(cycle):
    if current_switch.get() is not None or not okr_enabled():
        return
    try:
        async with asyncio.timeout(2):
            await _cycle_period_options(get_okr_provider(), cycle)
    except Exception as exc:
        logger.warning('[okr] period warmup failed type=%s', type(exc).__name__)


def _visible_row(row):
    if row.get("permission") != 1:
        return None
    objectives = []
    for objective in row.get("objective_list") or []:
        if not isinstance(objective, dict) or objective.get("permission") != 1:
            continue
        krs = [kr for kr in objective.get("kr_list") or [] if isinstance(kr, dict) and kr.get("permission", 1) == 1]
        if (objective.get("content") or "").strip() or any((kr.get("content") or "").strip() for kr in krs):
            objectives.append({**objective, "kr_list": krs})
    return {**row, "objective_list": objectives} if objectives else None


def _cached_identity(client, no, binding):
    entry = _identities.get(no)
    if entry and entry[0] is client and entry[1] == binding and entry[2] > monotonic():
        return entry[3]
    return None


async def _warm_batch(db, client, people):
    roster = await roster_people(db, employee_roster_table(), set(people))
    active = {no: contacts for no, (_, status, contacts) in roster.items() if status == '在职' and contacts}
    matches = defaultdict(set)
    for field in ('email', 'mobile'):
        values = {value for contacts in active.values() for key, value in contacts if key == field}
        if not values:
            continue
        data = await client.resolve_user_ids({field + 's': sorted(values), 'include_resigned': False})
        for row in data['data']['user_list']:
            if not row.get('user_id'):
                continue
            value = normalize_contact(field, row.get(field) or '')
            if value not in values or not valid_open_id(row['user_id']):
                raise FeishuClientError('Unverified contact response')
            matches[field, value].add(row['user_id'])
    candidates = {}
    for no, contacts in active.items():
        ids = set().union(*(matches[c] for c in contacts))
        uid, _ = resolve_candidate('在职', ids, set())
        if uid:
            candidates[no] = (_binding('在职', contacts), uid)
    counts = Counter(uid for _, uid in candidates.values())
    conflicts = await _conflicts(db, {no: uid for no, (_, uid) in candidates.items()})
    count = 0
    for no in people:
        _identities.pop(no, None)
        if no in candidates:
            binding, uid = candidates[no]
            if counts[uid] == 1 and no not in conflicts:
                _remember(_identities, no, (client, binding, monotonic() + 300, uid))
                count += 1
    return count


async def refresh_okr_metadata(db):
    if current_switch.get() is not None or not okr_enabled():
        return 0, 'OKR metadata disabled'
    client = get_performance_feishu_client()
    try:
        await _period_catalog(client, refresh=True)
        due = []
        now = monotonic()
        for no, until in list(_warm_people.items()):
            if until <= now:
                del _warm_people[no]
                continue
            entry = _identities.get(no)
            if not entry or entry[0] is not client or entry[2] <= now + 90:
                due.append(no)
                if len(due) == 200:
                    break
        count = 0
        for start in range(0, len(due), 50):
            batch = due[start:start + 50]
            for no in batch:
                _warm_people.move_to_end(no)
            count += await _warm_batch(db, client, batch)
        return count, f'OKR metadata checked={len(due)} resolved={count}'
    except Exception as exc:
        raise RuntimeError(f'OKR metadata refresh failed: {type(exc).__name__}') from None


class FeishuOkrProvider:
    """飞书 OKR 数据源。"""

    name = "feishu"

    def __init__(self, client: FeishuClient | None = None, period_ids: list[str] | None = None, *, include_mentions: bool = False):
        self._client = client or get_performance_feishu_client()
        self._period_ids = period_ids or []
        self._include_mentions = include_mentions

    async def _load_mention_names(self, rows):
        ids = set()
        for row in rows:
            for objective in row.get("objective_list") or [] if isinstance(row, dict) else []:
                if isinstance(objective, dict):
                    ids.update(_mentioned_users(objective))
                    for kr in objective.get("kr_list") or []:
                        if isinstance(kr, dict):
                            ids.update(_mentioned_users(kr))
        names = {}
        pending = []
        for uid in sorted(ids)[:20]:
            cached = _names.get(uid)
            if cached and cached[0] is self._client and cached[1] > monotonic():
                names[uid] = cached[2]
            else:
                pending.append(uid)
        if pending:
            try:
                async with asyncio.timeout(0.35):
                    users = await _shared_read(('mentions', id(self._client), tuple(pending)),
                                               lambda: self._client.get_user_names(pending))
                for user in users:
                    uid, name = user.get('open_id'), user.get('name')
                    if uid in pending and isinstance(name, str) and name.strip() and '@' not in name:
                        names[uid] = name.strip()
                        _remember(_names, uid, (self._client, monotonic() + 300, names[uid]))
            except (TimeoutError, FeishuClientError, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                pass
        return names

    async def resolve_open_id(self, db: AsyncSession, employee_no: str) -> str | None:
        """employee_no → current application's Feishu open_id."""
        if not employee_no:
            return None
        validate_okr_employee(employee_no)
        no = employee_no.strip()
        try:
            people = await roster_people(db, employee_roster_table(), {no})
        except EmployeeRosterContractError:
            return None
        _, status, contacts = people.get(no, (None, None, ()))
        if status == 'DUPLICATE_EMPLOYEE':
            _identities.pop(no, None)
            logger.warning('[okr] employee=%s reason=DUPLICATE_EMPLOYEE', no)
            return None
        if not contacts:
            _identities.pop(no, None)
            return None
        binding = _binding(status, contacts)
        cached = _cached_identity(self._client, no, binding)
        if cached:
            if await _conflicts(db, {no: cached}):
                _identities.pop(no, None)
                return None
            return cached
        _identities.pop(no, None)
        payload = {field + 's': [value] for field, value in contacts}

        async def lookup(include_resigned):
            result = await _shared_read(
                ('identity', id(self._client), no, binding, include_resigned),
                lambda: self._client.resolve_user_ids({**payload, 'include_resigned': include_resigned}),
            )
            users = (result.get('data') or {}).get('user_list')
            if not isinstance(users, list):
                raise FeishuClientError('Invalid contact response')
            ids = {item['user_id'] for item in users if item.get('user_id')}
            confirmed = include_resigned and len(contacts) == 2 and all(
                any(item.get('user_id') and normalize_contact(field, str(item.get(field) or '')) == value for item in users)
                for field, value in contacts
            )
            return ids, confirmed

        try:
            current, _ = await lookup(False)
            history, confirmed = await lookup(True) if status == '离职' and not current else (set(), False)
        except (FeishuClientError, httpx.HTTPError) as exc:
            code = getattr(exc, 'code', None)
            reason = 'FEISHU_ACCESS_DENIED' if code in {99991663, 99991668, 99991672} else 'FEISHU_REQUEST_FAILED'
            logger.warning('[okr] employee=%s reason=%s code=%s', no, reason, code)
            return None
        uid, reason = resolve_candidate(status, current, history, history_confirmed=confirmed)
        if uid and await _conflicts(db, {no: uid}):
            uid, reason = None, 'IDENTITY_OWNER_CONFLICT'
        if not uid:
            logger.warning('[okr] employee=%s reason=%s', no, reason)
        elif status == '在职':
            _remember(_identities, no, (self._client, binding, monotonic() + 300, uid))
        return uid

    async def fetch_all(self, db, employee_no, *, user_token, period_ids, viewer_identity=None):
        if not user_token or not period_ids or current_switch.get() is not None:
            return []
        open_id = viewer_identity[1] if viewer_identity and viewer_identity[0] == employee_no else await self.resolve_open_id(db, employee_no)
        if not open_id:
            return []
        bind_okr_open_id(employee_no, open_id)
        path = f"/okr/v1/users/{quote(open_id, safe='')}/okrs"
        visible = {}
        for index in range(0, len(period_ids), 10):
            batch = period_ids[index:index + 10]
            offset = 0
            seen = set()
            while True:
                params = {"user_id_type": "open_id", "offset": str(offset), "limit": "10", "lang": "zh_cn", "period_ids": batch}
                try:
                    key = ('okr', id(self._client), hashlib.sha256(user_token.encode()).digest(), path, tuple(batch), offset)
                    data = (await _shared_read(key, lambda: self._client.get_json(path, params, user_token=user_token)))["data"]
                except FeishuClientError as exc:
                    if exc.code == 1001004 and offset == 0:
                        break
                    raise
                rows = data.get("okr_list") or []
                total = int(data["total"]) if data.get("total") is not None else None
                page = tuple(row.get("id") for row in rows)
                if page in seen or (not rows and total is not None and offset < total):
                    raise FeishuClientError("Invalid OKR pagination")
                seen.add(page)
                for row in rows:
                    key = str(row.get("period_id") or "")
                    if key in batch and (item := _visible_row(row)):
                        visible[key] = item
                offset += len(rows)
                if (offset >= total if total is not None else len(rows) < 10):
                    break
        rows = [visible[key] for key in period_ids if key in visible]
        names = await self._load_mention_names(rows) if self._include_mentions and rows else {}
        return [_map_feishu_okr(row, names=names) for row in rows]


def okr_provider_name() -> str:
    return str(getattr(settings, "PERFORMANCE_OKR_PROVIDER", "") or "").strip().lower()


def get_okr_provider(*, include_mentions: bool = False) -> FeishuOkrProvider | None:
    """按配置返回 OKR 数据源；未配置/未知返回 None（前端展示空态）。"""
    name = okr_provider_name()
    if name in ("", "none", "disabled", "off"):
        return None
    if name == "feishu":
        if not okr_enabled():
            return None
        period_ids = [item.strip() for item in (getattr(settings, "PERFORMANCE_OKR_PERIOD_IDS", "") or "").split(",") if item.strip()]
        return FeishuOkrProvider(period_ids=period_ids, include_mentions=include_mentions)
    logger.warning("[okr] 未支持的 PERFORMANCE_OKR_PROVIDER=%s", name)
    return None


async def fetch_employee_okrs(db, employee_no, *, cycle_ref, context, include_mentions=False):
    provider = get_okr_provider(include_mentions=include_mentions)
    http = okr_profile.okr_http.get()
    if not provider or not http or current_switch.get() is not None or context is None or context.switch_session_id or context.subject_type == "SYSTEM_ACCOUNT" or performance_admin_preview_enabled(context):
        return [], {}
    request, response = http
    response.headers.update(okr_profile.NO_STORE)
    if not getattr(context, 'feishu_employee_session', False):
        return [], {"okr_error": "session_required"}
    viewer_no = context.effective_employee_no
    credentials = await viewer_credentials(db, request, viewer_no)
    if not viewer_no or not credentials or not valid_open_id(credentials['viewer']):
        return [], {"okr_error": "session_required"}
    viewer, token = credentials['viewer'], credentials['token']
    cycle = (await db.execute(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == cycle_ref))).scalar_one_or_none()
    if not cycle:
        return [], {}
    periods = await _cycle_period_options(provider, cycle)
    if not periods:
        return [], {}
    extra = {"okr_periods": periods}
    queue_okr_people([viewer_no, employee_no])
    try:
        views = await provider.fetch_all(db, employee_no, user_token=token,
            period_ids=[period.period_id for period in periods], viewer_identity=(viewer_no, viewer))
        return views, extra
    except FeishuClientError as exc:
        if exc.code == 1001002:
            return [], extra
        if exc.code not in (99991663, 99991668, 99991671, 99991677, 99991679):
            raise
    return [], {**extra, "okr_error": "session_required"}


async def cycle_okr_content(db, employee_no, cycle_ref, context, *, include_mentions=False):
    from app.integrations.feishu.feishu_client import authorized_okr_read
    if current_switch.get() is not None or getattr(context, "switch_session_id", None):
        return {"okr": None, "okrs": []}
    try:
        with authorized_okr_read(employee_no, context):
            views, extra = await fetch_employee_okrs(db, employee_no, cycle_ref=cycle_ref, context=context, include_mentions=include_mentions)
        return {"okr": next(iter(views), None), "okrs": views, **extra}
    except Exception as exc:
        logger.warning("[okr] read failed type=%s code=%s", type(exc).__name__, getattr(exc, "code", None))
        return {"okr": None, "okrs": [], "okr_error": "failed"}
