"""绩效参考内容 · OKR 数据源接入。

内容设置里配置的 OKR 参考内容（`reference_kind='more'`, `reference_value='okr'`）
只登记了「要展示 OKR」，真实的目标/KR/进度必须在填写页按被评估人实时取。

数据源由配置决定：

    PERFORMANCE_OKR_PROVIDER = none | feishu

- ``none``（默认）：不接外部系统，``fetch`` 返回 ``None``，前端展示空态；
- ``feishu``：调用飞书开放平台 OKR v1 接口（周期目录使用应用身份，正文使用查看人身份）。

身份按员工实时花名册的邮箱、手机号解析为当前应用的 Open ID；
缺少花名册联系方式时兼容已有 Portal 飞书绑定，不写入人员快照或 SSO 绑定。
"""
from __future__ import annotations

import asyncio
import logging
import re

import httpx
from urllib.parse import quote
from typing import Any
from datetime import datetime
from zoneinfo import ZoneInfo
from time import monotonic

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.data.employee_roster_contract import EmployeeRosterContractError, employee_roster_table
from app.integrations.feishu.feishu_client import FeishuClient, FeishuClientError, bind_okr_open_id, get_feishu_client, validate_okr_employee
from app.integrations.feishu.employee_identity import explicit_owners, normalize_contact, open_id as valid_open_id, resolve_candidate, roster_people
from app.performance.models import PerformanceIdentityLink, PerformanceCycle
from app.identity_switch.service import current_switch
from app.performance.auth_context import performance_admin_preview_enabled, resolve_performance_employee_no
from app.performance import okr_profile
from app.performance.okr_profile import OPEN_ID
from app.users.models import User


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


async def _period_catalog(client):
    global _period_cache
    async with _period_lock:
        if _period_cache and _period_cache[0] is client and monotonic() < _period_cache[1]:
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
                    periods[str(item["id"])] = (start, end)
            if not data.get("has_more"):
                break
            token = data.get("page_token")
            if not token or token in seen:
                raise FeishuClientError("Invalid OKR period pagination")
            seen.add(token)
            params["page_token"] = token
        _period_cache = (client, monotonic() + 60, periods)
        return periods


def matching_periods(periods, cycle, allowed, today):
    start = cycle.start_at.astimezone(BEIJING).date()
    end = cycle.end_at.astimezone(BEIJING).date()
    return sorted((key for key, (first, last) in periods.items()
                   if start <= first <= today and first <= last <= end and (not allowed or key in allowed)),
                  key=lambda key: (periods[key], key), reverse=True)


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


