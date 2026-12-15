"""绩效参考内容 · OKR 数据源接入。

内容设置里配置的 OKR 参考内容（`reference_kind='more'`, `reference_value='okr'`）
只登记了「要展示 OKR」，真实的目标/KR/进度必须在填写页按被评估人实时取。

数据源由配置决定：

    PERFORMANCE_OKR_PROVIDER = none | feishu

- ``none``（默认）：不接外部系统，``fetch`` 返回 ``None``，前端展示空态；
- ``feishu``：调用飞书开放平台 OKR v1 接口（tenant_access_token）。

身份按员工实时花名册的邮箱、手机号解析为当前应用的 Open ID；
缺少花名册联系方式时兼容已有 Portal 飞书绑定，不写入人员快照或 SSO 绑定。
"""
from __future__ import annotations

import asyncio
import logging
import re

import httpx
from urllib.parse import quote
from typing import Any, Protocol

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.data.employee_roster_contract import EmployeeRosterContractError, employee_roster_table
from app.integrations.feishu.feishu_client import FeishuClient, FeishuClientError, bind_okr_open_id, get_feishu_client, validate_okr_employee
from app.integrations.feishu.employee_identity import explicit_owners, normalize_contact, open_id as valid_open_id, resolve_candidate, roster_people
from app.performance.models import PerformanceIdentityLink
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
    return [_map_feishu_okr(okr, source=source, names=names) for okr in data.get("okr_list") or [] if isinstance(okr, dict)]


def map_feishu_okr(payload: dict[str, Any], *, source: str = "feishu", names: dict[str, str] | None = None) -> OkrView | None:
    """把飞书 OKR 响应的首个 OKR 归一化，保持 legacy 单周期语义。"""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or not data.get("okr_list"):
        return None
    okr = data["okr_list"][0]
    return _map_feishu_okr(okr if isinstance(okr, dict) else {}, source=source, names=names)


class OkrProvider(Protocol):
    """OKR 数据源协议"""

    name: str

    async def fetch(self, db: AsyncSession, employee_no: str) -> OkrView | None: ...

    async def fetch_all(self, db: AsyncSession, employee_no: str) -> list[OkrView]: ...


class FeishuOkrProvider:
    """飞书 OKR 数据源。"""

    name = "feishu"

    def __init__(self, client: FeishuClient | None = None, period_ids: list[str] | None = None, *, include_mentions: bool = False):
        self._client = client or get_feishu_client()
        self._period_ids = period_ids or []
        self._include_mentions = include_mentions

    async def _load_mention_names(self, payload, names, seen, deadline, include_periods):
        rows = (payload.get("data") or {}).get("okr_list") or []
        ids = set()
        for row in rows if include_periods else rows[:1]:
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

    async def fetch(self, db: AsyncSession, employee_no: str) -> OkrView | None:
        okrs = await self._fetch(db, employee_no, include_periods=False)
        return okrs[0] if okrs else None

    async def fetch_all(self, db: AsyncSession, employee_no: str) -> list[OkrView]:
        return await self._fetch(db, employee_no, include_periods=True)

    async def _fetch(self, db: AsyncSession, employee_no: str, *, include_periods: bool) -> list[OkrView]:
        validate_okr_employee(employee_no)
        open_id = await self.resolve_open_id(db, employee_no)
        if not open_id:
            return []

        bind_okr_open_id(employee_no, open_id)
        params: dict[str, Any] = {
            "user_id_type": "open_id",
            "offset": "0",
            "limit": "10",
            "lang": "zh_cn",
        }
        if self._period_ids:
            params["period_ids"] = self._period_ids
        okrs: list[OkrView] = []
        seen_pages = set()
        offset = 0
        total = None
        names: dict[str, str] = {}
        looked_up: set[str] = set()
        mention_deadline = None
        while True:
            params["offset"] = str(offset)
            try:
                payload = await self._client.get_json(f"/okr/v1/users/{quote(open_id, safe='')}/okrs", params)
            except FeishuClientError as exc:
                reason = 'OKR_NO_DATA' if exc.code == 1001004 else 'FEISHU_REQUEST_FAILED'
                logger.warning('[okr] employee=%s reason=%s code=%s', employee_no, reason, exc.code)
                return []
            if offset == 0 and (payload.get('data') or {}).get('okr_list') == [] and not (payload.get('data') or {}).get('total'):
                logger.info('[okr] employee=%s reason=OKR_NO_DATA', employee_no)
            if self._include_mentions:
                if mention_deadline is None:
                    mention_deadline = asyncio.get_running_loop().time() + 3
                await self._load_mention_names(payload, names, looked_up, mention_deadline, include_periods)
            if not include_periods:
                view = map_feishu_okr(payload, names=names)
                return [view] if view is not None else []
            page = map_feishu_okrs(payload, names=names)
            reported_total = (payload.get("data") or {}).get("total")
            if reported_total is not None:
                total = int(reported_total)
            if not page:
                if total is not None and offset < total:
                    logger.warning("[okr] 飞书分页提前为空 employee=%s offset=%s total=%s", employee_no, offset, total)
                    return []
                break
            page_ids = tuple((view.okr_id, view.period_id) for view in page)
            if page_ids in seen_pages:
                logger.warning("[okr] 飞书返回重复分页 employee=%s offset=%s", employee_no, offset)
                return []
            seen_pages.add(page_ids)
            okrs.extend(page)
            offset += len((payload.get("data") or {}).get("okr_list") or [])
            if total is not None:
                if offset >= total:
                    break
            elif len(page) < 10:
                break
        return okrs


def okr_provider_name() -> str:
    return str(getattr(settings, "PERFORMANCE_OKR_PROVIDER", "") or "").strip().lower()


def get_okr_provider(*, include_mentions: bool = False) -> OkrProvider | None:
    """按配置返回 OKR 数据源；未配置/未知返回 None（前端展示空态）。"""
    name = okr_provider_name()
    if name in ("", "none", "disabled", "off"):
        return None
    if name == "feishu":
        period_ids = [item.strip() for item in (getattr(settings, "PERFORMANCE_OKR_PERIOD_IDS", "") or "").split(",") if item.strip()]
        return FeishuOkrProvider(period_ids=period_ids, include_mentions=include_mentions)
    logger.warning("[okr] 未支持的 PERFORMANCE_OKR_PROVIDER=%s", name)
    return None


async def fetch_employee_okr(db: AsyncSession, employee_no: str, *, include_mentions: bool = False) -> OkrView | None:
    """按被评估人工号取 OKR；数据源未启用或员工无数据时返回 None。"""
    provider = get_okr_provider(include_mentions=True) if include_mentions else get_okr_provider()
    if provider is None:
        return None
    try:
        return await provider.fetch(db, employee_no)
    except Exception:  # noqa: BLE001 - 参考内容是旁路信息，任何异常都不应阻塞填写页
        logger.exception("[okr] 获取 OKR 异常 employee=%s", employee_no)
        return None


async def fetch_employee_okrs(db: AsyncSession, employee_no: str, *, include_mentions: bool = False) -> list[OkrView]:
    """按被评估人工号读取全部可用 OKR 周期。"""
    provider = get_okr_provider(include_mentions=True) if include_mentions else get_okr_provider()
    if provider is None:
        return []
    try:
        return await provider.fetch_all(db, employee_no)
    except Exception:  # noqa: BLE001 - 与单周期参考内容使用相同的空态降级边界
        logger.exception("[okr] 获取全部 OKR 异常 employee=%s", employee_no)
        return []
