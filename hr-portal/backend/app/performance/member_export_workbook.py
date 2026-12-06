import re
from io import BytesIO

from openpyxl import Workbook

_INVALID_XML_CHARACTERS = re.compile(
    r"[^\x09\x0A\x0D\x20-퟿-�\U00010000-\U0010FFFF]"
)
_MAX_CELL_TEXT = 32_767

_PERSON = (
    "被评估人基本信息",
    (
        "被评估人姓名",
        "被评估人工号",
        "被评估人邮箱",
        "被评估人飞书用户 ID",
        "部门",
        "雇员类型",
        "序列",
        "子序列",
        "职级",
        "入职日期",
        "当前雇佣状态",
        "离职日期",
        "直属上级姓名",
        "直属上级用户 ID",
        "直属上级工号",
        "直属上级邮箱",
        "HRBP",
        "所属项目",
        "评估模板",
    ),
)
_ASSESSMENT_STAGE = (
    "环节基本信息",
    (
        "环节状态",
        "首次提交时间",
        "最近提交时间",
        "最近提交人姓名",
        "最近提交人用户 ID",
        "最近提交人工号",
        "最近提交人邮箱",
    ),
)
_QUESTIONS = (
    ("价值贡献", ("价值贡献", "做得好的", "待改进的")),
    ("投入度", ("投入度", "投入度评语")),
    ("价值观", ("价值观", "价值观评语")),
)
_CHANGE_STAGES = ("上级评估", "绩效校准", "结果复议处理")
_CHANGE_OVERVIEW = (
    "变更操作信息",
    tuple(
        f"{stage}{field}"
        for stage in _CHANGE_STAGES
        for field in (
            "最近提交人姓名",
            "最近提交人用户 ID",
            "最近提交人工号",
            "最近提交人邮箱",
            "最近提交时间",
        )
    ),
)
_CHANGE_DETAIL = (
    "变更操作信息",
    (
        "变更操作人姓名",
        "变更操作人用户 ID",
        "变更操作人工号",
        "变更操作人邮箱",
        "变更操作环节",
        "变更操作时间",
    ),
)


def _question_groups(suffixes):
    return tuple(
        (group, tuple(f"{field}（{suffix}）" for field in fields for suffix in suffixes))
        for group, fields in _QUESTIONS
    )


_ASSESSMENT_SHEETS = (
    ("summary", "填写工作总结", (("工作总结", ("重点工作",)),)),
    ("self", "自评", _QUESTIONS),
    ("manager", "上级评估", _QUESTIONS),
    ("communication", "结果沟通", (("绩效结果反馈", ("最终反馈",)),)),
)
_CHANGE_SHEETS = (
    ("overview", "绩效结果变更总览", (_CHANGE_OVERVIEW, *_question_groups(_CHANGE_STAGES))),
    ("detail", "绩效结果变更明细", (_CHANGE_DETAIL, *_question_groups(("原", "新")))),
)


def _write_row(sheet, row, values):
    for column, value in enumerate(values, 1):
        cell = sheet.cell(row, column)
        if isinstance(value, str):
            value = _INVALID_XML_CHARACTERS.sub("", value)[:_MAX_CELL_TEXT]
            if len(value) > _MAX_CELL_TEXT // 2 and not value.isascii():
                value = value.encode("utf-16-le")[: 2 * _MAX_CELL_TEXT].decode(
                    "utf-16-le", errors="ignore"
                )
            cell.value = value
            cell.data_type = "s"
        else:
            cell.value = value


def _write_grouped_sheet(sheet, groups, rows):
    headers = []
    for title, fields in groups:
        first = len(headers) + 1
        headers.extend(fields)
        sheet.cell(1, first, title)
        if len(fields) > 1:
            sheet.merge_cells(start_row=1, start_column=first, end_row=1, end_column=len(headers))
    _write_row(sheet, 2, headers)
    for row, values in enumerate(rows, 3):
        _write_row(sheet, row, values)


def build_member_export_workbook(kind: str, data: dict) -> bytes:
    workbook = Workbook()
    if kind == "members":
        sheet = workbook.active
        sheet.title = "Sheet1"
        _write_row(sheet, 1, data["headers"])
        for row, values in enumerate(data["rows"], 2):
            _write_row(sheet, row, values)
    elif kind == "assessment":
        workbook.remove(workbook.active)
        for key, title, groups in _ASSESSMENT_SHEETS:
            _write_grouped_sheet(
                workbook.create_sheet(title), (_PERSON, _ASSESSMENT_STAGE, *groups), data.get(key, ())
            )
    elif kind == "changes":
        workbook.remove(workbook.active)
        for key, title, groups in _CHANGE_SHEETS:
            _write_grouped_sheet(workbook.create_sheet(title), (_PERSON, *groups), data.get(key, ()))
    else:
        raise ValueError(f"Unknown member export kind: {kind}")

    with BytesIO() as output:
        workbook.save(output)
        return output.getvalue()
