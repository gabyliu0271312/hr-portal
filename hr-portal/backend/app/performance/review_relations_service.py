import json

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from app.performance.authorization_service import AuditEventInput, PerformanceAuditService
from app.performance.cycle_service import PerformanceCycleService
from app.performance.member_identity_service import hydrate_avatar_bindings
from app.performance.models import (
    PerformanceAuditEvent,
    PerformanceAuthorizationSnapshot as Snapshot,
    PerformanceAuthorizationSnapshotPerson as Person,
    PerformanceCycle,
    PerformanceCycleProjectManager as Mapping,
    PerformanceCycleReviewRelationDetail as Detail,
    PerformanceIdentityLink,
)
from app.performance.review_relations_workbook import ReviewRelationWorkbookError
from app.performance.self_exclusion import excluded_employee_nos
from app.users.models import User

_IMPORT_EVENT = "PERFORMANCE_CYCLE_REVIEW_RELATIONS_IMPORTED"
_LOCKED_MESSAGE = "周期内有已启动项目，不能变更直属项目上级"


def _project_value(zh, en):
    return json.dumps([zh, en], ensure_ascii=False, separators=(",", ":"))


def _filtered(query, project, member, manager):
    if project:
        try:
            key = json.loads(project)
        except ValueError:
            key = None
        if isinstance(key, list) and len(key) == 2 and all(isinstance(name, str) for name in key):
            query = query.where(Detail.project_name_zh == key[0], Detail.project_name_en == key[1])
        else:
            query = query.where(or_(Detail.project_name_zh == project, Detail.project_name_en == project))
    if member:
        query = query.where(Mapping.target_employee_no == member)
    if manager:
        query = query.where(Mapping.manager_employee_no == manager)
    return query


def _item(row):
    return {
        "id": f"detail-{row.detail_id}" if row.detail_id is not None else f"mapping-{row.mapping_id}",
        "project_name_zh": row.project_name_zh or None,
        "project_name_en": row.project_name_en or None,
        "member_name": row.member_name or "",
        "member_employee_no": row.member_employee_no,
        "member_role": row.member_role,
        "manager_name": row.manager_name or "",
        "manager_employee_no": row.manager_employee_no,
        "manager_role": row.manager_role,
    }


class ReviewRelationService:
    def __init__(self, db, actor):
        self.db = db
        self.actor = actor
        self.cycles = PerformanceCycleService(db)

    async def can_import(self, cycle):
        return not await self.cycles.has_started_projects(cycle)

    @staticmethod
    def _rows(cycle):
        member, manager = aliased(Person), aliased(Person)
        return (
            select(
                Mapping.id.label("mapping_id"), Detail.id.label("detail_id"),
                Detail.project_name_zh, Detail.project_name_en,
                member.display_name.label("member_name"), Mapping.target_employee_no.label("member_employee_no"), Detail.member_role,
                manager.display_name.label("manager_name"), Mapping.manager_employee_no, Detail.manager_role,
            ).select_from(Mapping)
            .outerjoin(Detail, Detail.mapping_id == Mapping.id)
            .outerjoin(Snapshot, Snapshot.cycle_ref == Mapping.cycle_ref)
            .outerjoin(member, (member.snapshot_id == Snapshot.id) & (member.employee_no == Mapping.target_employee_no))
            .outerjoin(manager, (manager.snapshot_id == Snapshot.id) & (manager.employee_no == Mapping.manager_employee_no))
            .where(Mapping.cycle_ref == cycle.cycle_ref)
        )

    async def relations(self, cycle, project, member, manager, *, page=None, page_size=None):
        excluded = await excluded_employee_nos(self.db, self.actor, cycle.cycle_ref)
        base = self._rows(cycle).where(Mapping.target_employee_no.not_in(excluded))
        selected = _filtered(base, project, member, manager).order_by(Mapping.target_employee_no, Detail.id)
        if page is None:
            return [_item(row) for row in (await self.db.execute(selected)).all()]
        total = await self.db.scalar(select(func.count()).select_from(selected.order_by(None).subquery()))
        items = [_item(row) for row in (await self.db.execute(selected.offset((page - 1) * page_size).limit(page_size))).all()]
        await hydrate_avatar_bindings(self.db, (
            (item, item[f"{role}_employee_no"], f"{role}_") for item in items for role in ("member", "manager")
        ))
        return {"items": items, "total": total, "options": await self._options(base), "can_import": await self.can_import(cycle)}

    async def _options(self, base):
        available = base.subquery()
        projects = (await self.db.execute(
            select(available.c.project_name_zh, available.c.project_name_en)
            .where(available.c.detail_id.is_not(None)).distinct()
            .order_by(available.c.project_name_zh, available.c.project_name_en),
        )).all()
        options = {"projects": [
            {"value": _project_value(zh, en), "label": " / ".join(name for name in (zh, en) if name)}
            for zh, en in projects
        ]}
        for kind in ("member", "manager"):
            employee_no, name = available.c[f"{kind}_employee_no"], available.c[f"{kind}_name"]
            rows = (await self.db.execute(select(employee_no, name).distinct().order_by(name, employee_no))).all()
            options[f"{kind}s"] = [{"value": number, "label": f"{label} ({number})" if label else number} for number, label in rows]
        return options

    async def _identity_candidates(self, snapshot_id, rows):
        emails = {row[email] for _, row in rows for number, email in ((4, 5), (9, 10)) if not row[number] and row[email]}
        user_ids = {row[user_id] for _, row in rows for number, user_id in ((4, 6), (9, 11)) if not row[number] and row[user_id]}
        if not emails and not user_ids:
            return {}, {}
        link = aliased(PerformanceIdentityLink)
        reverse_link = aliased(PerformanceIdentityLink)
        matches = (await self.db.execute(
            select(User.id, User.email, User.feishu_user_id, Person.employee_no, Person.portal_user_id,
                   link.employee_no, reverse_link.portal_user_id)
            .outerjoin(link, (link.portal_user_id == User.id) & link.is_active.is_(True))
            .outerjoin(Person, (Person.snapshot_id == snapshot_id) & or_(
                Person.portal_user_id == User.id, Person.employee_no == link.employee_no,
            ))
            .outerjoin(reverse_link, (reverse_link.employee_no == Person.employee_no) & reverse_link.is_active.is_(True))
            .where(User.is_active.is_(True), or_(User.email.in_(emails), User.feishu_user_id.in_(user_ids))),
        )).all()
        email_matches, user_matches = {}, {}
        for uid, email, user_id, employee_no, bound_uid, linked_employee, reverse_uid in matches:
            eligible = (
                employee_no is not None and bound_uid in (None, uid)
                and linked_employee in (None, employee_no) and reverse_uid in (None, uid)
            )
            for source, supplied, indexes in ((email, emails, email_matches), (user_id, user_ids, user_matches)):
                if source in supplied:
                    indexes.setdefault(source, set()).add((uid, employee_no if eligible else None))
        return email_matches, user_matches

    @staticmethod
    def _resolve(person, people, identity, row_number, label):
        number, email, user_id = person
        if number:
            if number not in people:
                raise ReviewRelationWorkbookError(f"第 {row_number} 行：{label}工号不在本周期人员快照中")
            return number
        candidates = []
        for value, lookup in zip((email, user_id), identity):
            if not value:
                continue
            unique = lookup.get(value, set())
            if len(unique) != 1 or next(iter(unique))[1] is None:
                raise ReviewRelationWorkbookError(f"第 {row_number} 行：{label}身份无法唯一匹配本周期人员快照")
            candidates.append(next(iter(unique))[1])
        if not candidates or len(set(candidates)) != 1:
            raise ReviewRelationWorkbookError(f"第 {row_number} 行：请填写可唯一匹配本周期人员的{label}工号、邮箱或用户 ID")
        return candidates[0]

    async def import_rows(self, cycle, rows, *, actor, filename):
        locked = await self.db.scalar(select(PerformanceCycle).where(
            PerformanceCycle.id == cycle.id,
        ).with_for_update().execution_options(populate_existing=True))
        if locked is None:
            raise HTTPException(404, detail="绩效周期不存在")
        if not await self.can_import(locked):
            raise HTTPException(409, detail=_LOCKED_MESSAGE)
        cycle_ref = locked.cycle_ref
        excluded = await excluded_employee_nos(self.db, actor, cycle_ref)
        snapshot_id = await self.db.scalar(select(Snapshot.id).where(Snapshot.cycle_ref == cycle_ref))
        if snapshot_id is None:
            raise ReviewRelationWorkbookError(f"第 {rows[0][0]} 行：周期人员快照不存在")
        people = set(await self.db.scalars(select(Person.employee_no).where(Person.snapshot_id == snapshot_id)))
        identity = await self._identity_candidates(snapshot_id, rows)
        mappings = {row.target_employee_no: row for row in await self.db.scalars(
            select(Mapping).where(Mapping.cycle_ref == cycle_ref),
        )}
        managers = {}
        details = {}
        for number, values in rows:
            zh, en, member_role = values[:3]
            manager_role = values[7]
            if not (zh or en):
                raise ReviewRelationWorkbookError(f"第 {number} 行：请至少填写一种业务项目名称")
            member = self._resolve(values[4:7], people, identity, number, "项目成员")
            if member in excluded:
                raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
            manager = self._resolve(values[9:12], people, identity, number, "直属项目上级")
            if member == manager:
                raise ReviewRelationWorkbookError(f"第 {number} 行：项目成员和直属项目上级不能为同一人")
            if member in managers and manager != managers[member][0]:
                raise ReviewRelationWorkbookError(
                    f"第 {number} 行：该成员的直属项目上级与第 {managers[member][1]} 行不一致。未导入任何关系，请修正后重新上传。",
                )
            managers.setdefault(member, (manager, number))
            key = member, zh, en
            roles = member_role or None, manager_role or None
            if key in details and roles != details[key][0]:
                raise ReviewRelationWorkbookError(f"第 {number} 行：同一成员及业务项目的角色与第 {details[key][1]} 行不一致")
            details.setdefault(key, (roles, number))
        for member, (manager, number) in managers.items():
            if member in mappings and manager != mappings[member].manager_employee_no:
                raise ReviewRelationWorkbookError(f"第 {number} 行：该成员的直属项目上级与周期已保存的关系不一致。未导入任何关系。")
        for member, (manager, _) in managers.items():
            if member not in mappings:
                mappings[member] = Mapping(cycle_ref=cycle_ref, target_employee_no=member, manager_employee_no=manager)
                self.db.add(mappings[member])
        await self.db.flush()
        detail_rows = await self.db.scalars(select(Detail).where(Detail.mapping_id.in_([mappings[member].id for member in managers])))
        persisted = {(row.mapping_id, row.project_name_zh, row.project_name_en): row for row in detail_rows}
        for (member, zh, en), ((member_role, manager_role), _) in details.items():
            key = mappings[member].id, zh, en
            row = persisted.get(key)
            if row is None:
                self.db.add(Detail(mapping_id=key[0], project_name_zh=zh, project_name_en=en, member_role=member_role, manager_role=manager_role))
            elif (row.member_role, row.manager_role) != (member_role, manager_role):
                row.member_role, row.manager_role = member_role, manager_role
        actor_name = actor.display_name
        if actor.operator_user_id is not None:
            actor_name = await self.db.scalar(select(User.display_name).where(User.id == actor.operator_user_id)) or "管理员"
        imported_count = len(details)
        PerformanceAuditService(self.db).append_event(AuditEventInput(
            event_type=_IMPORT_EVENT, cycle_ref=cycle_ref, actor_type=actor.subject_type, actor_ref=str(actor.subject_id),
            after_state={"filename": filename, "imported_by": actor_name, "imported_count": imported_count, "result": "成功"},
        ))
        await self.db.commit()
        from app.performance.okr_provider import queue_okr_people
        queue_okr_people(set(managers) | {manager for manager, _ in managers.values()})
        return {"imported_count": imported_count}

    async def logs(self, cycle, page, page_size):
        criteria = PerformanceAuditEvent.cycle_ref == cycle.cycle_ref, PerformanceAuditEvent.event_type == _IMPORT_EVENT
        total = await self.db.scalar(select(func.count()).select_from(PerformanceAuditEvent).where(*criteria))
        events = await self.db.scalars(
            select(PerformanceAuditEvent).where(*criteria).order_by(PerformanceAuditEvent.event_at.desc(), PerformanceAuditEvent.id.desc())
            .offset((page - 1) * page_size).limit(page_size),
        )
        return {"items": [{
            "id": str(event.id), "filename": event.after_state["filename"], "imported_by": event.after_state["imported_by"],
            "imported_at": event.event_at.isoformat(), "result": event.after_state["result"],
        } for event in events], "total": total}
