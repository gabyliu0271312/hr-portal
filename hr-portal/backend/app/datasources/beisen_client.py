"""北森 OpenAPI 客户端

支持两套：
- BeisenReportClient：报表中心（GridHeader / GridData）
- BeisenApiClient：通用 OpenAPI（如 SearchCostCenter）
- FeishuSheetClient：飞书在线表格读取

Token 缓存：每个 (AppKey, AppSecret) 独立缓存到内存。
失败重试：调用方负责（这里只暴露原始错误，让 router 决定如何记录到 sync_runs）。
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse
import re

import httpx

logger = logging.getLogger(__name__)

_PAGE_KEYS = ("pageIndex", "pageNo", "page", "currentPage", "PageIndex", "PageNo")
_SIZE_KEYS = ("pageSize", "page_size", "size", "limit", "PageSize")
_TOTAL_KEYS = ("totalRecords", "totalCount", "total", "recordsTotal", "Total")
_MORE_KEYS = ("hasMore", "has_more", "HasMore", "more", "hasNext", "hasNextPage")
_PAGE_COUNT_KEYS = ("totalPages", "pageCount", "total_pages")
_TRUNCATION_KEYS = ("truncated", "isTruncated", "is_truncated", "partial", "isPartial")


def _snapshot(total, received, settings):
    from app.datasources.policy import SnapshotEvidence, snapshot_scope

    return SnapshotEvidence(expected_rows=total, received_rows=received, pagination_complete=True, scope=snapshot_scope(settings))


_SCOPE_KEYS = ('reportId', 'scopeId', 'scopeVersion', 'filterHash', 'snapshotId', 'snapshotVersion', 'revision')


def _page_scope(meta):
    return {key: meta[key] for key in _SCOPE_KEYS if key in meta}


def _page_meta(payload, section):
    meta = payload | section
    for key in _PAGE_KEYS + _SIZE_KEYS + _TOTAL_KEYS + _MORE_KEYS + _PAGE_COUNT_KEYS + _TRUNCATION_KEYS + _SCOPE_KEYS + ('success',):
        if key in payload and key in section and str(payload[key]) != str(section[key]):
            meta["truncated"] = True
    return meta


def _page_total(meta):
    totals = {str(meta[key]) for key in _TOTAL_KEYS if key in meta}
    if len(totals) == 1:
        value = totals.pop()
        if re.fullmatch(r"[1-9][0-9]{0,18}", value):
            return int(value)
    return None


def _consistent_page(meta, total, received, page, size, count):
    return (
        total is not None and _page_total(meta) == total and received <= total
        and 0 < count <= size and (received == total or count == size)
        and all(str(meta[k]) == str(page) for k in _PAGE_KEYS if k in meta)
        and all(str(meta[k]) == str(size) for k in _SIZE_KEYS if k in meta)
        and all(str(meta[k]) == str((total + size - 1) // size) for k in _PAGE_COUNT_KEYS if k in meta)
        and all(meta[k] is (received < total) for k in _MORE_KEYS if k in meta)
        and all(meta.get(k, False) is False for k in _TRUNCATION_KEYS)
        and (received < total or not any(meta.get(k) for k in ('nextPageToken', 'next_page_token', 'nextCursor', 'next_cursor', 'nextPage', 'next')))
        and meta.get("success", True) is True
    )


@dataclass
class _TokenCache:
    token: str
    expires_at: float  # Unix 时间戳


_token_store: dict[str, _TokenCache] = {}


async def _get_token(
    token_url: str,
    app_key: str,
    app_secret: str,
    timeout: float = 15.0,
) -> str:
    """获取 token，带 4 分钟缓存（北森 token 通常 7200s 有效）

    北森 token 接口要求 application/x-www-form-urlencoded 提交。
    """
    cache_key = hashlib.sha256(json.dumps([token_url, app_key, app_secret]).encode()).hexdigest()
    now = time.time()
    cached = _token_store.get(cache_key)
    if cached and cached.expires_at > now + 60:
        return cached.token

    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            token_url,
            data={
                "app_key": app_key,
                "app_secret": app_secret,
                "grant_type": "client_credentials",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        resp.raise_for_status()
        data = resp.json()
        if "access_token" not in data:
            raise RuntimeError(f"北森 token 接口返回异常: {data}")
        ttl = int(data.get("expires_in", 3600))
        token = data["access_token"]
        _token_store[cache_key] = _TokenCache(token=token, expires_at=now + ttl)
        return token


# ===== 北森报表 API =====


class BeisenReportClient:
    def __init__(self, settings: dict, secrets: dict):
        self.settings = dict(settings)
        self.token_url = settings.get("BEISEN_TOKEN_URL", "")
        self.header_url = settings.get("BEISEN_HEADER_URL", "")
        self.data_url = settings.get("BEISEN_DATA_URL", "")
        self.report_id = settings.get("BEISEN_REPORT_ID", "")
        self.app_key = secrets.get("BEISEN_APP_KEY", "")
        self.app_secret = secrets.get("BEISEN_APP_SECRET", "")

    def _validate(self) -> None:
        missing = [
            n for n, v in [
                ("BEISEN_TOKEN_URL", self.token_url),
                ("BEISEN_DATA_URL", self.data_url),
                ("BEISEN_REPORT_ID", self.report_id),
                ("BEISEN_APP_KEY", self.app_key),
                ("BEISEN_APP_SECRET", self.app_secret),
            ] if not v
        ]
        if missing:
            raise RuntimeError(f"北森报表 API 配置缺失: {', '.join(missing)}")

    async def get_token(self) -> str:
        self._validate()
        return await _get_token(self.token_url, self.app_key, self.app_secret)

    def report_fields(self, payload):
        data = payload.get('data')
        if (not isinstance(data, dict) or not isinstance(data.get('columns'), list)
                or any(part.get('success', True) is not True or str(part.get('code', 0)) not in {'0', '200'}
                       or str(part.get('reportId', self.report_id)) != str(self.report_id)
                       or any(part.get(key, False) is not False for key in _MORE_KEYS + _TRUNCATION_KEYS)
                       for part in (payload, data))):
            raise ValueError('来源表头无效或不完整')
        fields = {}
        for column in data['columns']:
            key = column.get('id')
            name = column.get('title')
            if (not isinstance(key, str) or not key.strip() or key != key.strip() or key in fields
                    or not isinstance(name, str) or not name.strip()):
                raise ValueError('来源字段缺少标识、名称或标识重复')
            raw = column.get('dataType', column.get('data_type', column.get('type')))
            if raw is not None and type(raw) not in (str, int):
                raise ValueError('来源字段类型无效')
            kind = str(raw).strip().lower()
            kind = {'text': 'string', 'boolean': 'bool', 'integer': 'number', 'decimal': 'number'}.get(kind, kind)
            if kind not in {'string', 'number', 'bool', 'date', 'datetime', 'enum'}:
                kind = 'unknown'
            field = dict(source_id=key, code=key, name=name, data_type=kind, raw_type=raw)
            for attr, source in [('field_code', 'fieldCode'), ('entity_code', 'entityCode'),
                                 ('role', 'role'), ('description', 'description')]:
                value = column.get(source, column.get(attr))
                if value is not None:
                    if not isinstance(value, str):
                        raise ValueError('来源字段结构无效')
                    field[attr] = value
            if any(column.get(flag, False) is not False for flag in ('isSensitive', 'is_sensitive', 'sensitive')):
                field['is_sensitive'] = True
            fields[key] = field
        return list(fields.values())

    async def discover_fields(self, *, metadata_only=False) -> list[dict]:
        """读取报表表头；元数据模式不读取样本。"""
        import asyncio

        self._validate()
        if not self.header_url:
            raise RuntimeError("北森报表缺少表头接口地址，无法发现字段")
        token = await self.get_token()
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(timeout=30.0) as client:
            header_response = await client.get(
                self.header_url, params={"reportId": self.report_id}, headers=headers
            )
            header_response.raise_for_status()
            if metadata_only:
                return self.report_fields(header_response.json())
            columns = (header_response.json().get("data") or {}).get("columns") or []
            if not columns:
                raise RuntimeError("北森报表未返回表头字段")
            samples: dict[str, list] = {}
            try:
                await asyncio.sleep(1.2)
                sample_response = await client.get(
                    self.data_url,
                    params={"reportId": self.report_id, "page": 1, "pageSize": 50},
                    headers=headers,
                )
                sample_response.raise_for_status()
                rows = (sample_response.json().get("data") or {}).get("datas") or []
                for row in rows[:20]:
                    if not isinstance(row, dict):
                        continue
                    for key, value in row.items():
                        if value in (None, ""):
                            continue
                        bucket = samples.setdefault(str(key), [])
                        if len(bucket) < 3:
                            bucket.append(value)
            except Exception as error:  # 样本读取失败不影响表头发现
                logger.warning("[beisen] 样本行读取失败，仅返回表头: %s", error)
        fields = []
        for column in columns:
            uuid = str(column.get("id") or "")
            fields.append({
                "source_key": uuid,
                "label": str(column.get("title") or uuid),
                "sample_values": samples.get(uuid, []),
            })
        return fields

    def _verify_report_fields(self, payload, expected):
        actual = {field['source_id']: field for field in self.report_fields(payload)}
        if (not isinstance(expected, list) or not expected
                or any(actual.get(field['source_id']) != field for field in expected)
                or len({field['source_id'] for field in expected}) != len(expected)):
            raise ValueError('来源字段已变更，请重新核对')

    async def get_grid_data(
        self,
        page_size: int = 1000,
        timeout: float = 60.0,
        uuid_to_code: dict[str, str] | None = None,
        title_to_code: dict[str, str] | None = None,
        *, raw_records=False, expected_fields=None,
    ) -> list[dict]:
        """拉取报表全量数据，把数据行的 UUID key 翻译成英文 column_code。

        翻译优先级（每个数据列 key）：
          1) uuid_to_code[key]      —— 已注册字段，按 UUID 锚点翻译(最稳定)
          2) title_to_code[title]   —— 新字段:UUID 未注册,用表头中文名匹配已建 code
          3) 表头 title(中文)       —— 全新字段,交给 _ensure_columns 生成英文 code
          4) 原 key                 —— 无表头信息,原样保留

        uuid_to_code/title_to_code 由调用方(sync_service)从 table_columns 的
        source_field_id/column_label 预加载传入。

        429 限频处理：每两次请求间至少 sleep 1.2s；遇 429 指数退避(最多5次)。
        """
        import asyncio

        self.snapshot_evidence = None
        uuid_to_code = uuid_to_code or {}
        title_to_code = title_to_code or {}
        self._validate()
        token = await _get_token(self.token_url, self.app_key, self.app_secret)
        headers = {"Authorization": f"Bearer {token}"}

        async def _get_with_retry(client: httpx.AsyncClient, url: str, params: dict) -> httpx.Response:
            """带 429 退避重试"""
            for attempt in range(5):
                resp = await client.get(url, params=params, headers=headers)
                if resp.status_code != 429:
                    resp.raise_for_status()
                    return resp
                wait = 2 ** (attempt + 1)  # 2s, 4s, 8s, 16s, 32s
                await asyncio.sleep(wait)
            # 最后一次仍失败抛出
            resp.raise_for_status()
            return resp

        async with httpx.AsyncClient(timeout=timeout) as client:
            # 1) 拉表头（可选）：建 UUID→title 映射
            uuid_to_title: dict[str, str] = {}
            if expected_fields is not None and (not raw_records or not self.header_url):
                raise ValueError('缺少来源表头核验依据')
            if self.header_url:
                try:
                    h_resp = await _get_with_retry(
                        client, self.header_url, {"reportId": self.report_id}
                    )
                    h_json = h_resp.json()
                    if expected_fields is not None:
                        self._verify_report_fields(h_json, expected_fields)
                    columns = h_json.get("data", {}).get("columns") or []
                    uuid_to_title = {c["id"]: c.get("title", c["id"]) for c in columns if "id" in c}
                except Exception:
                    if expected_fields is not None:
                        raise ValueError('来源表头核验失败，请重新匹配') from None
                    uuid_to_title = {}
                # 表头与数据接口之间也加间隔
                await asyncio.sleep(1.2)

            # 2) 探测北森可接受的最大单页大小（pageSize 过大会 400），从大到小降级。
            #    目的：用尽量大的单页一次拉全，绕开北森分页无稳定排序导致的页间重叠丢数。
            def _row_hash(r) -> str | None:
                try:
                    return hashlib.sha256(
                        json.dumps(r, sort_keys=True, ensure_ascii=False).encode("utf-8")
                    ).hexdigest()
                except (TypeError, ValueError):
                    return None

            async def _fetch_page(p: int, size: int):
                resp = await _get_with_retry(
                    client,
                    self.data_url,
                    {"reportId": self.report_id, "page": p, "pageSize": size},
                )
                payload = resp.json()
                section = payload.get("data") or {}
                if payload.get("success") is False or str(payload.get("code", 0)) not in {"0", "200"}:
                    raise RuntimeError("北森报表返回失败")
                if expected_fields is not None:
                    for part in (payload, section):
                        if str(part.get('reportId', self.report_id)) != str(self.report_id):
                            raise ValueError('报表身份不一致')
                        if 'columns' in part:
                            self._verify_report_fields({'data': {'columns': part['columns']}}, expected_fields)
                return _page_meta(payload, section)

            # 候选单页大小：从传入值起步，仅向下降级（不超过传入上限，避免无谓的 400 探测）
            _cands: list[int] = []
            for c in (page_size, 1000, 500):
                if isinstance(c, int) and 0 < c <= page_size and c not in _cands:
                    _cands.append(c)
            _cands.sort(reverse=True)

            effective_size = 0
            first_section: dict | None = None
            for cand in _cands:
                try:
                    first_section = await _fetch_page(1, cand)
                    effective_size = cand
                    logger.info("[beisen] 单页大小探测：pageSize=%d 可用", cand)
                    break
                except httpx.HTTPStatusError as e:
                    if e.response is not None and e.response.status_code == 400:
                        logger.warning("[beisen] pageSize=%d 被拒(400)，降级重试", cand)
                        await asyncio.sleep(1.2)
                        continue
                    raise
            if first_section is None:
                raise RuntimeError("北森报表所有候选 pageSize 均被拒绝(400)")

            # 3) 拉取（抗分页重叠 + 乱序）：北森分页查询无稳定排序，单页可能整页与他页重叠。
            #    策略：一轮翻完所有页并整行去重；若未收齐 total，再整轮重扫，
            #    直到收齐 total 或某一整轮零新增为止（乱序下多轮可逐步把漏行捞全）。
            seen_hashes: set[str] = set()
            datas: list = []
            expected = _page_total(first_section)
            total = expected or 0
            complete = expected is not None
            MAX_PAGES = 500       # 单轮安全阀
            MAX_ROUNDS = 8        # 多轮重扫上限
            total_requests = 0

            def _absorb(rows: list) -> int:
                added = 0
                for r in rows:
                    h = _row_hash(r)
                    if raw_records and (not isinstance(r, dict) or h in seen_hashes):
                        raise ValueError('来源记录不规范或批内重复')
                    if h is None or h not in seen_hashes:
                        if h is not None:
                            seen_hashes.add(h)
                        datas.append(r)
                        added += 1
                return added

            done = False
            for rnd in range(1, MAX_ROUNDS + 1):
                round_added = 0
                page = 1
                section = first_section if rnd == 1 else await _fetch_page(1, effective_size)
                if rnd > 1:
                    total_requests += 1
                while page <= MAX_PAGES:
                    page_rows = section.get("datas") or []
                    if not page_rows:
                        break
                    added = _absorb(page_rows)
                    complete = (
                        complete and rnd == 1 and isinstance(page_rows, list)
                        and all(isinstance(row, dict) for row in page_rows)
                        and added == len(page_rows)
                        and _page_scope(section) == _page_scope(first_section)
                        and str(section.get("reportId", self.report_id)) == str(self.report_id)
                        and _consistent_page(section, expected, len(datas), page, effective_size, added)
                    )
                    round_added += added
                    logger.info(
                        "[beisen] round=%d page=%d 返回=%d 新增=%d 累计=%d/%s pageSize=%d",
                        rnd, page, len(page_rows), added, len(datas), total, effective_size,
                    )
                    if (total and len(datas) >= total) or any(section.get(k) is False for k in _MORE_KEYS) or (not total and not added):
                        done = True
                        break
                    if page == MAX_PAGES:
                        break
                    page += 1
                    await asyncio.sleep(1.2)
                    section = await _fetch_page(page, effective_size)
                    total_requests += 1
                if done:
                    break
                logger.info("[beisen] round=%d 完成,本轮新增=%d 累计=%d/%s", rnd, round_added, len(datas), total)
                # 一整轮没捞到任何新行 → 北森已无更多可返回的数据,停
                if round_added == 0:
                    break
                await asyncio.sleep(1.2)

            if total and len(datas) < total:
                logger.warning(
                    "[beisen] ⚠ 多轮重扫后仍未收齐:实拉=%d / total=%d (报表 report=%s)",
                    len(datas), total, self.report_id,
                )
            logger.info(
                "[beisen] 报表拉取完成 report=%s total=%s 实拉(去重后)=%d 请求次数=%d pageSize=%d",
                self.report_id, total, len(datas), total_requests + 1, effective_size,
            )

            # 4) key 翻译:UUID锚点 > title对应已建code > title(中文,新字段) > 原key
            def translate_key(k: str) -> str:
                if k in uuid_to_code:
                    return uuid_to_code[k]
                title = uuid_to_title.get(k)
                if title and title in title_to_code:
                    return title_to_code[title]
                if title:
                    return title  # 全新字段:用中文名,_ensure_columns 会生成英文 code
                return k

            if complete and done and len(datas) == expected:
                self.snapshot_evidence = _snapshot(expected, len(datas), self.settings)
            if raw_records or not (uuid_to_title or uuid_to_code or title_to_code):
                return datas
            translated = []
            for row in datas:
                if isinstance(row, dict):
                    translated.append({translate_key(k): v for k, v in row.items()})
                else:
                    translated.append(row)
            return translated


# ===== 北森通用 OpenAPI（SearchCostCenter 等）=====


class BeisenApiClient:
    def __init__(self, settings: dict, secrets: dict):
        self.settings = dict(settings)
        self.token_url = settings.get("BEISEN_API_TOKEN_URL", "")
        self.data_url = settings.get("BEISEN_API_DATA_URL", "")
        self.method = (settings.get("BEISEN_API_METHOD") or "POST").upper()
        self.body_template = settings.get("BEISEN_API_BODY_TEMPLATE", "")
        self.app_key = secrets.get("BEISEN_API_APP_KEY", "")
        self.app_secret = secrets.get("BEISEN_API_APP_SECRET", "")

    def _validate(self) -> None:
        missing = [
            n for n, v in [
                ("BEISEN_API_TOKEN_URL", self.token_url),
                ("BEISEN_API_DATA_URL", self.data_url),
                ("BEISEN_API_APP_KEY", self.app_key),
                ("BEISEN_API_APP_SECRET", self.app_secret),
            ] if not v
        ]
        if missing:
            raise RuntimeError(f"北森接口 API 配置缺失: {', '.join(missing)}")

    async def get_token(self) -> str:
        self._validate()
        return await _get_token(self.token_url, self.app_key, self.app_secret)

    @staticmethod
    def _page_value(payload: dict, names: tuple[str, ...]):
        for name in names:
            if name in payload and payload[name] not in (None, ""):
                return payload[name], name
        return None, None

    @classmethod
    def _extract_page(cls, data) -> tuple[list[dict], dict]:
        """提取数据页和分页元数据，不丢弃 wrapper 中的 total/hasMore。"""
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)], {}
        if not isinstance(data, dict):
            return [], {}
        nested = data.get("data") or data.get("Data")
        meta = _page_meta(data, nested) if isinstance(nested, dict) else dict(data)
        for key in ("items", "Items", "datas", "Datas", "Result", "results", "data", "Data"):
            value = meta.get(key)
            if isinstance(value, list):
                items = [item for item in value if isinstance(item, dict)]
                if len(items) != len(value):
                    meta["truncated"] = True
                return items, meta
        return [], meta

    @staticmethod
    def _row_identity(row: dict) -> str:
        import hashlib
        return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()

    async def fetch(self, timeout: float = 30.0) -> list[dict]:
        """拉取北森通用 API 的全部分页数据。

        支持 page/pageNo/pageIndex/currentPage 与 pageSize/page_size/size/limit
        常见命名；若响应没有 total/hasMore 分页证据，则保持兼容，仅执行一次请求。
        """
        self.snapshot_evidence = None
        self._validate()
        token = await _get_token(self.token_url, self.app_key, self.app_secret)
        body: dict = {}
        valid_body = True
        if self.body_template:
            try:
                body = json.loads(self.body_template) if isinstance(self.body_template, str) else dict(self.body_template)
            except (json.JSONDecodeError, TypeError, ValueError):
                valid_body = False
        headers = {"Authorization": f"Bearer {token}"}

        async with httpx.AsyncClient(timeout=timeout) as client:
            async def request_page(request_body: dict):
                if self.method == "GET":
                    response = await client.get(self.data_url, headers=headers, params=request_body)
                else:
                    response = await client.request(
                        self.method, self.data_url, headers={**headers, "Content-Type": "application/json"},
                        json=request_body,
                    )
                response.raise_for_status()
                data = response.json()
                if isinstance(data, dict) and "code" in data and str(data.get("code")) not in ("200", "0"):
                    raise RuntimeError(f"北森接口返回错误 (code={data.get('code')}): {data.get('message') or '未知错误'}")
                return self._extract_page(data)

            first_items, meta = await request_page(body)
            initial_scope = _page_scope(meta)
            expected = _page_total(meta)
            total, _ = self._page_value(meta, _TOTAL_KEYS + ("count",))
            current, page_key = self._page_value(body, _PAGE_KEYS)
            if page_key is None:
                current, page_key = self._page_value(meta, _PAGE_KEYS)
            size, size_key = self._page_value(body, _SIZE_KEYS)
            if size_key is None:
                size, size_key = self._page_value(meta, _SIZE_KEYS)
            try:
                total = int(total) if total is not None else None
            except (TypeError, ValueError):
                total = None
            try:
                current = int(current) if current is not None else 1
            except (TypeError, ValueError):
                current = 1
            try:
                size = max(1, int(size)) if size is not None else max(len(first_items), 100)
            except (TypeError, ValueError):
                size = max(len(first_items), 100)

            rows: list[dict] = []
            seen: set[str] = set()

            complete = (
                valid_body and current == 1 and expected is not None
                and all(str(body[k]) == "1" for k in _PAGE_KEYS if k in body)
                and all(str(body[k]) == str(size) for k in _SIZE_KEYS if k in body)
                and not any(k in body for k in ("offset", "cursor", "pageToken", "page_token"))
            )
            items = first_items
            for page in range(1, 1001):
                before = len(rows)
                for item in items:
                    identity = self._row_identity(item)
                    if identity not in seen:
                        seen.add(identity)
                        rows.append(item)
                complete = (
                    complete and len(rows) - before == len(items) and _page_scope(meta) == initial_scope
                    and _consistent_page(meta, expected, len(rows), page, size, len(items))
                )
                has_more, _ = self._page_value(meta, _MORE_KEYS)
                if total is not None and len(rows) >= total:
                    if complete:
                        self.snapshot_evidence = _snapshot(expected, len(rows), self.settings)
                    break
                if not items or has_more is False or page == 1000:
                    break
                if has_more is not True and (total is None or len(rows) == before):
                    break
                current += 1
                next_body = dict(body)
                next_body[page_key or "pageIndex"] = current
                next_body[size_key or "pageSize"] = size
                items, meta = await request_page(next_body)
            if total is not None and len(rows) < total:
                logger.warning("[beisen_api] 分页拉取未收齐: received=%d total=%d url=%s", len(rows), total, self.data_url)
            return rows



# ===== 通用 HTTP API =====


class HttpGenericClient:
    def __init__(self, settings: dict, secrets: dict):
        self.settings = dict(settings)
        self.base_url = settings.get("HTTP_BASE_URL", "").rstrip("/")
        self.path = settings.get("HTTP_PATH", "")
        self.method = (settings.get("HTTP_METHOD") or "GET").upper()
        self.headers_extra = settings.get("HTTP_HEADERS", "")
        self.body_template = settings.get("HTTP_BODY_TEMPLATE", "")
        self.auth_type = settings.get("HTTP_AUTH_TYPE", "none")
        self.credential = secrets.get("HTTP_CREDENTIAL", "")

    async def fetch(self, timeout: float = 30.0) -> list[dict]:
        self.snapshot_evidence = None
        if not self.base_url:
            raise RuntimeError("HTTP_BASE_URL 必填")
        url = self.base_url + (self.path or "")

        headers: dict[str, str] = {}
        import json
        if self.headers_extra:
            try:
                headers.update(json.loads(self.headers_extra))
            except json.JSONDecodeError:
                raise ValueError("HTTP 请求头配置无效") from None
        if self.auth_type == "bearer" and self.credential:
            headers["Authorization"] = f"Bearer {self.credential}"
        elif self.auth_type == "api_key_header" and self.credential:
            # 约定 credential 格式 "HeaderName=Value"
            if "=" in self.credential:
                k, v = self.credential.split("=", 1)
                headers[k.strip()] = v.strip()
        elif self.auth_type == "basic" and self.credential:
            import base64
            encoded = base64.b64encode(self.credential.encode()).decode()
            headers["Authorization"] = f"Basic {encoded}"

        body: dict = {}
        if self.body_template:
            try:
                body = json.loads(self.body_template)
            except json.JSONDecodeError:
                raise ValueError("HTTP 请求参数配置无效") from None

        async with httpx.AsyncClient(timeout=timeout) as client:
            if self.method == "GET":
                resp = await client.get(url, headers=headers, params=body)
            else:
                headers.setdefault("Content-Type", "application/json")
                resp = await client.request(self.method, url, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list):
                return data
            if not isinstance(data, dict):
                return []
            meta = data
            rows = []
            for k in ("data", "items", "Items", "result", "Result"):
                value = data.get(k)
                if isinstance(value, list):
                    rows = value
                    break
                if isinstance(value, dict):
                    nested = next((value[key] for key in ("items", "Items", "data") if isinstance(value.get(key), list)), None)
                    if nested is not None:
                        rows, meta = nested, _page_meta(data, value)
                        break
            total = _page_total(meta)
            if (isinstance(body, dict) and not urlparse(url).query and not resp.headers.get('link')
                    and not any(key in body for key in ('offset', 'cursor', 'pageToken', 'page_token'))
                    and all(str(body[key]) == '1' for key in _PAGE_KEYS if key in body)
                    and any(key in meta for key in _PAGE_KEYS) and any(key in meta for key in _MORE_KEYS)
                    and total == len(rows) and all(isinstance(row, dict) for row in rows)
                    and str(meta.get('code', 0)) in {'0', '200'}
                    and _consistent_page(meta, total, len(rows), 1, total, len(rows))):
                self.snapshot_evidence = _snapshot(total, len(rows), self.settings)
            return rows


# ===== 飞书在线表格 =====


class FeishuBitableClient:
    """Independent warehouse client for a single Feishu Bitable table."""

    def __init__(self, settings: dict, secrets: dict):
        self.settings, self.secrets = settings, secrets
        self.base_url = str(settings.get("FEISHU_BASE_URL") or "https://open.feishu.cn").rstrip("/")

    async def _tenant_token(self, client: httpx.AsyncClient) -> str:
        app_id = str(self.secrets.get("FEISHU_APP_ID") or "")
        app_secret = str(self.secrets.get("FEISHU_APP_SECRET") or "")
        if not app_id or not app_secret:
            raise RuntimeError("飞书 App ID / App Secret 未配置")
        response = await client.post(
            f"{self.base_url}/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": app_id, "app_secret": app_secret},
        )
        response.raise_for_status()
        body = response.json()
        token = body.get("tenant_access_token")
        if body.get("code", 0) != 0 or not token:
            raise RuntimeError(f"飞书访问凭证获取失败: {body.get('msg') or body.get('code')}")
        return str(token)

    async def discover_fields(self) -> list[dict]:
        """读取多维表格字段定义，并取一页记录作为样本。"""
        app_token = str(self.settings.get("FEISHU_BITABLE_APP_TOKEN") or "")
        table_id = str(self.settings.get("FEISHU_BITABLE_TABLE_ID") or "")
        if not app_token or not table_id:
            raise RuntimeError("飞书多维表格 App Token / 数据表 ID 未配置")
        async with httpx.AsyncClient(timeout=30.0) as client:
            token = await self._tenant_token(client)
            auth = {"Authorization": f"Bearer {token}"}
            fields_response = await client.get(
                f"{self.base_url}/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/fields",
                params={"page_size": 100}, headers=auth,
            )
            fields_response.raise_for_status()
            fields_body = fields_response.json()
            if fields_body.get("code", 0) != 0:
                raise RuntimeError(f"飞书多维表格字段读取失败: {fields_body.get('msg') or fields_body.get('code')}")
            names = [
                str(item.get("field_name") or "")
                for item in (fields_body.get("data") or {}).get("items") or []
                if item.get("field_name")
            ]
            samples: dict[str, list] = {}
            try:
                records_response = await client.get(
                    f"{self.base_url}/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records",
                    params={"page_size": 20}, headers=auth,
                )
                records_response.raise_for_status()
                for item in (records_response.json().get("data") or {}).get("items") or []:
                    values = item.get("fields") or {}
                    for name, value in values.items():
                        if value in (None, "", []):
                            continue
                        bucket = samples.setdefault(str(name), [])
                        if len(bucket) < 3:
                            bucket.append(value)
            except Exception as error:  # 样本读取失败不影响字段发现
                logger.warning("[feishu_bitable] 样本记录读取失败，仅返回字段: %s", error)
        return [{"source_key": name, "label": name, "sample_values": samples.get(name, [])} for name in names]

    async def fetch(self) -> list[dict]:
        self.snapshot_evidence = None
        app_id = str(self.secrets.get("FEISHU_APP_ID") or "")
        app_secret = str(self.secrets.get("FEISHU_APP_SECRET") or "")
        app_token = str(self.settings.get("FEISHU_BITABLE_APP_TOKEN") or "")
        table_id = str(self.settings.get("FEISHU_BITABLE_TABLE_ID") or "")
        if not all((app_id, app_secret, app_token, table_id)):
            raise RuntimeError("???????????????????")
        page_size = max(1, min(int(self.settings.get("FEISHU_BITABLE_PAGE_SIZE") or 100), 500))
        max_records = max(1, min(int(self.settings.get("FEISHU_BITABLE_MAX_RECORDS") or 10000), 50000))
        async with httpx.AsyncClient(timeout=30.0) as client:
            token_response = await client.post(
                f"{self.base_url}/open-apis/auth/v3/tenant_access_token/internal",
                json={"app_id": app_id, "app_secret": app_secret},
            )
            token_response.raise_for_status()
            token_body = token_response.json()
            token = token_body.get("tenant_access_token")
            if token_body.get("code", 0) != 0 or not token:
                raise RuntimeError(f"????????: {token_body.get('msg') or token_body.get('code')}")
            rows: list[dict] = []
            page_token: str | None = None
            tokens = set()
            record_ids = set()
            expected = None
            complete = True
            while len(rows) < max_records:
                params: dict[str, object] = {"page_size": min(page_size, max_records - len(rows))}
                if page_token:
                    params["page_token"] = page_token
                view_id = str(self.settings.get("FEISHU_BITABLE_VIEW_ID") or "")
                if view_id:
                    params["view_id"] = view_id
                response = await client.get(
                    f"{self.base_url}/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records",
                    params=params, headers={"Authorization": f"Bearer {token}"},
                )
                response.raise_for_status()
                body = response.json()
                if body.get("code", 0) != 0:
                    raise RuntimeError(f"??????????: {body.get('msg') or body.get('code')}")
                data = _page_meta(body, body.get("data") or {})
                if not page_token:
                    expected = _page_total(data)
                    initial_scope = _page_scope(data)
                complete = complete and _page_scope(data) == initial_scope
                items = data.get("items") or []
                before = len(rows)
                for item in items:
                    if not isinstance(item, dict) or not isinstance(item.get("fields"), dict):
                        complete = False
                        continue
                    record_id = item.get("record_id")
                    if isinstance(record_id, str) and record_id:
                        record_ids.add(record_id)
                    rows.append(item["fields"])
                complete = (
                    complete and len(record_ids) == len(rows) and isinstance(items, list)
                    and _consistent_page(data, expected, len(rows), len(tokens) + 1, params["page_size"], len(items))
                )
                if data.get("has_more") is False and complete and len(rows) == expected:
                    self.snapshot_evidence = _snapshot(expected, len(rows), self.settings)
                    break
                page_token = data.get("page_token")
                if (not data.get("has_more") or not isinstance(page_token, str) or not page_token
                        or page_token in tokens or len(rows) == before):
                    break
                tokens.add(page_token)
        return rows[:max_records]


@dataclass
class _SheetSnapshot:
    revision: int | None = None

    def values(self, response, payload, spreadsheet_token, read_range):
        if not isinstance(payload, dict):
            raise RuntimeError("飞书表格快照响应无效")
        if str(payload.get("code")) == "90221":
            raise RuntimeError("飞书表格读取失败 (code=90221)")
        data = payload.get("data")
        if response.status_code != 200 or str(payload.get("code")) != "0" or not isinstance(data, dict):
            raise RuntimeError("飞书表格快照读取失败")
        section = data.get("valueRange")
        if (
            data.get("spreadsheetToken") != spreadsheet_token or not isinstance(section, dict)
            or section.get("range") != read_range or section.get("majorDimension", "ROWS") != "ROWS"
        ):
            raise RuntimeError("飞书表格快照来源或返回范围不一致")
        revision = data.get("revision", section.get("revision"))
        if type(revision) is not int or revision < 0 or self.revision not in (None, revision):
            raise RuntimeError("飞书表格快照修订号缺失或变化")
        for meta in (payload, data, section):
            if "revision" in meta and (type(meta["revision"]) is not int or meta["revision"] != revision):
                raise RuntimeError("飞书表格快照修订号不一致")
            if (
                any(meta.get(k, False) is not False for k in _TRUNCATION_KEYS + _MORE_KEYS)
                or any(meta.get(k) for k in ("nextPageToken", "next_page_token", "nextCursor", "next_cursor"))
                or meta.get("success", True) is not True
            ):
                raise RuntimeError("飞书表格快照分片未读完")
        self.revision = revision
        return section.get("values")


class FeishuSheetClient:
    """读取飞书在线表格并转换为 list[dict]。

    配置约定：
    - FEISHU_BASE_URL：默认 https://open.feishu.cn
    - FEISHU_SPREADSHEET_TOKEN：电子表格 token
    - FEISHU_WIKI_URL_OR_TOKEN：知识库 Wiki URL 或 node_token（可选；填写后自动解析 obj_token）
    - FEISHU_SHEET_ID：工作表 ID（可选；若不填则读取第一个工作表）
    - FEISHU_RANGE：单元格范围，如 A1:Z1000，默认 A1:ZZ10000
    - FEISHU_SHEET_RANGE：完整范围，如 6e5ed3!A1:Z1000；优先级高于 SHEET_ID + RANGE
    - FEISHU_HEADER_ROW：表头所在行（相对于读取范围的第几行，1-based），默认 1
    - FEISHU_ROW_CHUNK_SIZE：按行分片读取大小，默认 1000；遇到飞书 10MB 限制会自动缩小
    - FEISHU_SKIP_EMPTY_ROWS：是否跳过空行，默认 true
    """

    def __init__(self, settings: dict, secrets: dict):
        self.settings = dict(settings)
        self.base_url = self._str_setting(
            settings, "FEISHU_BASE_URL", "https://open.feishu.cn"
        ).rstrip("/")
        self.token_url = self._str_setting(
            settings,
            "FEISHU_TOKEN_URL",
            f"{self.base_url}/open-apis/auth/v3/tenant_access_token/internal",
        )
        self.spreadsheet_token = self._str_setting(settings, "FEISHU_SPREADSHEET_TOKEN")
        self.wiki_url_or_token = self._str_setting(settings, "FEISHU_WIKI_URL_OR_TOKEN")
        self.sheet_id = self._str_setting(settings, "FEISHU_SHEET_ID")
        self.cell_range = self._str_setting(settings, "FEISHU_RANGE", "A1:ZZ10000")
        self.full_range = self._str_setting(settings, "FEISHU_SHEET_RANGE")
        self.header_row = self._int_setting(settings.get("FEISHU_HEADER_ROW"), default=1)
        self.row_chunk_size = self._int_setting(settings.get("FEISHU_ROW_CHUNK_SIZE"), default=1000)
        self.skip_empty_rows = str(settings.get("FEISHU_SKIP_EMPTY_ROWS", "true")).lower() in (
            "true",
            "1",
            "yes",
            "y",
            "是",
        )
        self.app_id = self._str_setting(secrets, "FEISHU_APP_ID")
        self.app_secret = self._str_setting(secrets, "FEISHU_APP_SECRET")

    @staticmethod
    def _str_setting(source: dict, key: str, default: str = "") -> str:
        value = source.get(key)
        if value is None:
            return default
        value = str(value).strip()
        return value or default

    @staticmethod
    def _int_setting(value, default: int) -> int:
        try:
            parsed = int(value)
            return parsed if parsed > 0 else default
        except (TypeError, ValueError):
            return default

    def _validate(self) -> None:
        missing = [
            n for n, v in [
                ("FEISHU_APP_ID", self.app_id),
                ("FEISHU_APP_SECRET", self.app_secret),
            ] if not v
        ]
        if not self.spreadsheet_token and not self.wiki_url_or_token:
            missing.append("FEISHU_SPREADSHEET_TOKEN 或 FEISHU_WIKI_URL_OR_TOKEN")
        if missing:
            raise RuntimeError(f"飞书在线表格配置缺失: {', '.join(missing)}")

    def _extract_wiki_token_and_sheet_id(self) -> tuple[str, str]:
        raw = (self.wiki_url_or_token or "").strip()
        if not raw:
            return "", ""
        if raw.startswith("http://") or raw.startswith("https://"):
            parsed = urlparse(raw)
            parts = [p for p in parsed.path.split("/") if p]
            token = ""
            for i, p in enumerate(parts):
                if p == "wiki" and i + 1 < len(parts):
                    token = parts[i + 1]
                    break
            qs = parse_qs(parsed.query or "")
            sheet_from_query = (qs.get("sheet") or [""])[0]
            return token, sheet_from_query
        return raw, ""

    async def _resolve_spreadsheet_token(self, token: str, *, snapshot=False) -> str:
        """把 Wiki node token 解析为真实电子表格 obj_token。"""
        tenant_token = await self.get_token()
        url = f"{self.base_url}/open-apis/wiki/v2/spaces/get_node"
        async with httpx.AsyncClient(timeout=30.0) as client:
            http_logger = logging.getLogger('httpx')
            def hide_wiki_url(record):
                return '/wiki/v2/spaces/get_node' not in record.getMessage()
            http_logger.addFilter(hide_wiki_url)
            try:
                resp = await client.get(
                    url,
                    params={"token": token, "obj_type": "wiki"},
                    headers={"Authorization": f"Bearer {tenant_token}"},
                )
            finally:
                http_logger.removeFilter(hide_wiki_url)
            try:
                data = resp.json()
            except Exception:
                data = {}
            if resp.status_code >= 400 and not data:
                resp.raise_for_status()
        if str(data.get("code", "0")) != "0":
            raise RuntimeError(f"飞书 Wiki 节点解析失败 (code={data.get('code')}): {data.get('msg') or data}")
        node = (data.get("data") or {}).get("node") or {}
        if snapshot and (resp.status_code != 200 or str(data.get('code')) != '0'
                         or node.get('node_token') != token or not isinstance(node.get('obj_token'), str)):
            raise RuntimeError('飞书 Wiki 快照节点不一致')
        obj_type = str(node.get("obj_type") or "")
        obj_token = str(node.get("obj_token") or "")
        if obj_type not in ("sheet", "sheets", "spreadsheet"):
            raise RuntimeError(f"该 Wiki 节点不是电子表格，当前类型为: {obj_type or '未知'}")
        if not obj_token:
            raise RuntimeError(f"飞书 Wiki 节点未返回电子表格 token: {data}")
        return obj_token

    async def _ensure_spreadsheet_token(self) -> str:
        if self.spreadsheet_token:
            return self.spreadsheet_token
        wiki_token, sheet_from_query = self._extract_wiki_token_and_sheet_id()
        if sheet_from_query and not self.sheet_id:
            self.sheet_id = sheet_from_query
        if not wiki_token:
            raise RuntimeError("FEISHU_WIKI_URL_OR_TOKEN 未识别到 Wiki token")
        self.spreadsheet_token = await self._resolve_spreadsheet_token(wiki_token)
        return self.spreadsheet_token

    async def _ensure_sheet_id(self, spreadsheet_token: str) -> str:
        if self.sheet_id:
            return self.sheet_id
        token = await self.get_token()
        url = f"{self.base_url}/open-apis/sheets/v3/spreadsheets/{spreadsheet_token}/sheets/query"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url, headers={"Authorization": f"Bearer {token}"})
            try:
                data = resp.json()
            except Exception:
                data = {}
            if resp.status_code >= 400 and not data:
                resp.raise_for_status()
        if str(data.get("code", "0")) != "0":
            raise RuntimeError(f"飞书工作表列表读取失败 (code={data.get('code')}): {data.get('msg') or data}")
        sheets = ((data.get("data") or {}).get("sheets")) or []
        if not sheets:
            raise RuntimeError("飞书电子表格未返回任何工作表，请手动填写 Sheet ID")
        first = sheets[0] or {}
        sheet_id = first.get("sheet_id") or first.get("sheetId") or first.get("id")
        if not sheet_id:
            raise RuntimeError(f"无法从工作表列表中识别 Sheet ID: {first}")
        self.sheet_id = str(sheet_id)
        return self.sheet_id

    async def _range(self, spreadsheet_token: str) -> str:
        if self.full_range:
            return self.full_range
        sheet_id = await self._ensure_sheet_id(spreadsheet_token)
        return f"{sheet_id}!{self.cell_range or 'A1:ZZ10000'}"

    async def get_token(self, timeout: float = 15.0) -> str:
        """获取 tenant_access_token，带内存缓存。"""
        self._validate()
        cache_key = hashlib.sha256(json.dumps(['feishu', self.token_url, self.app_id, self.app_secret]).encode()).hexdigest()
        now = time.time()
        cached = _token_store.get(cache_key)
        if cached and cached.expires_at > now + 60:
            return cached.token

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                self.token_url,
                json={"app_id": self.app_id, "app_secret": self.app_secret},
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") not in (0, "0", None) and "tenant_access_token" not in data:
                raise RuntimeError(f"飞书 token 接口返回错误: {data.get('msg') or data}")
            token = data.get("tenant_access_token")
            if not token:
                raise RuntimeError(f"飞书 token 接口返回异常: {data}")
            ttl = int(data.get("expire", 7200))
            _token_store[cache_key] = _TokenCache(token=token, expires_at=now + ttl)
            return token

    @staticmethod
    def _parse_range_for_chunking(read_range: str) -> tuple[str, str, int, str, int] | None:
        """解析 SheetID!A1:ZZ10000，返回 (sheet_id, start_col, start_row, end_col, end_row)。"""
        m = re.fullmatch(
            r"([^!]+)!\$?([A-Za-z]+)\$?(\d+)\s*:\s*\$?([A-Za-z]+)\$?(\d+)",
            (read_range or "").strip(),
        )
        if not m:
            return None
        sheet_id, start_col, start_row, end_col, end_row = m.groups()
        start_row_i = int(start_row)
        end_row_i = int(end_row)
        if end_row_i < start_row_i:
            return None
        return sheet_id, start_col.upper(), start_row_i, end_col.upper(), end_row_i

    @staticmethod
    def _is_payload_too_large(data: dict) -> bool:
        return str((data or {}).get("code", "")) == "90221"

    async def _fetch_value_range(
        self,
        client: httpx.AsyncClient,
        spreadsheet_token: str,
        token: str,
        read_range: str,
        *, proof=None,
    ) -> list:
        url = (
            f"{self.base_url}/open-apis/sheets/v2/spreadsheets/"
            f"{spreadsheet_token}/values/{read_range}"
        )
        if proof is not None:
            try:
                resp = await client.get(url, headers={"Authorization": f"Bearer {token}"})
                data = resp.json()
            except (httpx.HTTPError, ValueError):
                raise RuntimeError("飞书表格快照请求或响应异常") from None
            return proof.values(resp, data, spreadsheet_token, read_range)
        started_at = time.monotonic()
        logger.info("[feishu_sheet] fetch start range=%s", read_range)
        try:
            resp = await client.get(url, headers={"Authorization": f"Bearer {token}"})
            try:
                data = resp.json()
            except Exception:
                data = None
            if not isinstance(data, dict):
                resp.raise_for_status()
                raise RuntimeError("飞书表格返回了非 JSON 响应")
            code = str(data.get("code", "0"))
            if resp.status_code >= 400 or code != "0":
                raise RuntimeError(
                    f"飞书表格读取失败 (http_status={resp.status_code}, code={code}): "
                    f"{data.get('msg') or '未知错误'}"
                )
            value_range = (data.get("data") or {}).get("valueRange")
            if value_range is None:
                raise RuntimeError("飞书表格响应缺少 data.valueRange")
            values = value_range.get("values") or []
            logger.info(
                "[feishu_sheet] fetch success range=%s rows=%d elapsed_ms=%d",
                read_range, len(values), (time.monotonic() - started_at) * 1000,
            )
            return values
        except Exception as exc:
            logger.warning(
                "[feishu_sheet] fetch failed range=%s elapsed_ms=%d error=%s",
                read_range, (time.monotonic() - started_at) * 1000, exc,
            )
            raise RuntimeError(f"飞书表格读取失败 (range={read_range}): {exc}") from exc

    async def _fetch_values_chunked(
        self,
        client: httpx.AsyncClient,
        spreadsheet_token: str,
        token: str,
        read_range: str,
        *, proof=None,
    ) -> list:
        parsed = self._parse_range_for_chunking(read_range)
        if not parsed:
            if proof is not None:
                raise RuntimeError("飞书表格快照范围无效")
            try:
                return await self._fetch_value_range(client, spreadsheet_token, token, read_range)
            except RuntimeError as exc:
                if "code=90221" in str(exc):
                    raise RuntimeError(
                        "飞书表格读取失败：单次读取数据超过 10MB。请把读取范围配置为类似 "
                        "SheetID!A1:ZZ10000 或 A1:ZZ10000，系统才能自动分片读取；"
                        "也可以缩小 FEISHU_RANGE。"
                    ) from exc
                raise

        sheet_id, start_col, start_row, end_col, end_row = parsed
        header_abs_row = start_row + self.header_row - 1
        if header_abs_row > end_row:
            raise RuntimeError(
                f"飞书表格表头行超出读取范围: header_row={self.header_row}, range={read_range}"
            )

        values: list = []
        pending_ranges = [
            (row, min(end_row, row + max(1, self.row_chunk_size or 1000) - 1))
            for row in range(start_row, end_row + 1, max(1, self.row_chunk_size or 1000))
        ]
        while pending_ranges:
            chunk_start, chunk_end = pending_ranges.pop(0)
            chunk_range = f"{sheet_id}!{start_col}{chunk_start}:{end_col}{chunk_end}"
            try:
                chunk = await self._fetch_value_range(
                    client, spreadsheet_token, token, chunk_range, **({"proof": proof} if proof else {})
                )
                if proof is not None and (
                    not isinstance(chunk, list) or len(chunk) != chunk_end - chunk_start + 1
                    or chunk_start != start_row + len(values) or not all(isinstance(row, list) for row in chunk)
                ):
                    raise RuntimeError("飞书表格快照分片行不完整或位置不连续")
                values.extend(chunk)
            except RuntimeError as exc:
                if "code=90221" not in str(exc):
                    raise
                if chunk_start == chunk_end:
                    raise RuntimeError(
                        f"飞书表格单行仍超过 10MB (range={chunk_range})，请缩小列范围或清理超大单元格"
                    ) from exc
                middle = (chunk_start + chunk_end) // 2
                logger.warning(
                    "[feishu_sheet] range too large, split range=%s into %s-%s and %s-%s",
                    chunk_range, chunk_start, middle, middle + 1, chunk_end,
                )
                pending_ranges[0:0] = [(chunk_start, middle), (middle + 1, chunk_end)]
        if proof is not None and len(values) != end_row - start_row + 1:
            raise RuntimeError("飞书表格快照未覆盖全部物理行")
        return values

    def _values_to_rows(self, values: list) -> list[dict]:
        if not values:
            return []
        if self.header_row > len(values):
            raise RuntimeError(
                f"飞书表格表头行超出读取范围: header_row={self.header_row}, rows={len(values)}"
            )

        header_idx = self.header_row - 1
        raw_headers = values[header_idx] or []
        headers: list[str] = []
        used: dict[str, int] = {}
        for i, h in enumerate(raw_headers):
            name = str(h or "").strip() or f"列{i + 1}"
            # 避免重复表头覆盖数据
            if name in used:
                used[name] += 1
                name = f"{name}_{used[name]}"
            else:
                used[name] = 1
            headers.append(name)

        rows: list[dict] = []
        for raw in values[header_idx + 1 :]:
            if not isinstance(raw, list):
                continue
            if self.skip_empty_rows and all(v in (None, "") for v in raw):
                continue
            row = dict(zip(headers, raw))
            rows.append(row)
        return rows

    async def discover_fields(self) -> list[dict]:
        """读取表头及少量样本行，用于同步前确认字段，不执行正式全量读取。"""
        self._validate()
        token = await self.get_token()
        spreadsheet_token = await self._ensure_spreadsheet_token()
        read_range = await self._range(spreadsheet_token)
        parsed = self._parse_range_for_chunking(read_range)
        if not parsed:
            raise RuntimeError("飞书表格读取范围无法解析，无法发现字段")
        sheet_id, start_col, start_row, end_col, _end_row = parsed
        sample_end = start_row + max(self.header_row, 1) + 9
        sample_range = f"{sheet_id}!{start_col}{start_row}:{end_col}{sample_end}"
        async with httpx.AsyncClient(timeout=30.0) as client:
            values = await self._fetch_value_range(client, spreadsheet_token, token, sample_range)
        if len(values) < self.header_row:
            return []
        headers = values[self.header_row - 1] or []
        fields = []
        for index, header in enumerate(headers):
            label = str(header or "").strip() or f"列{index + 1}"
            samples = [
                row[index] for row in values[self.header_row:]
                if isinstance(row, list) and index < len(row) and row[index] not in (None, "")
            ]
            fields.append({"source_key": label, "label": label, "sample_values": samples[:3]})
        return fields

    async def snapshot_wiki_scope(self):
        from app.datasources.policy import snapshot_scope

        wiki, query_id = self._extract_wiki_token_and_sheet_id()
        sheet_id = self._str_setting(self.settings, 'FEISHU_SHEET_ID')
        params = parse_qs(urlparse(self.wiki_url_or_token).query, keep_blank_values=True)
        if (self.base_url != 'https://open.feishu.cn'
                or self.token_url != f'{self.base_url}/open-apis/auth/v3/tenant_access_token/internal'
                or not re.fullmatch(r'[A-Za-z0-9_-]+', wiki)
                or ('sheet' in params and (not query_id or params['sheet'] != [query_id]))
                or (query_id and sheet_id and query_id != sheet_id)):
            raise RuntimeError('飞书 Wiki 快照节点、工作表或服务地址不符合绑定要求')
        scope = self._snapshot_range(sheet_id or query_id)
        try:
            token = await self._resolve_spreadsheet_token(wiki, snapshot=True)
        except Exception:
            raise RuntimeError('飞书 Wiki 快照节点核验失败') from None
        if not re.fullmatch(r'[A-Za-z0-9_-]+', token):
            raise RuntimeError('飞书 Wiki 快照目标无效')
        self.spreadsheet_token = token
        self.sheet_id = scope[1][0]
        return snapshot_scope([wiki, token, scope[0]])

    def _snapshot_range(self, sheet_id):
        from openpyxl.utils import column_index_from_string

        read_range = self.full_range or f"{sheet_id}!{self._str_setting(self.settings, 'FEISHU_RANGE')}"
        parsed = self._parse_range_for_chunking(read_range)
        whole = re.fullmatch(r'([A-Za-z0-9_-]+)!\$?([A-Za-z]{1,3})\s*:\s*\$?([A-Za-z]{1,3})', read_range)
        if whole:
            parsed = (whole[1], whole[2].upper(), 1, whole[3].upper(), None)
        if (
            not parsed or not re.fullmatch(r"[A-Za-z0-9_-]+", parsed[0])
            or (sheet_id and parsed[0] != sheet_id)
            or str(self.settings.get("FEISHU_HEADER_ROW", 1)).strip() != str(self.header_row)
        ):
            raise RuntimeError('飞书表格快照需要明确工作表、固定矩形或整列范围和有效表头行')
        _, left, start, right, end = parsed
        if (len(left) > 3 or len(right) > 3 or (end is not None and not 1 <= start < start + self.header_row <= end <= 1000000)):
            raise RuntimeError("飞书表格快照范围不支持或缺少业务行")
        first = column_index_from_string(left)
        width = column_index_from_string(right) - first + 1
        if width <= 0:
            raise RuntimeError("飞书表格快照列范围无效")
        return read_range, parsed, first, width

    async def _snapshot_grid(self, client, token, sheet):
        url = f'{self.base_url}/open-apis/sheets/v3/spreadsheets/{self.spreadsheet_token}/sheets/query'
        try:
            resp = await client.get(url, headers={'Authorization': f'Bearer {token}'})
            payload = resp.json()
        except (httpx.HTTPError, ValueError):
            raise RuntimeError('飞书表格快照工作表边界读取失败') from None
        data = payload.get('data') if isinstance(payload, dict) else None
        if (resp.status_code != 200 or not isinstance(data, dict) or str(payload.get('code')) != '0'
                or not isinstance(data.get('sheets'), list) or data.get('has_more') or data.get('page_token')):
            raise RuntimeError('飞书表格快照工作表列表不完整')
        matches = [s for s in data['sheets'] if isinstance(s, dict) and s.get('sheet_id') == sheet]
        grid = matches[0].get('grid_properties') if len(matches) == 1 else None
        if not isinstance(grid, dict):
            raise RuntimeError('飞书表格快照无法确认指定工作表边界')
        rows, cols = grid.get('row_count'), grid.get('column_count')
        if type(rows) is not int or not self.header_row < rows <= 1000000 or type(cols) is not int or cols < 1:
            raise RuntimeError('飞书表格快照工作表行列数无效')
        return rows, cols

    async def _snapshot_rows(self, client, token, scope, key_fields):
        from openpyxl.utils import get_column_letter

        read_range, (sheet, left, start, right, end), first, width = scope
        proof = _SheetSnapshot()
        grid = None
        if end is None:
            grid = await self._snapshot_grid(client, token, sheet)
            end, cols = grid
            if first + width - 1 > cols:
                raise RuntimeError('飞书表格快照整列范围超过工作表边界')
            read_range = f'{sheet}!{left}{start}:{right}{end}'
        values = await self._fetch_values_chunked(client, self.spreadsheet_token, token, read_range, proof=proof)
        if grid is not None and await self._snapshot_grid(client, token, sheet) != grid:
            raise RuntimeError('飞书表格快照读取期间工作表边界变化')
        header = values[self.header_row - 1]
        if len(header) != width or not all(isinstance(h, str) and h.strip() for h in header):
            raise RuntimeError("飞书表格快照表头不完整")
        names = [h.strip() for h in header]
        if len(set(names)) != width or any(len(row) > width for row in values):
            raise RuntimeError("飞书表格快照表头重复或列越界")

        columns = {}
        for code, label in key_fields.items():
            matches = [i for i, name in enumerate(names) if name in (code, (label or "").strip())]
            if len(matches) != 1 or matches[0] in columns:
                raise RuntimeError("飞书表格快照主键列缺失或有歧义")
            index = matches[0]
            col = get_column_letter(first + index)
            column = await self._fetch_values_chunked(
                client, self.spreadsheet_token, token, f"{sheet}!{col}{start}:{col}{end}", proof=proof
            )
            if column[self.header_row - 1] != [header[index]] or any(len(row) > 1 for row in column):
                raise RuntimeError("飞书表格快照主键列表头或宽度不一致")
            columns[index] = column

        keys = set()
        for pos, cells in enumerate(zip(*columns.values(), strict=True)):
            if pos < self.header_row:
                continue
            raw = values[pos]
            key = tuple(cell[0] if cell else None for cell in cells)
            if all(v in (None, "") for v in key):
                if not all(v in (None, "") for v in raw):
                    raise RuntimeError("飞书表格快照业务行缺少主键")
                if not self.skip_empty_rows:
                    raise RuntimeError("飞书表格快照不允许将空行作为业务记录")
                continue
            if any(
                type(v) not in (str, int, float) or not str(v).strip() or index >= len(raw)
                or type(raw[index]) is not type(v) or raw[index] != v
                for index, v in zip(columns, key)
            ):
                raise RuntimeError("飞书表格快照主键为空或与独立键列位置不一致")
            identity = tuple(str(v).strip() for v in key)
            if identity in keys:
                raise RuntimeError("飞书表格快照业务主键重复")
            keys.add(identity)
        rows = self._values_to_rows(values)
        if not keys or len(keys) != len(rows):
            raise RuntimeError("飞书表格快照为空或有效业务行数不一致")
        self.snapshot_evidence = _snapshot(len(keys), len(rows), self.settings)
        return rows

    async def fetch(self, timeout: float = 60.0, *, snapshot=False, key_fields=None, wiki_scope=None) -> list[dict]:
        self.snapshot_evidence = None
        self._validate()
        if snapshot:
            if not isinstance(key_fields, dict) or not key_fields or any(
                not isinstance(code, str) or not code.strip() or (label is not None and not isinstance(label, str))
                for code, label in key_fields.items()
            ):
                raise RuntimeError('飞书表格快照需要登记业务主键')
            fixed = self._str_setting(self.settings, 'FEISHU_SPREADSHEET_TOKEN')
            if not fixed:
                if not wiki_scope or await self.snapshot_wiki_scope() != wiki_scope:
                    raise RuntimeError('飞书 Wiki 快照目标未绑定或已变化')
            elif wiki_scope or fixed != self.spreadsheet_token or not re.fullmatch(r'[A-Za-z0-9_-]+', fixed):
                raise RuntimeError('飞书表格快照目标不一致')
            scope = self._snapshot_range(self.sheet_id)
        try:
            token = await self.get_token()
        except Exception:
            if snapshot:
                raise RuntimeError("飞书表格快照认证失败") from None
            raise
        spreadsheet_token = await self._ensure_spreadsheet_token()
        read_range = await self._range(spreadsheet_token)

        request_timeout = httpx.Timeout(
            timeout=timeout,
            connect=min(15.0, timeout),
            read=timeout,
            write=min(15.0, timeout),
            pool=min(15.0, timeout),
        )
        async with httpx.AsyncClient(timeout=request_timeout) as client:
            if snapshot:
                def hide_sheet_url(record):
                    return f"/spreadsheets/{spreadsheet_token}/" not in record.getMessage()

                http_logger = logging.getLogger("httpx")
                http_logger.addFilter(hide_sheet_url)
                try:
                    return await self._snapshot_rows(client, token, scope, key_fields)
                finally:
                    http_logger.removeFilter(hide_sheet_url)
            values = await self._fetch_values_chunked(client, spreadsheet_token, token, read_range)
        return self._values_to_rows(values)


# ===== 调度器：根据 source_type 选择客户端 =====


def make_client(source_type: str, settings: dict, secrets: dict):
    if source_type == "beisen_report":
        return BeisenReportClient(settings, secrets)
    if source_type == "beisen_api":
        return BeisenApiClient(settings, secrets)
    if source_type == "http_generic":
        return HttpGenericClient(settings, secrets)
    if source_type == "feishu_sheet":
        return FeishuSheetClient(settings, secrets)
    if source_type == "feishu_bitable":
        return FeishuBitableClient(settings, secrets)
    raise RuntimeError(f"暂不支持的接入类型: {source_type}")