class FeishuOkrProvider:
    """飞书 OKR 数据源。"""

    name = "feishu"

    def __init__(self, client: FeishuClient | None = None, period_ids: list[str] | None = None, *, include_mentions: bool = False):
        self._client = client or get_feishu_client()
        self._period_ids = period_ids or []
        self._include_mentions = include_mentions

    async def _load_mention_names(self, rows, names, seen, deadline):
        ids = set()
        for row in rows:
            for objective in row.get("objective_list") or [] if isinstance(row, dict) else []:
                if isinstance(objective, dict):
                    ids.update(_mentioned_users(objective))
                    for kr in objective.get("kr_list") or []:
                        if isinstance(kr, dict):
                            ids.update(_mentioned_users(kr))
        pending = sorted(ids - seen)[:max(0, 20 - len(seen))]
        if not pending or asyncio.get_running_loop().time() >= deadline:
            return
        seen.update(pending)
        limit = asyncio.Semaphore(5)

        async def lookup(open_id):
            async with limit:
                try:
                    result = await self._client.get_user_info(open_id)
                    user = result.get("data", {}).get("user", {}) if result.get("code") == 0 else {}
                    name = user.get("name")
                    if user.get("open_id") == open_id and isinstance(name, str) and name.strip() and "@" not in name:
                        names[open_id] = name.strip()
                except (FeishuClientError, httpx.HTTPError, ValueError, TypeError, AttributeError):
                    pass

        try:
            async with asyncio.timeout_at(deadline):
                await asyncio.gather(*(lookup(open_id) for open_id in pending))
        except TimeoutError:
            pass

    async def resolve_open_id(self, db: AsyncSession, employee_no: str) -> str | None:
        """employee_no → current application's Feishu open_id."""
        if not employee_no:
            return None
        validate_okr_employee(employee_no)
        no = employee_no.strip()
        explicit = valid_open_id((await db.execute(
            select(User.feishu_user_id)
            .join(PerformanceIdentityLink, PerformanceIdentityLink.portal_user_id == User.id)
            .where(PerformanceIdentityLink.employee_no == no, PerformanceIdentityLink.is_active.is_(True), User.is_active.is_(True))
        )).scalar_one_or_none())
        try:
            people = await roster_people(db, employee_roster_table(), {no})
        except EmployeeRosterContractError:
            return explicit
        _, status, contacts = people.get(no, (None, None, ()))
        if status == 'DUPLICATE_EMPLOYEE':
            logger.warning('[okr] employee=%s reason=DUPLICATE_EMPLOYEE', no)
            return None
        if not contacts:
            if not explicit:
                reason = 'CONTACT_NOT_MATCHED' if status in ('在职', '离职') else 'UNKNOWN_EMPLOYMENT_STATUS'
                logger.info('[okr] employee=%s reason=%s', no, reason)
            return explicit
        payload = {field + 's': [value] for field, value in contacts}

        async def lookup(include_resigned):
            result = await self._client.resolve_user_ids({**payload, 'include_resigned': include_resigned})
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
        uid, reason = resolve_candidate(status, current, history, explicit, history_confirmed=confirmed)
        if uid and (await explicit_owners(db, {uid})).get(uid, no) != no:
            uid, reason = None, 'IDENTITY_OWNER_CONFLICT'
        if not uid:
            logger.warning('[okr] employee=%s reason=%s', no, reason)
        return uid

    async def fetch_all(self, db, employee_no, *, user_token, period_ids):
        if not user_token or not period_ids or current_switch.get() is not None:
            return []
        open_id = await self.resolve_open_id(db, employee_no)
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
                    data = (await self._client.get_json(path, params, user_token=user_token))["data"]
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
        names = {}
        if self._include_mentions and rows:
            await self._load_mention_names(rows, names, set(), asyncio.get_running_loop().time() + 3)
        return [_map_feishu_okr(row, names=names) for row in rows]


def okr_provider_name() -> str:
    return str(getattr(settings, "PERFORMANCE_OKR_PROVIDER", "") or "").strip().lower()


def get_okr_provider(*, include_mentions: bool = False) -> FeishuOkrProvider | None:
    """按配置返回 OKR 数据源；未配置/未知返回 None（前端展示空态）。"""
    name = okr_provider_name()
    if name in ("", "none", "disabled", "off"):
        return None
    if name == "feishu":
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
    config = okr_profile.profile_config()
    if not config or not request.headers.get("authorization"):
        return [], {"okr_error": "unavailable"}
    viewer_no = await resolve_performance_employee_no(db, context)
    viewer = await provider.resolve_open_id(db, viewer_no) if viewer_no else None
    if not viewer or not OPEN_ID.fullmatch(viewer):
        return [], {"okr_error": "unavailable"}
    session = okr_profile.profile_session_key(request)
    token = okr_profile.viewer_token(request, session, viewer)
    if token:
        cycle = (await db.execute(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == cycle_ref))).scalar_one_or_none()
        if not cycle:
            return [], {}
        periods = matching_periods(await _period_catalog(provider._client), cycle, provider._period_ids, datetime.now(BEIJING).date())
        try:
            return await provider.fetch_all(db, employee_no, user_token=token, period_ids=periods), {}
        except FeishuClientError as exc:
            if exc.code == 1001002:
                return [], {}
            if exc.code not in (99991663, 99991668, 99991671, 99991677):
                raise
    auth = okr_profile.start_profile_auth(request, response, config[0], session, viewer, scope=okr_profile.OKR_SCOPE)
    return [], {"okr_authorize_url": auth["authorize_url"]}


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
