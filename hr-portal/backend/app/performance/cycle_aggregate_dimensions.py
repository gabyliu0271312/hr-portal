from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.data.employee_roster_contract import ORGANIZATION_FIELDS
from app.performance.auth_context import PerformanceAccessContext, require_performance_permission
from app.performance.authorization_service import AuditEventInput, PerformanceAuditService
from app.performance.models import PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson, PerformanceCycle
from app.performance.scope_options import build_organization_tree

router = APIRouter()
manage_cycles = require_performance_permission("performance.cycles.manage")
DimensionKind = Literal["job_family", "department", "hire_date", "position_level"]
DIMENSION_KINDS = ("job_family", "department", "hire_date", "position_level")
Language = Literal["zh-CN", "en-US"]
Label = Annotated[str, Field(max_length=128)]
OptionKey = Annotated[str, Field(min_length=1, max_length=2048)]


class AggregateModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Duration(AggregateModel):
    amount: int = Field(ge=0, le=1200, strict=True)
    unit: Literal["month", "year"]

    @property
    def months(self) -> int:
        return self.amount * (12 if self.unit == "year" else 1)


class ValueMapping(AggregateModel):
    names: dict[Language, Label]
    values: list[OptionKey] = Field(min_length=1, max_length=1000)


class TenureMapping(AggregateModel):
    names: dict[Language, Label]
    lower: Duration
    upper: Duration | None


class DimensionCard(AggregateModel):
    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    names: dict[Language, Label]
    rows: list[ValueMapping | TenureMapping] = Field(min_length=1, max_length=100)


class DimensionUpdate(AggregateModel):
    revision: int = Field(ge=0, strict=True)
    enabled: StrictBool
    languages: list[Language] = Field(min_length=1, max_length=2)
    cards: list[DimensionCard] = Field(max_length=30)


class DimensionSettings(DimensionUpdate):
    kind: DimensionKind


class Option(AggregateModel):
    value: str
    label: str


class DepartmentOption(Option):
    level: int
    children: list["DepartmentOption"]


class DimensionOptions(AggregateModel):
    job_family: list[Option]
    department: list[DepartmentOption]
    position_level: list[Option]


class DimensionCollection(AggregateModel):
    settings: list[DimensionSettings]
    options: DimensionOptions


DEFAULT_TENURE_ID = "tenure-default"
DEFAULT_TENURE_RANGES = ((0, 1), (1, 3), (3, 6), (6, 12), (12, 36), (36, None))


def _setting(cycle: PerformanceCycle, kind: DimensionKind) -> DimensionSettings:
    return DimensionSettings(kind=kind, **cycle.aggregate_dimension_settings.get(kind, {
        "revision": 0, "enabled": False, "languages": ["zh-CN"], "cards": [],
    }))


async def _cycle(db: AsyncSession, cycle_id: int, *, lock: bool = False) -> PerformanceCycle:
    statement = select(PerformanceCycle).where(PerformanceCycle.id == cycle_id)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    cycle = await db.scalar(statement)
    if cycle is None:
        raise HTTPException(404, detail={"code": "CYCLE_NOT_FOUND", "message": "绩效周期不存在"})
    return cycle


async def _options(db: AsyncSession, cycle: PerformanceCycle) -> DimensionOptions:
    person = PerformanceAuthorizationSnapshotPerson
    fields = (*ORGANIZATION_FIELDS, "job_family", "position_level")
    statement = (select(*(getattr(person, field) for field in fields))
                 .join(PerformanceAuthorizationSnapshot, person.snapshot_id == PerformanceAuthorizationSnapshot.id)
                 .where(PerformanceAuthorizationSnapshot.cycle_ref == cycle.cycle_ref).distinct())
    rows = (await db.execute(statement)).mappings().all()
    values = {key: sorted({str(row[key]).strip() for row in rows if row[key] and str(row[key]).strip()})
              for key in ("job_family", "position_level")}
    return DimensionOptions(job_family=[Option(value=value, label=value) for value in values["job_family"]],
                            department=build_organization_tree(rows),
                            position_level=[Option(value=value, label=value) for value in values["position_level"]])


def _keys(options: list[Option]) -> set[str]:
    result = set()
    for option in options:
        result.add(option.value)
        if isinstance(option, DepartmentOption):
            result.update(_keys(option.children))
    return result


def _invalid(message: str):
    raise HTTPException(422, detail={"code": "AGGREGATE_DIMENSION_INVALID", "message": message})


def _validate(kind: DimensionKind, payload: DimensionUpdate, previous: DimensionSettings, allowed: set[str]):
    if payload.languages[0] != "zh-CN" or len(set(payload.languages)) != len(payload.languages):
        _invalid("语言必须包含中文且不能重复")
    if not payload.cards:
        _invalid("启用后至少需要一个聚合维度")
    if len({card.id for card in payload.cards}) != len(payload.cards):
        _invalid("聚合维度标识不能重复")
    if (any(card.id == DEFAULT_TENURE_ID for card in previous.cards)
            and not any(card.id == DEFAULT_TENURE_ID for card in payload.cards)):
        _invalid("不能删除默认司龄维度")
    previous_cards = {card.id: card for card in previous.cards}
    for card in payload.cards:
        ranges = []
        seen = set()
        previous_card = previous_cards.get(card.id)
        existing_keys = {value for row in previous_card.rows if isinstance(row, ValueMapping) for value in row.values} if previous_card else set()
        for names in [card.names, *(row.names for row in card.rows)]:
            if not names.get("zh-CN", "").strip():
                _invalid("请填写中文名称与聚合维度值名称")
            if not set(names).issubset(payload.languages):
                _invalid("名称语言未启用")
            names.update({language: name.strip() for language, name in names.items()})
        for row in card.rows:
            if kind == "hire_date" and isinstance(row, TenureMapping):
                lower, upper = row.lower.months, row.upper.months if row.upper is not None else None
                if upper is not None and lower >= upper:
                    _invalid("入职时间区间的上限必须大于下限")
                ranges.append((lower, upper))
            elif kind != "hire_date" and isinstance(row, ValueMapping):
                values = set(row.values)
                if not values.issubset(allowed | existing_keys):
                    _invalid("映射包含不属于该周期快照的选项")
                if seen & values or len(values) != len(row.values):
                    _invalid("同一聚合维度内的映射选项不能重复")
                seen.update(values)
            else:
                _invalid("映射类型与维度不匹配")
        if card.id == DEFAULT_TENURE_ID and (kind != "hire_date" or tuple(ranges) != DEFAULT_TENURE_RANGES):
            _invalid("默认司龄区间不能修改")
        ordered = sorted(ranges, key=lambda limits: limits[0])
        for (_, upper), (next_lower, _) in zip(ordered, ordered[1:]):
            if upper is None or upper > next_lower:
                _invalid("入职时间区间不能重叠")


@router.get("/{cycle_id}/aggregate-dimensions", response_model=DimensionCollection)
async def get_aggregate_dimensions(
    cycle_id: int, _: PerformanceAccessContext = Depends(manage_cycles), db: AsyncSession = Depends(get_session),
):
    cycle = await _cycle(db, cycle_id)
    return DimensionCollection(settings=[_setting(cycle, kind) for kind in DIMENSION_KINDS], options=await _options(db, cycle))


@router.put("/{cycle_id}/aggregate-dimensions/{kind}", response_model=DimensionSettings)
async def put_aggregate_dimension(
    cycle_id: int, kind: DimensionKind, payload: DimensionUpdate,
    context: PerformanceAccessContext = Depends(manage_cycles), db: AsyncSession = Depends(get_session),
):
    cycle = await _cycle(db, cycle_id, lock=True)
    previous = _setting(cycle, kind)
    if payload.revision != previous.revision:
        raise HTTPException(409, detail={"code": "AGGREGATE_DIMENSION_VERSION_CONFLICT", "message": "配置已被修改，请关闭编辑后重新打开"})
    if payload.enabled:
        allowed = _keys(getattr(await _options(db, cycle), kind)) if kind != "hire_date" else set()
        _validate(kind, payload, previous, allowed)
        updated = DimensionSettings(kind=kind, **payload.model_dump())
    else:
        updated = previous.model_copy(update={"enabled": False})
    if updated == previous:
        return previous
    updated.revision += 1
    cycle.aggregate_dimension_settings = {**cycle.aggregate_dimension_settings, kind: updated.model_dump(exclude={"kind"})}
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type="cycle.aggregate_dimension.updated", cycle_ref=cycle.cycle_ref,
        actor_type=context.subject_type, actor_ref=str(context.subject_id),
        subject_type="PERFORMANCE_CYCLE", subject_ref=cycle.cycle_ref,
        before_state=previous.model_dump(), after_state=updated.model_dump(),
    ))
    await db.commit()
    return updated
