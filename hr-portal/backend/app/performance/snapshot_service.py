"""Cycle authorization snapshot inputs and dynamic identity resolution."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime

from sqlalchemy import String, cast, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.employee_roster_contract import EmployeeRosterContractError, ORGANIZATION_FIELDS, employee_roster_table, normalize_employee_no, normalize_roster_text, organization_path
from app.performance.models import (
    AUTHORIZATION_SNAPSHOT_STATUS_DRAFT,
    AUTHORIZATION_SNAPSHOT_STATUS_LOCKED,
    DYNAMIC_ASSIGNMENT_ACTOR_TYPE_EMPLOYEE,
    DYNAMIC_ASSIGNMENT_SOURCE_CONFIGURATION,
    DYNAMIC_ASSIGNMENT_SOURCE_MANUAL,
    DYNAMIC_ASSIGNMENT_SOURCE_SYNC,
    DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE,
    DYNAMIC_IDENTITY_TYPE_APPEAL_HANDLER,
    DYNAMIC_IDENTITY_TYPE_CALIBRATOR,
    DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER,
    DYNAMIC_IDENTITY_TYPE_HRBP,
    DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER,
    DYNAMIC_IDENTITY_TYPE_PROJECT_ADMIN,
    DYNAMIC_IDENTITY_TYPE_REVIEWER_360,
    DYNAMIC_IDENTITY_TYPE_SELF,
    PerformanceAuthorizationSnapshot,
    PerformanceAuthorizationSnapshotPerson,
    PerformanceAuditEvent,
    PerformanceDynamicIdentityAssignment,
    PerformanceIdentityLink,
)


_DYNAMIC_IDENTITY_TYPES = {
    DYNAMIC_IDENTITY_TYPE_SELF,
    DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER,
    DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER,
    DYNAMIC_IDENTITY_TYPE_HRBP,
    DYNAMIC_IDENTITY_TYPE_REVIEWER_360,
    DYNAMIC_IDENTITY_TYPE_CALIBRATOR,
    DYNAMIC_IDENTITY_TYPE_PROJECT_ADMIN,
    DYNAMIC_IDENTITY_TYPE_APPEAL_HANDLER,
}
_DYNAMIC_ASSIGNMENT_SOURCE_TYPES = {
    DYNAMIC_ASSIGNMENT_SOURCE_SYNC,
    DYNAMIC_ASSIGNMENT_SOURCE_MANUAL,
    DYNAMIC_ASSIGNMENT_SOURCE_CONFIGURATION,
}


class SnapshotLockedError(ValueError):
    """Raised when a structural mutation targets a locked authorization snapshot."""


@dataclass(frozen=True)
class RosterAuthorizationInput:
    employee_no: str
    display_name: str
    source_roster_id: int | None = None
    portal_user_id: int | None = None
    company_org: str | None = None
    bu: str | None = None
    department: str | None = None
    department_2: str | None = None
    department_3: str | None = None
    department_4: str | None = None
    department_5: str | None = None
    organization_ref: str | None = None
    direct_supervisor_source_value: str | None = None
    hrbp_source_value: str | None = None
    employee_type: str | None = None
    employment_status: str | None = None
    job_family: str | None = None
    job_category: str | None = None
    standard_position: str | None = None
    position_level: str | None = None
    hire_date: date | None = None
    departure_date: date | None = None


@dataclass(frozen=True)
class SnapshotPersonState:
    employee_no: str
    display_name: str
    source_roster_id: int | None = None
    portal_user_id: int | None = None
    company_org: str | None = None
    bu: str | None = None
    department: str | None = None
    department_2: str | None = None
    department_3: str | None = None
    department_4: str | None = None
    department_5: str | None = None
    organization_ref: str | None = None
    direct_supervisor_employee_no: str | None = None
    direct_supervisor_source_value: str | None = None
    hrbp_employee_no: str | None = None
    hrbp_source_value: str | None = None
    employee_type: str | None = None
    employment_status: str | None = None
    live_employment_status: str | None = None
    job_family: str | None = None
    job_category: str | None = None
    standard_position: str | None = None
    position_level: str | None = None
    hire_date: date | None = None
    departure_date: date | None = None


@dataclass(frozen=True)
class DynamicIdentityInput:
    actor_type: str
    actor_ref: str
    identity_type: str
    target_type: str
    target_ref: str
    source_type: str = DYNAMIC_ASSIGNMENT_SOURCE_CONFIGURATION
    assigned_by_type: str | None = None
    assigned_by_ref: str | None = None
    is_active: bool = True


@dataclass(frozen=True)
class DynamicIdentityScope:
    identity_type: str
    target_type: str
    target_ref: str


def _normalized_reference(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _reference_key(value: str | None) -> str | None:
    normalized = _normalized_reference(value)
    return normalized.casefold() if normalized else None


def _require_audit_actor_type(value: str) -> str:
    normalized = _normalized_reference(value)
    if normalized is None:
        raise ValueError("审计必须包含实际操作者类型")
    return normalized


def _require_audit_actor_ref(value: str) -> str:
    normalized = _normalized_reference(value)
    if normalized is None:
        raise ValueError("审计必须包含实际操作者引用")
    return normalized


def _assignment_key(assignment: DynamicIdentityInput | PerformanceDynamicIdentityAssignment) -> tuple[str, str, str, str, str]:
    return (
        assignment.actor_type,
        assignment.actor_ref,
        assignment.identity_type,
        assignment.target_type,
        assignment.target_ref,
    )


def _assignment_state(assignment: DynamicIdentityInput | PerformanceDynamicIdentityAssignment) -> dict:
    return {
        "target_type": assignment.target_type,
        "target_ref": assignment.target_ref,
        "source_type": assignment.source_type,
        "assigned_by_type": assignment.assigned_by_type,
        "assigned_by_ref": assignment.assigned_by_ref,
        "is_active": assignment.is_active,
    }


def _with_trusted_invitation_origin(
    assignment: DynamicIdentityInput,
    actor_type: str,
    actor_ref: str,
) -> DynamicIdentityInput:
    if assignment.identity_type != DYNAMIC_IDENTITY_TYPE_REVIEWER_360:
        if assignment.assigned_by_type or assignment.assigned_by_ref:
            raise ValueError("仅 360°评估人指派可以记录邀请来源")
        return assignment
    if (assignment.assigned_by_type, assignment.assigned_by_ref) not in {
        (None, None),
        (actor_type, actor_ref),
    }:
        raise ValueError("360°评估人邀请来源必须与实际操作者一致")
    return replace(assignment, assigned_by_type=actor_type, assigned_by_ref=actor_ref)


def assert_snapshot_mutable(status: str) -> None:
    if status == AUTHORIZATION_SNAPSHOT_STATUS_LOCKED:
        raise SnapshotLockedError("授权快照已锁定，不能修改人员、组织、汇报关系或动态身份输入")


def build_snapshot_people(
    roster_inputs: Iterable[RosterAuthorizationInput],
) -> tuple[SnapshotPersonState, ...]:
    """Resolve roster text references to immutable employee-number relationships."""
    rows = tuple(roster_inputs)
    by_employee_no: dict[str, RosterAuthorizationInput] = {}
    employee_references: dict[str, str] = {}
    name_references: dict[str, list[str]] = {}
    for row in rows:
        employee_no = _normalized_reference(row.employee_no)
        display_name = _normalized_reference(row.display_name)
        if employee_no is None or display_name is None:
            raise ValueError("员工快照必须包含 employee_no 和 display_name")
        employee_key = _reference_key(employee_no)
        if employee_key in employee_references:
            raise ValueError(f"员工编号重复：{employee_no}")
        by_employee_no[employee_no] = row
        employee_references[employee_key] = employee_no
        name_key = _reference_key(display_name)
        if name_key:
            name_references.setdefault(name_key, []).append(employee_no)

    def resolve_reference(value: str | None) -> str | None:
        key = _reference_key(value)
        if key is None:
            return None
        if key in employee_references:
            return employee_references[key]
        candidates = name_references.get(key, [])
        return candidates[0] if len(candidates) == 1 else None

    people = []
    for employee_no, row in by_employee_no.items():
        people.append(
            SnapshotPersonState(
                employee_no=employee_no,
                display_name=_normalized_reference(row.display_name) or "",
                source_roster_id=row.source_roster_id,
                bu=_normalized_reference(row.bu),
                **{key: _normalized_reference(getattr(row, key)) for key in ORGANIZATION_FIELDS},
                organization_ref=organization_path(row),
                direct_supervisor_employee_no=resolve_reference(row.direct_supervisor_source_value),
                direct_supervisor_source_value=_normalized_reference(
                    row.direct_supervisor_source_value
                ),
                hrbp_employee_no=resolve_reference(row.hrbp_source_value),
                hrbp_source_value=_normalized_reference(row.hrbp_source_value),
                employee_type=_normalized_reference(row.employee_type),
                employment_status=_normalized_reference(row.employment_status),
                live_employment_status=_normalized_reference(row.employment_status),
                job_family=_normalized_reference(row.job_family),
                job_category=_normalized_reference(row.job_category),
                standard_position=_normalized_reference(row.standard_position),
                position_level=_normalized_reference(row.position_level),
                hire_date=row.hire_date,
                departure_date=row.departure_date,
            )
        )
    return tuple(sorted(people, key=lambda person: person.employee_no))


def apply_live_employment_statuses(
    people: Iterable[SnapshotPersonState],
    statuses_by_employee_no: Mapping[str, str | None],
) -> tuple[SnapshotPersonState, ...]:
    """Apply the sole post-lock live field without touching frozen relationships."""
    normalized_statuses = {
        normalized: _normalized_reference(status)
        for employee_no, status in statuses_by_employee_no.items()
        if (normalized := _normalized_reference(employee_no)) is not None
    }
    return tuple(
        replace(
            person,
            live_employment_status=normalized_statuses.get(
                person.employee_no,
                person.live_employment_status,
            ),
        )
        for person in people
    )


def resolve_identity_scopes(
    people: Iterable[SnapshotPersonState],
    assignments: Iterable[DynamicIdentityInput],
    *,
    actor_type: str,
    actor_ref: str,
    identity_type: str,
    target_employee_no: str | None = None,
) -> tuple[DynamicIdentityScope, ...]:
    """Resolve snapshot relationships and explicit dynamic assignments for one actor."""
    if identity_type == DYNAMIC_IDENTITY_TYPE_HRBP:
        return ()
    actor_ref = _normalized_reference(actor_ref) or ""
    people_by_employee = {person.employee_no: person for person in people}
    candidates = people_by_employee.values() if target_employee_no is None else (
        (people_by_employee[target_employee_no],) if target_employee_no in people_by_employee else ()
    )
    scopes: set[tuple[str, str]] = set()

    if actor_type == DYNAMIC_ASSIGNMENT_ACTOR_TYPE_EMPLOYEE:
        if identity_type == DYNAMIC_IDENTITY_TYPE_SELF and actor_ref in people_by_employee and target_employee_no in (None, actor_ref):
            scopes.add((DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE, actor_ref))
        elif identity_type == DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER:
            scopes.update(
                (DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE, person.employee_no)
                for person in candidates
                if person.direct_supervisor_employee_no == actor_ref
            )
        elif identity_type == DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER:
            for person in candidates:
                manager_employee_no = person.direct_supervisor_employee_no
                visited: set[str] = set()
                while manager_employee_no and manager_employee_no not in visited:
                    visited.add(manager_employee_no)
                    manager = people_by_employee.get(manager_employee_no)
                    manager_employee_no = (
                        manager.direct_supervisor_employee_no if manager is not None else None
                    )
                    if manager_employee_no == actor_ref:
                        scopes.add((DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE, person.employee_no))
                        break

    for assignment in assignments:
        if (
            assignment.is_active
            and assignment.actor_type == actor_type
            and assignment.actor_ref == actor_ref
            and assignment.identity_type == identity_type
            and (target_employee_no is None or (assignment.target_type, assignment.target_ref) == (
                DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE, target_employee_no,
            ))
        ):
            scopes.add((assignment.target_type, assignment.target_ref))

    return tuple(
        DynamicIdentityScope(
            identity_type=identity_type,
            target_type=target_type,
            target_ref=target_ref,
        )
        for target_type, target_ref in sorted(scopes)
    )


async def refresh_live_employment_statuses(db):
    people = (await db.execute(select(
        PerformanceAuthorizationSnapshotPerson.id,
        PerformanceAuthorizationSnapshotPerson.employee_no,
        PerformanceAuthorizationSnapshotPerson.live_employment_status,
    ).order_by(PerformanceAuthorizationSnapshotPerson.id).with_for_update())).all()
    if not people:
        return 0, "绩效在职状态刷新：人员=0，更新=0"
    roster = employee_roster_table()
    status_fields = [field for field in ("employment_status", "active_status") if field in roster.c]
    if "employee_no" not in roster.c or not status_fields:
        raise EmployeeRosterContractError("员工实时花名册缺少工号或在职状态字段")
    employee_nos = sorted({normalize_employee_no(no) for _, no, _ in people} - {None})
    statuses = {}
    aliases = {
        "在职": "在职", "in_service": "在职",
        "离职": "离职", "已离职": "离职", "dimissed": "离职",
        "dismissed": "离职", "departed": "离职",
    }
    for start in range(0, len(employee_nos), 1000):
        numbers = employee_nos[start:start + 1000]
        rows = (await db.execute(select(
            roster.c.employee_no, *(roster.c[field] for field in status_fields),
        ).where(func.trim(cast(roster.c.employee_no, String)).in_(numbers)))).all()
        for row in rows:
            employee_no = normalize_employee_no(row[0])
            values = statuses.setdefault(employee_no, set())
            for value in row[1:]:
                value = normalize_roster_text(value)
                if value is not None:
                    values.add(aliases.get(value.lower(), "UNKNOWN"))
    targets = {}
    counts = {"missing": 0, "empty": 0, "unknown": 0, "conflict": 0}
    for employee_no in employee_nos:
        values = statuses.get(employee_no)
        if values is None:
            counts["missing"] += 1
        elif not values:
            counts["empty"] += 1
        elif "UNKNOWN" in values:
            counts["unknown"] += 1
        elif len(values) != 1:
            counts["conflict"] += 1
        else:
            targets[employee_no] = next(iter(values))
    updates = {}
    for person_id, employee_no, previous in people:
        target = targets.get(normalize_employee_no(employee_no))
        if target is not None and previous != target:
            updates.setdefault(target, []).append(person_id)
    for target, ids in updates.items():
        for start in range(0, len(ids), 1000):
            await db.execute(update(PerformanceAuthorizationSnapshotPerson).where(
                PerformanceAuthorizationSnapshotPerson.id.in_(ids[start:start + 1000]),
            ).values(live_employment_status=target).execution_options(synchronize_session=False))
    changed = sum(len(ids) for ids in updates.values())
    message = (f"绩效在职状态刷新：人员={len(people)}，更新={changed}，"
               f"缺失工号={counts['missing']}，空状态={counts['empty']}，"
               f"未知状态={counts['unknown']}，冲突工号={counts['conflict']}")
    return changed, message


class PerformanceAuthorizationSnapshotService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def sync_roster(
        self,
        cycle_ref: str,
        roster_inputs: Iterable[RosterAuthorizationInput],
        *,
        actor_type: str,
        actor_ref: str,
        allow_locked_update: bool = False,
        commit: bool = True,
    ) -> PerformanceAuthorizationSnapshot:
        cycle_ref = _normalized_reference(cycle_ref)
        if cycle_ref is None:
            raise ValueError("cycle_ref 不能为空")
        snapshot = (
            await self.db.execute(
                select(PerformanceAuthorizationSnapshot)
                .where(PerformanceAuthorizationSnapshot.cycle_ref == cycle_ref)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if snapshot is None:
            snapshot = PerformanceAuthorizationSnapshot(cycle_ref=cycle_ref)
            self.db.add(snapshot)
            await self.db.flush()
        if snapshot.status == AUTHORIZATION_SNAPSHOT_STATUS_LOCKED and not allow_locked_update:
            assert_snapshot_mutable(snapshot.status)

        linked_portal_users = {
            link.employee_no: link.portal_user_id
            for link in (
                await self.db.execute(
                    select(PerformanceIdentityLink).where(PerformanceIdentityLink.is_active.is_(True))
                )
            ).scalars()
        }
        people = tuple(
            replace(
                person,
                portal_user_id=person.portal_user_id or linked_portal_users.get(person.employee_no),
            )
            for person in build_snapshot_people(roster_inputs)
        )
        existing_people = {
            person.employee_no: person
            for person in (
                await self.db.execute(
                    select(PerformanceAuthorizationSnapshotPerson).where(
                        PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.id
                    )
                )
            ).scalars()
        }
        incoming_employee_nos = {person.employee_no for person in people}
        for person in people:
            record = existing_people.pop(person.employee_no, None)
            if record is None:
                record = PerformanceAuthorizationSnapshotPerson(
                    snapshot_id=snapshot.id,
                    employee_no=person.employee_no,
                    display_name=person.display_name,
                )
                self.db.add(record)
            record.live_employment_status = person.employment_status
            if record.is_manually_maintained:
                record.employment_status = person.employment_status
                record.departure_date = person.departure_date
                continue
            record.source_roster_id = person.source_roster_id
            record.portal_user_id = person.portal_user_id
            record.display_name = person.display_name
            record.bu = person.bu
            for field in ORGANIZATION_FIELDS:
                setattr(record, field, getattr(person, field))
            record.organization_ref = organization_path(person)
            record.direct_supervisor_employee_no = person.direct_supervisor_employee_no
            record.direct_supervisor_source_value = person.direct_supervisor_source_value
            record.hrbp_employee_no = person.hrbp_employee_no
            record.hrbp_source_value = person.hrbp_source_value
            record.employee_type = person.employee_type
            record.employment_status = person.employment_status
            record.job_family = person.job_family
            record.job_category = person.job_category
            record.standard_position = person.standard_position
            record.position_level = person.position_level
            record.hire_date = person.hire_date
            record.departure_date = person.departure_date
        for employee_no, record in existing_people.items():
            if employee_no not in incoming_employee_nos and not record.is_manually_maintained:
                await self.db.delete(record)

        snapshot.last_synced_at = datetime.now(UTC)
        self._append_audit_event(
            event_type="AUTHORIZATION_SNAPSHOT_SYNCED",
            actor_type=_require_audit_actor_type(actor_type),
            actor_ref=_require_audit_actor_ref(actor_ref),
            cycle_ref=cycle_ref,
            after_state={"person_count": len(people), "status": snapshot.status},
        )
        if commit:
            await self.db.commit()
            await self.db.refresh(snapshot)
        return snapshot

    async def replace_dynamic_assignments(
        self,
        cycle_ref: str,
        assignments: Iterable[DynamicIdentityInput],
        *,
        actor_type: str,
        actor_ref: str,
    ) -> None:
        snapshot = await self._get_snapshot(cycle_ref, for_update=True)
        if snapshot.status == AUTHORIZATION_SNAPSHOT_STATUS_LOCKED:
            assert_snapshot_mutable(snapshot.status)
        actor_type = _require_audit_actor_type(actor_type)
        actor_ref = _require_audit_actor_ref(actor_ref)
        normalized_assignments = tuple(
            _with_trusted_invitation_origin(assignment, actor_type, actor_ref)
            for assignment in assignments
        )
        for assignment in normalized_assignments:
            if assignment.identity_type not in _DYNAMIC_IDENTITY_TYPES:
                raise ValueError(f"未知动态身份：{assignment.identity_type}")
            if assignment.source_type not in _DYNAMIC_ASSIGNMENT_SOURCE_TYPES:
                raise ValueError(f"未知动态身份来源：{assignment.source_type}")
            if not _normalized_reference(assignment.actor_ref) or not _normalized_reference(
                assignment.target_ref
            ):
                raise ValueError("动态身份指派必须包含 actor_ref 和 target_ref")
            if bool(assignment.assigned_by_type) != bool(assignment.assigned_by_ref):
                raise ValueError("动态身份指派人类型和引用必须同时填写")

        existing_assignments = (
            await self.db.execute(
                select(PerformanceDynamicIdentityAssignment).where(
                    PerformanceDynamicIdentityAssignment.snapshot_id == snapshot.id
                )
            )
        ).scalars().all()
        existing_by_key = {_assignment_key(assignment): assignment for assignment in existing_assignments}
        incoming_by_key = {_assignment_key(assignment): assignment for assignment in normalized_assignments}
        await self.db.execute(
            delete(PerformanceDynamicIdentityAssignment).where(
                PerformanceDynamicIdentityAssignment.snapshot_id == snapshot.id
            )
        )
        self.db.add_all(
            [
                PerformanceDynamicIdentityAssignment(
                    snapshot_id=snapshot.id,
                    actor_type=assignment.actor_type,
                    actor_ref=assignment.actor_ref,
                    identity_type=assignment.identity_type,
                    target_type=assignment.target_type,
                    target_ref=assignment.target_ref,
                    source_type=assignment.source_type,
                    assigned_by_type=assignment.assigned_by_type,
                    assigned_by_ref=assignment.assigned_by_ref,
                    is_active=assignment.is_active,
                )
                for assignment in normalized_assignments
            ]
        )
        for assignment in normalized_assignments:
            key = _assignment_key(assignment)
            previous = existing_by_key.get(key)
            if previous is None:
                self._append_audit_event(
                    event_type=(
                        "REVIEWER_360_INVITED"
                        if assignment.identity_type == DYNAMIC_IDENTITY_TYPE_REVIEWER_360
                        else "DYNAMIC_IDENTITY_ASSIGNED"
                    ),
                    actor_type=actor_type,
                    actor_ref=actor_ref,
                    cycle_ref=cycle_ref,
                    employee_no=(
                        assignment.target_ref
                        if assignment.target_type == DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE
                        else None
                    ),
                    subject_type=assignment.identity_type,
                    subject_ref=assignment.actor_ref,
                    after_state={
                        "target_type": assignment.target_type,
                        "target_ref": assignment.target_ref,
                        "source_type": assignment.source_type,
                        "assigned_by_type": assignment.assigned_by_type,
                        "assigned_by_ref": assignment.assigned_by_ref,
                    },
                )
            elif _assignment_state(previous) != _assignment_state(assignment):
                self._append_audit_event(
                    event_type="DYNAMIC_IDENTITY_UPDATED",
                    actor_type=actor_type,
                    actor_ref=actor_ref,
                    cycle_ref=cycle_ref,
                    employee_no=(assignment.target_ref if assignment.target_type == DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE else None),
                    subject_type=assignment.identity_type,
                    subject_ref=assignment.actor_ref,
                    before_state=_assignment_state(previous),
                    after_state=_assignment_state(assignment),
                )
        for assignment in existing_assignments:
            key = _assignment_key(assignment)
            if key not in incoming_by_key:
                self._append_audit_event(
                    event_type="DYNAMIC_IDENTITY_REVOKED",
                    actor_type=actor_type,
                    actor_ref=actor_ref,
                    cycle_ref=cycle_ref,
                    employee_no=(
                        assignment.target_ref
                        if assignment.target_type == DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE
                        else None
                    ),
                    subject_type=assignment.identity_type,
                    subject_ref=assignment.actor_ref,
                    before_state=_assignment_state(assignment),
                )
        await self.db.commit()

    async def lock_snapshot(
        self,
        cycle_ref: str,
        *,
        actor_type: str,
        actor_ref: str,
        commit: bool = True,
    ) -> PerformanceAuthorizationSnapshot:
        snapshot = await self._get_snapshot(cycle_ref, for_update=True)
        if snapshot.status == AUTHORIZATION_SNAPSHOT_STATUS_DRAFT:
            snapshot.status = AUTHORIZATION_SNAPSHOT_STATUS_LOCKED
            snapshot.locked_at = datetime.now(UTC)
            self._append_audit_event(
                event_type="AUTHORIZATION_SNAPSHOT_LOCKED",
                actor_type=_require_audit_actor_type(actor_type),
                actor_ref=_require_audit_actor_ref(actor_ref),
                cycle_ref=cycle_ref,
                after_state={"status": snapshot.status},
            )
            if commit:
                await self.db.commit()
                await self.db.refresh(snapshot)
        return snapshot

    async def sync_employment_statuses(
        self,
        cycle_ref: str,
        statuses_by_employee_no: Mapping[str, str | None],
    ) -> None:
        snapshot = await self._get_snapshot(cycle_ref)
        people = (
            await self.db.execute(
                select(PerformanceAuthorizationSnapshotPerson).where(
                    PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.id
                )
            )
        ).scalars().all()
        normalized_statuses = {
            normalized: _normalized_reference(status)
            for employee_no, status in statuses_by_employee_no.items()
            if (normalized := _normalized_reference(employee_no)) is not None
        }
        for person in people:
            if person.employee_no in normalized_statuses:
                person.live_employment_status = normalized_statuses[person.employee_no]
        await self.db.commit()

    async def resolve_scopes(
        self,
        cycle_ref: str,
        *,
        actor_type: str,
        actor_ref: str,
        identity_type: str,
    ) -> tuple[DynamicIdentityScope, ...]:
        return (await self.resolve_scopes_batch(
            cycle_ref, actor_type=actor_type, actor_ref=actor_ref,
            identity_types=(identity_type,),
        ))[identity_type]

    async def resolve_scopes_batch(
        self,
        cycle_ref: str,
        *,
        actor_type: str,
        actor_ref: str,
        identity_types: Iterable[str],
        hrbp_members=None,
        target_employee_no: str | None = None,
    ) -> dict[str, tuple[DynamicIdentityScope, ...]]:
        """Load one fresh snapshot view and resolve several identities for one read operation."""
        identities = tuple(dict.fromkeys(identity_types))
        if not identities:
            return {}
        snapshot = await self._get_snapshot(cycle_ref)
        person = PerformanceAuthorizationSnapshotPerson
        assignment = PerformanceDynamicIdentityAssignment
        people_query = select(person).where(person.snapshot_id == snapshot.id)
        assignment_query = select(assignment).where(assignment.snapshot_id == snapshot.id)
        if target_employee_no is not None:
            if DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER in identities:
                links = select(person.employee_no, person.direct_supervisor_employee_no).where(person.snapshot_id == snapshot.id)
                chain = links.where(person.employee_no == target_employee_no).cte(recursive=True)
                chain = chain.union(links.join(chain, person.employee_no == chain.c.direct_supervisor_employee_no))
                people_query = people_query.join(chain, person.employee_no == chain.c.employee_no)
            else:
                people_query = people_query.where(person.employee_no == target_employee_no)
            assignment_query = assignment_query.where(
                assignment.actor_type == actor_type, assignment.actor_ref == (_normalized_reference(actor_ref) or ""),
                assignment.identity_type.in_(identities), assignment.target_type == DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE,
                assignment.target_ref == target_employee_no,
            )
        people = (await self.db.execute(people_query)).scalars().all()
        assignments = (await self.db.execute(assignment_query)).scalars().all()
        converted_people = tuple(
                SnapshotPersonState(
                    employee_no=person.employee_no,
                    display_name=person.display_name,
                    source_roster_id=person.source_roster_id,
                    bu=person.bu,
                    **{key: getattr(person, key) for key in ORGANIZATION_FIELDS},
                    organization_ref=getattr(person, "organization_ref", None) or organization_path(person),
                    direct_supervisor_employee_no=person.direct_supervisor_employee_no,
                    direct_supervisor_source_value=person.direct_supervisor_source_value,
                    hrbp_employee_no=person.hrbp_employee_no,
                    hrbp_source_value=person.hrbp_source_value,
                    employee_type=person.employee_type,
                    employment_status=person.employment_status,
                    job_family=person.job_family,
                    job_category=person.job_category,
                    standard_position=person.standard_position,
                    position_level=person.position_level,
                    hire_date=person.hire_date,
                    departure_date=person.departure_date,
                )
                for person in people
        )
        converted_assignments = tuple(
                DynamicIdentityInput(
                    actor_type=assignment.actor_type,
                    actor_ref=assignment.actor_ref,
                    identity_type=assignment.identity_type,
                    target_type=assignment.target_type,
                    target_ref=assignment.target_ref,
                    source_type=assignment.source_type,
                    assigned_by_type=assignment.assigned_by_type,
                    assigned_by_ref=assignment.assigned_by_ref,
                    is_active=assignment.is_active,
                )
                for assignment in assignments
        )
        scopes = {
            identity: resolve_identity_scopes(
                converted_people, converted_assignments,
                actor_type=actor_type, actor_ref=actor_ref, identity_type=identity, target_employee_no=target_employee_no,
            )
            for identity in identities
        }
        if DYNAMIC_IDENTITY_TYPE_HRBP in scopes and actor_type == DYNAMIC_ASSIGNMENT_ACTOR_TYPE_EMPLOYEE:
            from app.performance.hrbp_scope_service import load_cycle_hrbp_scopes, matching_hrbp_employee_nos

            configured = await load_cycle_hrbp_scopes(self.db, cycle_ref, actor_ref)
            members = converted_people if hrbp_members is None else hrbp_members
            scopes[DYNAMIC_IDENTITY_TYPE_HRBP] = tuple(
                DynamicIdentityScope(DYNAMIC_IDENTITY_TYPE_HRBP, DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE, member.employee_no)
                for member in members if (target_employee_no is None or member.employee_no == target_employee_no)
                and matching_hrbp_employee_nos(member, configured)
            )
        return scopes

    async def _get_snapshot(
        self,
        cycle_ref: str,
        *,
        for_update: bool = False,
    ) -> PerformanceAuthorizationSnapshot:
        statement = select(PerformanceAuthorizationSnapshot).where(
            PerformanceAuthorizationSnapshot.cycle_ref == cycle_ref
        )
        if for_update:
            statement = statement.with_for_update()
        snapshot = (
            await self.db.execute(statement)
        ).scalar_one_or_none()
        if snapshot is None:
            raise ValueError(f"未找到周期授权快照：{cycle_ref}")
        return snapshot

    def _append_audit_event(
        self,
        *,
        event_type: str,
        actor_type: str,
        actor_ref: str,
        cycle_ref: str,
        employee_no: str | None = None,
        subject_type: str | None = None,
        subject_ref: str | None = None,
        before_state: dict | None = None,
        after_state: dict | None = None,
    ) -> None:
        self.db.add(
            PerformanceAuditEvent(
                event_type=event_type,
                cycle_ref=cycle_ref,
                employee_no=employee_no,
                actor_type=actor_type,
                actor_ref=actor_ref,
                subject_type=subject_type,
                subject_ref=subject_ref,
                before_state=before_state or {},
                after_state=after_state or {},
            )
        )
