"""Performance cycle configuration API."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from app.performance.history_archive import require_writable_cycle
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.data.employee_roster_contract import EmployeeRosterContractError, ORGANIZATION_FIELDS, employee_roster_table, require_employee_roster_columns
from app.performance.auth_context import PerformanceAccessContext, get_performance_access_context, project_settings_context, require_performance_permission, require_settings_identity
from app.performance.authorization_service import AuditEventInput, PerformanceAuditService
from app.performance.cycle_service import (
    CycleValidationError,
    PerformanceCycleService,
    normalize_cycle_datetime,
)
from app.performance.reviewer_360_policy_service import Anonymous360Config, InvitationOutOfRangeTipsConfig, validate_cycle_360_configs
from app.performance.member_identity_service import PersonAvatarFields, hydrate_avatar_bindings, hydrate_avatar_rows
from app.performance.scope_options import build_organization_tree
from app.performance.self_exclusion import excluded_employee_nos, visible_project_settings
from app.performance.comparison_schema import ComparisonCandidatesPayload, ComparisonRule
from app.performance.comparison_config_service import PerformanceComparisonConfigService
from app.performance.cycle_aggregate_dimensions import router as aggregate_dimension_router
from app.performance.review_relations_router import router as review_relations_router
from app.performance.cycle_stage_service import CycleStage, CycleStageOptions, CycleStageOptionsPayload
from app.performance.models import (
    CYCLE_LEAVER_MODE_CREATE_TASK,
    CYCLE_LEAVER_MODE_REPORT_ONLY,
    CYCLE_LOCK_RULE_IMMEDIATE,
    CYCLE_LOCK_RULE_SCHEDULED,
    CYCLE_PRE_LOCK_SYNC_AUTO_DAILY,
    CYCLE_PRE_LOCK_SYNC_MANUAL,
    PerformanceAuthorizationSnapshot,
    PerformanceAuthorizationSnapshotPerson,
    PerformanceCycle,
    PerformanceHrbpPermission,
    PerformanceProject,
    PerformanceProjectMember,
    PerformanceProjectMemberSnapshot,
    PROJECT_STATUS_DRAFT,
    PROJECT_STATUS_STARTING,
)
from app.performance.project_service import PerformanceProjectService

router = APIRouter(prefix="/performance/cycles", tags=["performance-cycles"])
router.include_router(aggregate_dimension_router)
router.include_router(review_relations_router)


CyclePeriodType = Literal["YEAR", "HALF_YEAR", "QUARTER", "BIMONTH", "MONTH", "CUSTOM", "ANNUAL"]


class CyclePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1, max_length=128)
    language: Literal["zh-CN"] = "zh-CN"
    period_year: int = Field(..., ge=1900, le=2200)
    period_type: CyclePeriodType = Field(...)
    period_subtype: str | None = Field(default=None, max_length=16)
    template_id: int | None = Field(default=None, ge=1)
    template_ids: list[Annotated[int, Field(ge=1)]] | None = None
    semester_diff_rules: list[ComparisonRule] = Field(default_factory=list)
    comparison_rules_revision: int = Field(default=0, ge=0)
    semester_stages: list[CycleStage] = Field(default_factory=list)
    semester_stages_revision: int = Field(default=0, ge=0, strict=True)

    @model_validator(mode="before")
    @classmethod
    def normalize_period_type(cls, values):
        if isinstance(values, dict) and values.get("period_type") == "ANNUAL":
            values = dict(values)
            values["period_type"] = "YEAR"
        return values
    start_at: datetime
    end_at: datetime
    lock_rule: Literal["IMMEDIATE", "SCHEDULED"]
    lock_at: datetime | None = None
    pre_lock_sync_mode: Literal["MANUAL", "AUTO_DAILY"] = "MANUAL"
    pre_lock_adjust_until: datetime | None = None
    leaver_enabled: bool = False
    leaver_start_date: date | None = None
    leaver_end_date: date | None = None
    leaver_participation_mode: Literal["CREATE_TASK", "REPORT_ONLY"] = "CREATE_TASK"
    allow_delete_360: bool = False
    anonymous_360_config: Anonymous360Config = Field(default_factory=Anonymous360Config)
    invitation_out_of_range_tips_config: InvitationOutOfRangeTipsConfig = Field(default_factory=InvitationOutOfRangeTipsConfig)
    overdue_submission_enabled: bool = True
    overdue_submission_scope: Literal["EVALUATION", "ALL"] = "EVALUATION"

    @model_validator(mode="after")
    def validate_dates(self):
        validate_cycle_360_configs(self.model_dump(), self.language)
        start_at = normalize_cycle_datetime(self.start_at)
        end_at = normalize_cycle_datetime(self.end_at)
        if end_at <= start_at:
            raise ValueError("\u622a\u6b62\u65f6\u95f4\u5fc5\u987b\u665a\u4e8e\u5f00\u59cb\u65f6\u95f4")
        if self.lock_rule == CYCLE_LOCK_RULE_SCHEDULED and self.lock_at is None:
            raise ValueError("\u5b9a\u65f6\u9501\u5b9a\u5fc5\u987b\u8bbe\u7f6e\u9501\u5b9a\u65f6\u95f4")
        automatic = self.lock_rule == CYCLE_LOCK_RULE_SCHEDULED and self.pre_lock_sync_mode == CYCLE_PRE_LOCK_SYNC_AUTO_DAILY
        if automatic and (self.pre_lock_adjust_until is None or not datetime.now(timezone.utc) < normalize_cycle_datetime(self.pre_lock_adjust_until) <= normalize_cycle_datetime(self.lock_at)):
            raise ValueError("\u81ea\u52a8\u8c03\u6574\u622a\u6b62\u65f6\u95f4\u5fc5\u987b\u665a\u4e8e\u5f53\u524d\u65f6\u95f4\u4e14\u4e0d\u665a\u4e8e\u9501\u5b9a\u65f6\u95f4")
        if not automatic and self.pre_lock_adjust_until is not None:
            raise ValueError("\u624b\u52a8\u8c03\u6574\u6216\u7acb\u5373\u9501\u5b9a\u65f6\u81ea\u52a8\u8c03\u6574\u622a\u6b62\u65f6\u95f4\u5fc5\u987b\u4e3a\u7a7a")
        if self.leaver_enabled and (self.leaver_start_date is None or self.leaver_end_date is None):
            raise ValueError("\u5f00\u542f\u79bb\u804c\u4eba\u5458\u53c2\u8bc4\u540e\u5fc5\u987b\u8bbe\u7f6e\u65e5\u671f\u8303\u56f4")
        if self.leaver_start_date and self.leaver_end_date and self.leaver_end_date < self.leaver_start_date:
            raise ValueError("\u79bb\u804c\u4eba\u5458\u53c2\u8bc4\u65e5\u671f\u8303\u56f4\u4e0d\u5408\u6cd5")
        return self


class CyclePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=128)
    language: Literal["zh-CN"] | None = None
    period_year: int | None = Field(default=None, ge=1900, le=2200)
    period_type: CyclePeriodType | None = None
    period_subtype: str | None = Field(default=None, max_length=16)
    template_id: int | None = Field(default=None, ge=1)
    template_ids: list[Annotated[int, Field(ge=1)]] | None = None
    semester_diff_rules: list[ComparisonRule] = Field(default_factory=list)
    comparison_rules_revision: int | None = Field(default=None, ge=0)
    semester_stages: list[CycleStage] = Field(default_factory=list)
    semester_stages_revision: int = Field(default=0, ge=0, strict=True)
    start_at: datetime | None = None
    end_at: datetime | None = None
    leaver_enabled: bool | None = None
    leaver_start_date: date | None = None
    leaver_end_date: date | None = None
    leaver_participation_mode: Literal["CREATE_TASK", "REPORT_ONLY"] | None = None
    allow_delete_360: bool | None = None
    anonymous_360_config: Anonymous360Config = Field(default_factory=Anonymous360Config)
    invitation_out_of_range_tips_config: InvitationOutOfRangeTipsConfig = Field(default_factory=InvitationOutOfRangeTipsConfig)
    overdue_submission_enabled: bool | None = None
    overdue_submission_scope: Literal["EVALUATION", "ALL"] | None = None

    @model_validator(mode="after")
    def validate_360_configs(self):
        validate_cycle_360_configs(self.model_dump(exclude_unset=True), self.language or "zh-CN")
        return self


class CyclePerson(PersonAvatarFields):
    employee_no: str
    display_name: str
    company_org: str | None
    department: str | None
    department_2: str | None
    department_3: str | None
    department_4: str | None
    department_5: str | None
    organization_ref: str | None
    direct_supervisor_employee_no: str | None
    project_manager_employee_no: str | None = None
    hrbp_employee_no: str | None
    employee_type: str | None
    employment_status: str | None
    job_family: str | None
    job_category: str | None
    standard_position: str | None
    position_level: str | None
    hire_date: date | None
    departure_date: date | None
    is_manually_maintained: bool
    direct_supervisor_name: str | None = None
    hrbp_name: str | None = None
    has_change: bool = False


class CyclePersonPage(BaseModel):
    items: list[CyclePerson]
    total: int
    offset: int
    limit: int


class CyclePersonChangeItem(BaseModel):
    employee_no: str | None = None
    field: str
    label: str
    before: str | None = None
    after: str | None = None


class CyclePersonChangeRecord(BaseModel):
    event_id: int
    event_at: str
    event_type: str
    actor_type: str
    actor_ref: str
    changes: list[CyclePersonChangeItem]


class PersonInfoUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    update_fields: list[Literal["job_family", "position_level", "direct_supervisor", "department"]] = Field(min_length=1)


class CyclePersonInfoUpdateResult(BaseModel):
    changed: list[CyclePersonChangeItem]
    person: CyclePerson


class CycleDepartmentItem(BaseModel):
    department_name: str
    parent_department: str | None = None
    people_count: int


class CycleDepartmentPage(BaseModel):
    items: list[CycleDepartmentItem]
    total: int
    offset: int
    limit: int


class HrbpPersonOption(BaseModel):
    value: str
    label: str
    department: str | None = None


class HrbpOrganizationNode(BaseModel):
    value: str
    label: str
    level: int
    children: list["HrbpOrganizationNode"] = Field(default_factory=list)


class HrbpOptionsResponse(BaseModel):
    people: list[HrbpPersonOption]
    organization_tree: list[HrbpOrganizationNode]
    invisible_people: list[HrbpPersonOption] = Field(default_factory=list)
    snapshot_lock_at: datetime | None = None


class HrbpPermissionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hrbp: str = Field(..., min_length=1, max_length=64)
    scope: list[str] = Field(default_factory=list, max_length=100)
    invisible_people: list[str] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def normalize(self):
        self.hrbp = self.hrbp.strip()
        if not self.hrbp:
            raise ValueError("HRBP 不能为空")
        self.scope = list(dict.fromkeys(value.strip() for value in self.scope if value.strip()))
        self.invisible_people = list(dict.fromkeys(value.strip() for value in self.invisible_people if value.strip()))
        return self


class HrbpPermissionPerson(BaseModel):
    employee_no: str
    display_name: str


class HrbpPermissionResponse(BaseModel):
    id: int
    hrbp: HrbpPermissionPerson
    scope: list[str]
    invisible_people: list[HrbpPermissionPerson]


_HRBP_ORGANIZATION_FIELDS = ORGANIZATION_FIELDS


def _build_hrbp_organization_tree(rows: list[dict[str, Any]]) -> list[HrbpOrganizationNode]:
    return [HrbpOrganizationNode.model_validate(node) for node in build_organization_tree(rows)]


async def _load_hrbp_options(db: AsyncSession, cycle: PerformanceCycle | None = None) -> HrbpOptionsResponse:
    snapshot_people: list[PerformanceAuthorizationSnapshotPerson] = []
    snapshot = None
    if cycle is not None:
        snapshot = await db.scalar(
            select(PerformanceAuthorizationSnapshot).where(
                PerformanceAuthorizationSnapshot.cycle_ref == cycle.cycle_ref
            )
        )
        if snapshot is not None:
            snapshot_result = await db.execute(
                select(PerformanceAuthorizationSnapshotPerson).where(
                    PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.id
                ).order_by(PerformanceAuthorizationSnapshotPerson.display_name, PerformanceAuthorizationSnapshotPerson.employee_no)
            )
            scalars = getattr(snapshot_result, "scalars", None)
            snapshot_people = list(scalars().all()) if scalars is not None else list(getattr(snapshot_result, "all", lambda: [])())
        rows = [
            {
                "employee_no": person.employee_no,
                "full_name": person.display_name,
                "employment_status": person.employment_status,
                **{field: getattr(person, field) for field in ORGANIZATION_FIELDS},
            }
            for person in snapshot_people
            if person.employment_status == "在职"
        ]
    else:
        try:
            table = employee_roster_table()
            roster_columns = require_employee_roster_columns(table, ("employee_no", "display_name", "employment_status", *ORGANIZATION_FIELDS))
        except EmployeeRosterContractError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
        rows = (await db.execute(
            select(
                roster_columns["employee_no"].label("employee_no"),
                roster_columns["display_name"].label("full_name"),
                roster_columns["employment_status"].label("employment_status"),
                *[roster_columns[field].label(field) for field in ORGANIZATION_FIELDS],
            ).where(cast(roster_columns["employment_status"], String) == "在职")
            .order_by(cast(roster_columns["display_name"], String), cast(roster_columns["employee_no"], String))
        )).mappings().all()
    people_by_no: dict[str, HrbpPersonOption] = {}
    organization_rows: list[dict[str, Any]] = []
    for row in rows:
        employee_no = str(row.get("employee_no") or "").strip()
        full_name = str(row.get("full_name") or "").strip()
        if employee_no and full_name:
            people_by_no.setdefault(
                employee_no,
                HrbpPersonOption(
                    value=employee_no,
                    label=full_name,
                    department=_first_department(row),
                ),
            )
        organization_rows.append(dict(row))
    invisible_people = [
        HrbpPersonOption(value=person.employee_no, label=f"{person.display_name}（{person.employee_no}）")
        for person in snapshot_people if person.employee_no and person.display_name
    ]
    return HrbpOptionsResponse(
        people=list(people_by_no.values()),
        organization_tree=_build_hrbp_organization_tree(organization_rows),
        invisible_people=invisible_people,
        snapshot_lock_at=(cycle.lock_at or (snapshot.locked_at if snapshot is not None else None)) if cycle is not None else None,
    )


def _first_department(row: dict[str, Any]) -> str | None:
    """从组织字段中取第一个非空部门（一级部门优先）。"""
    for field in ("department", "company_org", "department_2", "department_3", "department_4", "department_5"):
        value = str(row.get(field) or "").strip()
        if value:
            return value
    return None


def _snapshot_people_by_employee(people: list[PerformanceAuthorizationSnapshotPerson]) -> dict[str, HrbpPermissionPerson]:    return {
        person.employee_no: HrbpPermissionPerson(employee_no=person.employee_no, display_name=person.display_name)
        for person in people
        if person.employee_no and person.display_name
    }


def _serialize_hrbp_permission(
    permission: PerformanceHrbpPermission,
    people_by_employee: dict[str, HrbpPermissionPerson],
) -> HrbpPermissionResponse:
    hrbp = people_by_employee.get(
        permission.hrbp_employee_no,
        HrbpPermissionPerson(employee_no=permission.hrbp_employee_no, display_name=permission.hrbp_employee_no),
    )
    invisible_people = [
        people_by_employee.get(employee_no, HrbpPermissionPerson(employee_no=employee_no, display_name=employee_no))
        for employee_no in (permission.invisible_people or [])
    ]
    return HrbpPermissionResponse(
        id=permission.id,
        hrbp=hrbp,
        scope=list(permission.scope or []),
        invisible_people=invisible_people,
    )


async def _cycle_snapshot_people(db: AsyncSession, cycle: PerformanceCycle) -> dict[str, HrbpPermissionPerson]:
    snapshot = await db.scalar(
        select(PerformanceAuthorizationSnapshot).where(
            PerformanceAuthorizationSnapshot.cycle_ref == cycle.cycle_ref
        )
    )
    if snapshot is None:
        return {}
    people = list((await db.execute(
        select(PerformanceAuthorizationSnapshotPerson).where(
            PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.id
        )
    )).scalars().all())
    return _snapshot_people_by_employee(people)


class CycleSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    cycle_ref: str
    name: str
    language: str
    period_year: int
    period_type: str
    period_subtype: str | None
    template_id: int | None
    template_ids: list[int]
    used_template_ids: list[int]
    semester_diff_rules: list[ComparisonRule] = Field(default_factory=list)
    comparison_rules_revision: int = 0
    comparison_rules_editable: bool = True
    comparison_rules_editable_reason: str | None = None
    semester_stages: list[CycleStage] = Field(default_factory=list)
    semester_stages_revision: int = 0
    semester_stages_editable: bool = False
    leaver_range_editable: bool
    leaver_range_editable_reason: str | None = None
    start_at: datetime
    end_at: datetime
    created_at: datetime | None = None
    lock_rule: str
    lock_at: datetime | None
    pre_lock_sync_mode: str
    pre_lock_adjust_until: datetime | None = None
    leaver_enabled: bool
    leaver_start_date: date | None
    leaver_end_date: date | None
    leaver_participation_mode: str
    allow_delete_360: bool = False
    anonymous_360_config: Anonymous360Config = Field(default_factory=Anonymous360Config)
    invitation_out_of_range_tips_config: InvitationOutOfRangeTipsConfig = Field(default_factory=InvitationOutOfRangeTipsConfig)
    overdue_submission_enabled: bool
    overdue_submission_scope: str
    status: str
    people_count: int
    department_count: int
    project_count: int = 0
    projects: list[dict[str, Any]] = []


class CyclePage(BaseModel):
    items: list[CycleSummary]
    total: int
    page: int
    page_size: int


class PeopleRefreshIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., min_length=1, max_length=500)


class ProjectManagerMappingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_employee_no: str = Field(..., min_length=1, max_length=64)
    manager_employee_no: str = Field(..., min_length=1, max_length=64)


class ProjectManagerImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., min_length=1, max_length=500)
    people: list[ProjectManagerMappingIn] = Field(..., min_length=1, max_length=500)


class ManualPersonUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employee_no: str = Field(..., min_length=1, max_length=64)
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    company_org: str | None = Field(default=None, max_length=256)
    department: str | None = Field(default=None, max_length=256)
    department_2: str | None = Field(default=None, max_length=256)
    department_3: str | None = Field(default=None, max_length=256)
    department_4: str | None = Field(default=None, max_length=256)
    department_5: str | None = Field(default=None, max_length=256)
    direct_supervisor_employee_no: str | None = Field(default=None, max_length=64)
    hrbp_employee_no: str | None = Field(default=None, max_length=64)
    employee_type: str | None = Field(default=None, max_length=64)
    job_family: str | None = Field(default=None, max_length=128)
    job_category: str | None = Field(default=None, max_length=128)
    standard_position: str | None = Field(default=None, max_length=256)
    position_level: str | None = Field(default=None, max_length=128)
    hire_date: date | None = None

    @model_validator(mode="after")
    def validate_display_name(self):
        if "display_name" in self.model_fields_set:
            if self.display_name is None or not self.display_name.strip():
                raise ValueError("姓名不能为空")
            self.display_name = self.display_name.strip()
        return self


class ManualPeopleUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., min_length=1, max_length=500)
    people: list[ManualPersonUpdate] = Field(..., min_length=1, max_length=500)

def _project_scope_refs(context: PerformanceAccessContext) -> set[str]:
    return {
        grant.scope_ref
        for grant in context.role_grants
        if grant.scope_type == "PROJECT" and grant.scope_ref
    }


async def _assert_cycle_view_permission(context: PerformanceAccessContext, service: PerformanceCycleService, cycle: PerformanceCycle) -> None:
    if "performance.cycles.manage" in context.permission_codes:
        return
    if "performance.projects.manage" not in context.permission_codes:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="\u65e0\u6743\u67e5\u770b\u5f53\u524d\u5468\u671f")
    project_refs = _project_scope_refs(context)
    if not project_refs or not any(project["project_ref"] in project_refs for project in await service.projects_for_cycle(cycle)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="\u5f53\u524d\u9879\u76ee\u7ba1\u7406\u5458\u8303\u56f4\u4e0d\u5339\u914d")


async def _assert_people_permission(context: PerformanceAccessContext) -> None:
    require_settings_identity(context)
    if "performance.cycles.manage" not in context.permission_codes:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="\u65e0\u6743\u7ef4\u62a4\u5f53\u524d\u5468\u671f\u4eba\u5458\u548c\u90e8\u95e8\u4fe1\u606f")


def _summary(cycle: PerformanceCycle, people_count: int, department_count: int, projects: list[dict[str, Any]], *, can_manage: bool = False) -> CycleSummary:
    leaver_range_editable = datetime.now(timezone.utc) < normalize_cycle_datetime(cycle.start_at)
    data = PerformanceCycleService.serialize(cycle)
    if not can_manage:
        data.update(semester_stages=[], semester_stages_revision=0)
    return CycleSummary(
        **data,
        semester_stages_editable=can_manage and getattr(cycle, "_semester_stages_editable", False),
        used_template_ids=sorted({int(project["template_id"]) for project in projects if str(project.get("template_id") or "").isdigit()}),
        leaver_range_editable=leaver_range_editable,
        leaver_range_editable_reason=None if leaver_range_editable else "绩效环节已开始，不能修改离职人员参评范围",
        people_count=people_count,
        department_count=department_count,
        project_count=len(projects),
        projects=projects,
    )


def _summary_for_context(
    cycle: PerformanceCycle,
    people_count: int,
    department_count: int,
    projects: list[dict[str, Any]],
    context: PerformanceAccessContext,
) -> CycleSummary:
    can_manage = "performance.cycles.manage" in context.permission_codes
    if not can_manage:
        people_count, department_count = 0, 0
    return _summary(cycle, people_count, department_count, projects, can_manage=can_manage)


async def _hydrate_administrator_avatars(db, projects):
    bindings = []
    for project in projects:
        if numbers := project.get("administrator_employee_nos"):
            avatars = project["administrator_avatars"] = {no: {} for no in numbers}
            bindings.extend((fields, no, "") for no, fields in avatars.items())
    await hydrate_avatar_bindings(db, bindings)


async def _draft_evaluated_counts(db, cycles, draft_ids, excluded):
    people = defaultdict(list)
    snapshot, person = PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson
    for ref, employee in (await db.execute(
        select(snapshot.cycle_ref, person).join(person, person.snapshot_id == snapshot.id)
        .where(snapshot.cycle_ref.in_(cycles))
    )).all():
        people[ref].append(employee)

    occupied = defaultdict(Counter)
    project, members, member = PerformanceProject, PerformanceProjectMemberSnapshot, PerformanceProjectMember
    for ref, no in (await db.execute(
        select(project.cycle_ref, member.employee_no).select_from(project)
        .join(members, members.project_id == project.id).join(member, member.snapshot_id == members.id)
        .where(project.cycle_ref.in_(cycles), project.status != PROJECT_STATUS_DRAFT)
    )).all():
        occupied[ref][no] += 1

    tasks = {}
    for ref, project_id, settings in (await db.execute(
        select(project.cycle_ref, project.id, project.settings).where(
            project.cycle_ref.in_(cycles), project.status.in_([PROJECT_STATUS_DRAFT, PROJECT_STATUS_STARTING]),
        )
    )).all():
        task_people, report_only = PerformanceProjectService._classify_people(people[ref], settings or {}, cycles[ref])
        occupied[ref].update(p.employee_no for p in task_people)
        occupied[ref].update(p.employee_no for p in report_only)
        if project_id in draft_ids:
            tasks[project_id] = (ref, task_people)
    return {
        project_id: sum(occupied[ref][p.employee_no] == 1 and p.employee_no not in excluded[ref] for p in task_people)
        for project_id, (ref, task_people) in tasks.items()
    }


async def _visible_summaries(service, cycles, context):
    can_manage = "performance.cycles.manage" in context.permission_codes
    refs = None if can_manage else _project_scope_refs(context)
    summaries = await service.list_summaries(cycles, project_refs=refs)
    excluded = {}
    for cycle in cycles:
        try:
            excluded[cycle.cycle_ref] = await excluded_employee_nos(service.db, context, cycle.cycle_ref)
        except HTTPException as exc:
            if exc.status_code != 403 or exc.detail != "PROJECT_DATA_FORBIDDEN":
                raise
    snapshot, person = PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson
    counts = {}
    if can_manage and excluded:
        counts = {ref: (people, departments) for ref, people, departments in (await service.db.execute(
            select(snapshot.cycle_ref, func.count(person.id), func.count(func.distinct(person.organization_ref)))
            .join(person, person.snapshot_id == snapshot.id).where(or_(*(
                (snapshot.cycle_ref == ref) & person.employee_no.not_in(nos) for ref, nos in excluded.items()
            ))).group_by(snapshot.cycle_ref)
        )).all()}
    projects = {}
    draft_cycles = {}
    draft_ids = set()
    for cycle in cycles:
        ref = cycle.cycle_ref
        if ref not in excluded:
            continue
        for row in summaries[ref][2]:
            if row["status"] != PROJECT_STATUS_DRAFT:
                projects[row["id"]] = excluded[ref]
            elif (row.get("evaluator_rules") or {}).get("groups"):
                draft_cycles[ref] = cycle
                draft_ids.add(row["id"])
    visible_counts = await _draft_evaluated_counts(service.db, draft_cycles, draft_ids, excluded) if draft_ids else {}
    if projects:
        members = PerformanceProjectMemberSnapshot
        latest = select(func.max(members.id)).where(members.project_id.in_(projects)).group_by(members.project_id)
        for project_id, numbers in (await service.db.execute(select(
            members.project_id, members.source_filter["task_generation_employee_nos"],
        ).where(members.id.in_(latest)))).all():
            visible_counts[project_id] = len(set(numbers or ()) - projects[project_id])
    result = []
    for cycle in cycles:
        rows = summaries[cycle.cycle_ref][2]
        hidden = excluded.get(cycle.cycle_ref)
        for row in rows:
            row["evaluated_count"] = visible_counts.get(row["id"], 0)
            if hidden is None:
                row["evaluator_rules"] = {"groups": []}
                row["flow_settings"] = {}
            else:
                row.update(visible_project_settings(row, hidden))
        result.append(_summary_for_context(cycle, *counts.get(cycle.cycle_ref, (0, 0)), rows, context))
    await _hydrate_administrator_avatars(service.db, (project for cycle in result for project in cycle.projects))
    return result


async def _cycle_detail_summary(service, cycle, context):
    return (await _visible_summaries(service, [cycle], context))[0]


@router.get("", response_model=CyclePage)
async def list_cycles(
    keyword: str | None = Query(default=None, max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    service = PerformanceCycleService(db)
    if "performance.cycles.manage" in context.permission_codes:
        cycles, total = await service.list_cycles(keyword, page=page, page_size=page_size)
    elif "performance.projects.manage" in context.permission_codes:
        cycles, total = await service.list_cycles(keyword, project_refs=_project_scope_refs(context), page=page, page_size=page_size)
    else:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="\u65e0\u6743\u67e5\u770b\u5468\u671f\u5217\u8868")
    result = await _visible_summaries(service, cycles, context)
    return CyclePage(items=result, total=total, page=page, page_size=page_size)


@router.post("", response_model=CycleSummary, status_code=status.HTTP_201_CREATED)
async def create_cycle(
    payload: CyclePayload,
    context: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
):
    try:
        exclude = {"semester_stages"} - payload.model_fields_set
        cycle = await PerformanceCycleService(db).create_cycle(payload.model_dump(exclude=exclude), actor_type=context.subject_type, actor_id=context.subject_id)
    except CycleValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    service = PerformanceCycleService(db)
    return await _cycle_detail_summary(service, cycle, context)


@router.get("/template-options")
async def cycle_template_options(
    cycle_id: int | None = None,
    _: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.models import PerformanceTemplate as template

    service = PerformanceCycleService(db)
    previous = service.template_ids(await service.get_cycle(cycle_id)) if cycle_id is not None else []
    rows = await db.execute(select(template.id.label("template_id"), template.name, template.description, template.status).where(
        template.template_kind == "performance", or_(template.status == "active", template.id.in_(previous)),
    ).order_by(template.created_at.desc()))
    return rows.mappings().all()


@router.get("/template-options/{template_id}/workflow")
async def cycle_template_workflow(
    template_id: int,
    cycle_id: int | None = None,
    _: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.template_workflow_service import PerformanceTemplateWorkflowService

    service = PerformanceCycleService(db)
    cycle = await service.get_cycle(cycle_id) if cycle_id is not None else None
    try:
        await service.validate_templates({"template_ids": [template_id]}, cycle, lock=False)
    except CycleValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    nodes, _, _ = await PerformanceTemplateWorkflowService(db).get_nodes(template_id)
    keys = ("node_type", "node_role_code", "executor_role_code", "executor_types")
    return {"nodes": [{key: node.get(key) for key in keys} for node in nodes if node["node_type"] == "evaluation"]}


@router.post("/stage-options", response_model=CycleStageOptions)
async def cycle_stage_options(
    payload: CycleStageOptionsPayload,
    _: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
):
    try:
        return await PerformanceCycleService(db).stage_options(payload.template_ids, payload.cycle_id)
    except CycleValidationError as exc:
        raise HTTPException(422, detail={"code": "CYCLE_STAGES_INVALID", "message": str(exc)}) from exc


@router.post("/comparison-options")
async def comparison_options(
    payload: ComparisonCandidatesPayload,
    _: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
):
    return await PerformanceComparisonConfigService(db).candidates(payload)


@router.get("/{cycle_id}/hrbp-options", response_model=HrbpOptionsResponse)
async def get_cycle_hrbp_options(
    cycle_id: int,
    _: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
) -> HrbpOptionsResponse:
    cycle = await db.get(PerformanceCycle, cycle_id)
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="周期不存在")
    return await _load_hrbp_options(db, cycle)


@router.get("/{cycle_id}/hrbp-permissions", response_model=list[HrbpPermissionResponse])
async def list_cycle_hrbp_permissions(
    cycle_id: int,
    _: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
) -> list[HrbpPermissionResponse]:
    cycle = await db.get(PerformanceCycle, cycle_id)
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="周期不存在")
    people_by_employee = await _cycle_snapshot_people(db, cycle)
    permissions = list((await db.execute(
        select(PerformanceHrbpPermission)
        .where(PerformanceHrbpPermission.cycle_ref == cycle.cycle_ref)
        .order_by(PerformanceHrbpPermission.id)
    )).scalars().all())
    return [_serialize_hrbp_permission(permission, people_by_employee) for permission in permissions]


@router.post("/{cycle_id}/hrbp-permissions", response_model=HrbpPermissionResponse, status_code=status.HTTP_201_CREATED)
async def create_cycle_hrbp_permission(
    cycle_id: int,
    payload: HrbpPermissionPayload,
    context: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
) -> HrbpPermissionResponse:
    cycle = await db.get(PerformanceCycle, cycle_id)
    require_writable_cycle(cycle)
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="周期不存在")
    people_by_employee = await _cycle_snapshot_people(db, cycle)
    unknown = {payload.hrbp, *payload.invisible_people} - set(people_by_employee)
    if unknown:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"周期快照中不存在员工：{', '.join(sorted(unknown))}")
    duplicate = await db.scalar(select(PerformanceHrbpPermission).where(
        PerformanceHrbpPermission.cycle_ref == cycle.cycle_ref,
        PerformanceHrbpPermission.hrbp_employee_no == payload.hrbp,
    ))
    if duplicate is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="当前周期已存在该 HRBP 权限配置")
    permission = PerformanceHrbpPermission(
        cycle_ref=cycle.cycle_ref,
        hrbp_employee_no=payload.hrbp,
        scope=payload.scope,
        invisible_people=payload.invisible_people,
        created_by_type=context.subject_type,
        created_by_ref=str(context.subject_id),
        updated_by_type=context.subject_type,
        updated_by_ref=str(context.subject_id),
    )
    db.add(permission)
    await db.flush()
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type="PERFORMANCE_CYCLE_HRBP_PERMISSION_CREATED",
        cycle_ref=cycle.cycle_ref,
        actor_type=context.subject_type,
        actor_ref=str(context.subject_id),
        subject_type="PERFORMANCE_HRBP_PERMISSION",
        subject_ref=str(permission.id),
        after_state={"hrbp": payload.hrbp, "scope": payload.scope, "invisible_people": payload.invisible_people},
    ))
    from app.performance.notification_people import hrbp_permission_notice

    await hrbp_permission_notice(db, cycle, context, permission, "add")
    await db.commit()
    await db.refresh(permission)
    return _serialize_hrbp_permission(permission, people_by_employee)


@router.patch("/{cycle_id}/hrbp-permissions/{permission_id}", response_model=HrbpPermissionResponse)
async def update_cycle_hrbp_permission(
    cycle_id: int,
    permission_id: int,
    payload: HrbpPermissionPayload,
    context: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
) -> HrbpPermissionResponse:
    cycle = await db.get(PerformanceCycle, cycle_id)
    require_writable_cycle(cycle)
    permission = await db.get(PerformanceHrbpPermission, permission_id)
    if cycle is None or permission is None or permission.cycle_ref != cycle.cycle_ref:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="HRBP 权限配置不存在")
    people_by_employee = await _cycle_snapshot_people(db, cycle)
    unknown = {payload.hrbp, *payload.invisible_people} - set(people_by_employee)
    if unknown:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"周期快照中不存在员工：{', '.join(sorted(unknown))}")
    duplicate = await db.scalar(select(PerformanceHrbpPermission).where(
        PerformanceHrbpPermission.cycle_ref == cycle.cycle_ref,
        PerformanceHrbpPermission.hrbp_employee_no == payload.hrbp,
        PerformanceHrbpPermission.id != permission_id,
    ))
    if duplicate is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="当前周期已存在该 HRBP 权限配置")
    before = {"hrbp": permission.hrbp_employee_no, "scope": list(permission.scope or []), "invisible_people": list(permission.invisible_people or [])}
    permission.hrbp_employee_no = payload.hrbp
    permission.scope = payload.scope
    permission.invisible_people = payload.invisible_people
    permission.updated_by_type = context.subject_type
    permission.updated_by_ref = str(context.subject_id)
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type="PERFORMANCE_CYCLE_HRBP_PERMISSION_UPDATED",
        cycle_ref=cycle.cycle_ref,
        actor_type=context.subject_type,
        actor_ref=str(context.subject_id),
        subject_type="PERFORMANCE_HRBP_PERMISSION",
        subject_ref=str(permission.id),
        before_state=before,
        after_state={"hrbp": payload.hrbp, "scope": payload.scope, "invisible_people": payload.invisible_people},
    ))
    if before != {"hrbp": payload.hrbp, "scope": payload.scope, "invisible_people": payload.invisible_people}:
        from app.performance.notification_people import hrbp_permission_notice

        await db.flush()
        if before["hrbp"] != payload.hrbp:
            await hrbp_permission_notice(db, cycle, context, permission, "remove", before=before)
            await hrbp_permission_notice(db, cycle, context, permission, "add")
        else:
            await hrbp_permission_notice(db, cycle, context, permission, "change", before=before)
    await db.commit()
    await db.refresh(permission)
    return _serialize_hrbp_permission(permission, people_by_employee)


@router.delete("/{cycle_id}/hrbp-permissions/{permission_id}", response_model=None, status_code=status.HTTP_204_NO_CONTENT)
async def delete_cycle_hrbp_permission(
    cycle_id: int,
    permission_id: int,
    context: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
) -> None:
    cycle = await db.get(PerformanceCycle, cycle_id)
    require_writable_cycle(cycle)
    permission = await db.get(PerformanceHrbpPermission, permission_id)
    if cycle is None or permission is None or permission.cycle_ref != cycle.cycle_ref:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="HRBP 权限配置不存在")
    await db.delete(permission)
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type="PERFORMANCE_CYCLE_HRBP_PERMISSION_DELETED",
        cycle_ref=cycle.cycle_ref,
        actor_type=context.subject_type,
        actor_ref=str(context.subject_id),
        subject_type="PERFORMANCE_HRBP_PERMISSION",
        subject_ref=str(permission.id),
    ))
    from app.performance.notification_people import hrbp_permission_notice

    await hrbp_permission_notice(db, cycle, context, permission, "remove", before={"hrbp": permission.hrbp_employee_no, "scope": permission.scope})
    await db.commit()


@router.get("/{cycle_id}", response_model=CycleSummary)
async def get_cycle(
    cycle_id: int,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    service = PerformanceCycleService(db)
    cycle = await service.get_cycle(cycle_id)
    await _assert_cycle_view_permission(context, service, cycle)
    return await _cycle_detail_summary(service, cycle, context)


@router.get("/{cycle_id}/people", response_model=list[CyclePerson])
async def get_cycle_people(
    cycle_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    service = PerformanceCycleService(db)
    cycle = await service.get_cycle(cycle_id)
    await _assert_people_permission(context)
    people = await service.people_for_cycle(cycle)
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    people = [person for person in people if person["employee_no"] not in excluded]
    changed_nos = await service.changed_employee_nos(cycle)
    for person in people:
        person["has_change"] = person["employee_no"] in changed_nos
    await hydrate_avatar_rows(db, people)
    return people


@router.get("/{cycle_id}/people/page", response_model=CyclePersonPage)
async def page_cycle_people(
    cycle_id: int,
    keyword: str | None = Query(default=None, max_length=128),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    employee_no: Annotated[str | None, Query(max_length=128)] = None,
):
    service = PerformanceCycleService(db)
    cycle = await service.get_cycle(cycle_id)
    await _assert_people_permission(context)
    people = await service.people_for_cycle(cycle)
    names_by_employee: dict[str, str] = {person["employee_no"]: person["display_name"] for person in people}
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    people = [person for person in people if person["employee_no"] not in excluded]
    for person in people:
        supervisor = person.get("direct_supervisor_employee_no")
        if supervisor:
            person["direct_supervisor_name"] = names_by_employee.get(supervisor, supervisor)
        hrbp = person.get("hrbp_employee_no")
        if hrbp:
            person["hrbp_name"] = names_by_employee.get(hrbp, hrbp)
    changed_nos = await service.changed_employee_nos(cycle)
    for person in people:
        person["has_change"] = person["employee_no"] in changed_nos
    if employee_no:
        people = [person for person in people if person["employee_no"] == employee_no]
    if keyword and keyword.strip():
        pattern = keyword.strip().casefold()
        people = [person for person in people if pattern in person["display_name"].casefold() or pattern in person["employee_no"].casefold()]
    total = len(people)
    items = people[offset : offset + limit]
    await hydrate_avatar_rows(db, items)
    return {"items": items, "total": total, "offset": offset, "limit": limit}


@router.get("/{cycle_id}/people/{employee_no}/change-records", response_model=list[CyclePersonChangeRecord])
async def get_cycle_person_change_records(
    cycle_id: int,
    employee_no: str,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    service = PerformanceCycleService(db)
    cycle = await service.get_cycle(cycle_id)
    await _assert_people_permission(context)
    if employee_no.strip() in await excluded_employee_nos(db, context, cycle.cycle_ref):
        raise HTTPException(404, "周期人员不存在")
    return await service.person_change_records(cycle, employee_no)


@router.post("/{cycle_id}/people/{employee_no}/update-info", response_model=CyclePersonInfoUpdateResult)
async def update_cycle_person_info(
    cycle_id: int,
    employee_no: str,
    payload: PersonInfoUpdateIn,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from types import SimpleNamespace

    from sqlalchemy.exc import SQLAlchemyError
    from app.performance.notification_people import snapshot_failure, snapshot_notice

    service = PerformanceCycleService(db)
    cycle = await service.get_cycle(cycle_id)
    require_writable_cycle(cycle)
    await _assert_people_permission(context)
    if employee_no.strip() in await excluded_employee_nos(db, context, cycle.cycle_ref):
        raise HTTPException(404, "周期人员不存在")
    fields = list(payload.update_fields)
    notice_cycle = SimpleNamespace(id=cycle.id, name=cycle.name)
    try:
        changed = await service.update_person_info_from_roster(
            cycle, employee_no, fields,
            actor_type=context.subject_type, actor_id=context.subject_id,
            on_change=lambda: snapshot_notice(db, notice_cycle, context, fields=fields),
        )
    except CycleValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT if "已开始" in str(exc) else status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except (SQLAlchemyError, EmployeeRosterContractError):
        await snapshot_failure(db, notice_cycle, context, fields)
        raise
    people = await service.people_for_cycle(cycle)
    names_by_employee = {person["employee_no"]: person["display_name"] for person in people}
    changed_nos = await service.changed_employee_nos(cycle)
    person = next((item for item in people if item["employee_no"] == employee_no), None)
    if person is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="周期人员不存在")
    supervisor = person.get("direct_supervisor_employee_no")
    if supervisor:
        person["direct_supervisor_name"] = names_by_employee.get(supervisor, supervisor)
    hrbp = person.get("hrbp_employee_no")
    if hrbp:
        person["hrbp_name"] = names_by_employee.get(hrbp, hrbp)
    person["has_change"] = True if changed else employee_no in changed_nos
    return {"changed": changed, "person": person}


@router.get("/{cycle_id}/departments/page", response_model=CycleDepartmentPage)
async def page_cycle_departments(
    cycle_id: int,
    keyword: str | None = Query(default=None, max_length=128),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    service = PerformanceCycleService(db)
    cycle = await service.get_cycle(cycle_id)
    await _assert_people_permission(context)
    people = await service.people_for_cycle(cycle)
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    groups: dict[str, dict[str, int]] = {}
    for person in people:
        if person["employee_no"] in excluded:
            continue
        path = person.get("organization_ref")
        if not path:
            continue
        segments = [part for part in path.split("/") if part]
        if not segments:
            continue
        name = segments[-1]
        parent = segments[-2] if len(segments) > 1 else None
        groups.setdefault(name, {"parent_department": parent, "people_count": 0})
        groups[name]["people_count"] += 1
    sorted_names = sorted(groups.keys())
    if keyword and keyword.strip():
        pattern = keyword.strip().casefold()
        sorted_names = [name for name in sorted_names if pattern in name.casefold()]
    total = len(sorted_names)
    items = [
        {"department_name": name, "parent_department": groups[name]["parent_department"], "people_count": groups[name]["people_count"]}
        for name in sorted_names[offset : offset + limit]
    ]
    return {"items": items, "total": total, "offset": offset, "limit": limit}


@router.patch("/{cycle_id}", response_model=CycleSummary)
async def update_cycle(
    cycle_id: int,
    payload: CyclePatch,
    context: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
):
    service = PerformanceCycleService(db)
    cycle = await service.get_cycle(cycle_id)
    require_writable_cycle(cycle)
    try:
        cycle = await service.update_cycle(cycle, payload.model_dump(exclude_unset=True), actor_type=context.subject_type, actor_id=context.subject_id)
    except CycleValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return await _cycle_detail_summary(service, cycle, context)


@router.patch("/{cycle_id}/people", response_model=CycleSummary)
async def refresh_cycle_people(
    cycle_id: int,
    payload: PeopleRefreshIn,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.notification_people import snapshot_notice

    service = PerformanceCycleService(db)
    cycle = await service.get_cycle(cycle_id)
    require_writable_cycle(cycle)
    await _assert_people_permission(context)
    try:
        cycle = await service.refresh_people(cycle, actor_type=context.subject_type, actor_id=context.subject_id, reason=payload.reason,
            on_change=lambda: snapshot_notice(db, cycle, context))
    except CycleValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return await _cycle_detail_summary(service, cycle, context)


@router.patch("/{cycle_id}/people/project-managers", response_model=list[CyclePerson])
async def import_cycle_project_managers(
    cycle_id: int,
    payload: ProjectManagerImportIn,
    context: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
):
    service = PerformanceCycleService(db)
    cycle = await service.get_cycle(cycle_id)
    require_writable_cycle(cycle)
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    if any(row.target_employee_no.strip() in excluded for row in payload.people):
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    try:
        people = await service.update_project_managers(cycle, [row.model_dump() for row in payload.people], actor_type=context.subject_type, actor_id=context.subject_id, reason=payload.reason)
        return [person for person in people if person["employee_no"] not in excluded]
    except CycleValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT if "已启动" in str(exc) else status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.patch("/{cycle_id}/people/manual", response_model=CycleSummary)
async def update_cycle_people_manually(
    cycle_id: int,
    payload: ManualPeopleUpdateIn,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    service = PerformanceCycleService(db)
    cycle = await service.get_cycle(cycle_id)
    require_writable_cycle(cycle)
    await _assert_people_permission(context)
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    if any(item.employee_no.strip() in excluded for item in payload.people):
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    try:
        cycle = await service.update_people_manually(cycle, [item.model_dump(exclude_unset=True) for item in payload.people], actor_type=context.subject_type, actor_id=context.subject_id, reason=payload.reason)
    except CycleValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return await _cycle_detail_summary(service, cycle, context)

@router.delete("/{cycle_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_cycle(
    cycle_id: int,
    context: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
):
    cycle = await PerformanceCycleService(db).get_cycle(cycle_id)
    require_writable_cycle(cycle)
    try:
        await PerformanceCycleService(db).delete_cycle(cycle, actor_type=context.subject_type, actor_id=context.subject_id)
    except CycleValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc




