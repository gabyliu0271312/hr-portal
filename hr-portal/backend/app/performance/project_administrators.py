from sqlalchemy import select

from app.performance.models import PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson


class ProjectValidationError(ValueError):
    pass


def admin_fields(project):
    return {key: list(getattr(project, key, None) or []) for key in (
        "administrator_employee_nos", "administrators", "unresolved_administrators",
    )}


def is_project_administrator(project, employee_no):
    return bool(employee_no and employee_no in (getattr(project, "administrator_employee_nos", None) or []))


async def confirmed_project_administrator(db, project, employee_no, *, cycle_identity_verified=False):
    if not is_project_administrator(project, employee_no):
        return False
    if cycle_identity_verified:
        return True
    from app.performance.subject_visibility_service import read_subject_reference

    person = PerformanceAuthorizationSnapshotPerson
    async def lookup():
        return await db.scalar(select(person.id).join(
            PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshot.id == person.snapshot_id,
        ).where(PerformanceAuthorizationSnapshot.cycle_ref == project.cycle_ref,
                person.employee_no == employee_no).limit(1)) is not None
    return await read_subject_reference(db, ("admin_snapshot_member", project.cycle_ref, employee_no), lookup)


def administrator_strings(value, *, legacy=False):
    if not isinstance(value, list) or len(value) > 50 or any(not isinstance(item, str) or len(item) > 128 for item in value):
        raise ProjectValidationError("项目管理员名单必须为最多 50 项的字符串列表")
    if not legacy and any(not item.strip() for item in value):
        raise ProjectValidationError("项目管理员工号或待确认项不能为空")
    return list(dict.fromkeys(item.strip() for item in value if item.strip()))


async def resolve_admin_fields(db, cycle_ref, payload, *, source=None, copying=False):
    current = admin_fields(source)
    pending = current["unresolved_administrators"]
    if "unresolved_administrators" in payload:
        retained = administrator_strings(payload["unresolved_administrators"])
        if not set(retained).issubset(pending):
            raise ProjectValidationError("只能保留或移除已有待确认管理员")
        pending = retained
    legacy = "administrators" in payload
    explicit = "administrator_employee_nos" in payload
    if legacy and explicit:
        raise ProjectValidationError("不能同时提交管理员工号和旧姓名名单")
    if not (copying or explicit or legacy):
        return {**current, "unresolved_administrators": pending}
    key = "administrators" if legacy else "administrator_employee_nos"
    values = administrator_strings(payload.get(key, current[key]), legacy=legacy)
    person = PerformanceAuthorizationSnapshotPerson
    matches = {}
    if values:
        column = person.display_name if legacy else person.employee_no
        snapshot_id = await db.scalar(select(PerformanceAuthorizationSnapshot.id).where(
            PerformanceAuthorizationSnapshot.cycle_ref == cycle_ref,
        ).with_for_update(read=True))
        rows = (await db.execute(select(person.employee_no, person.display_name).where(
            person.snapshot_id == snapshot_id, column.in_(values),
        ))).all() if snapshot_id is not None else []
        for number, name in rows:
            matches.setdefault(name if legacy else number, []).append((number, name))
    numbers, names = [], []
    pending = list(pending)
    for value in values:
        if legacy and value in current["unresolved_administrators"]:
            continue
        candidates = matches.get(value, [])
        if len(candidates) == 1:
            number, name = candidates[0]
            if copying and legacy and cycle_ref != source.cycle_ref and value in current["administrators"]:
                source_numbers = {no for no, label in zip(current["administrator_employee_nos"], current["administrators"]) if label == value}
                if source_numbers != {number}:
                    raise ProjectValidationError("跨周期复制不能按旧姓名替换管理员，请明确选择目标周期工号")
            numbers.append(number)
            names.append(name)
        elif legacy:
            if value not in pending:
                pending.append(value)
        else:
            raise ProjectValidationError(f"管理员工号 {value} 未在目标周期人员快照中唯一匹配")
    if len(pending) > 50:
        raise ProjectValidationError("待确认管理员超过 50 项，请先处理历史名单")
    return {"administrator_employee_nos": numbers, "administrators": names, "unresolved_administrators": pending}
