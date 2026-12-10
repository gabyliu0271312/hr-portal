from io import BytesIO
import re
from xml.parsers.expat import ParserCreate
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, _ECD_ENTRIES_TOTAL, _ECD_SIZE, _EndRecData

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
_MAX_SHEET_ROW = 10000
_HEADERS = (
    "项目名称_简体中文*", "项目名称_英文*", "项目角色", "姓名", "工号*", "邮箱*", "用户 ID*",
    "项目角色", "姓名", "工号*", "邮箱*", "用户 ID*",
)
_GROUPS = ("业务项目", None, "项目成员", None, None, None, None, "直属项目上级", None, None, None, None)
_INSTRUCTIONS = (
    "填写须知：\n"
    "1. 请勿修改表格各列结构，并从第 4 行开始填写。\n"
    "2. 业务项目名称可填写简体中文或英语，请至少填写 1 种语言名称。\n"
    "3. 项目成员和直属项目上级：各有 3 个标记「*」的字段，各任选 1 列填写即可。例如：填写「项目成员工号」和 「直属项目上级工号」。\n"
    "4. 每行可为项目成员和直属项目上级各填写 1 个项目角色。项目名称和角色仅用于展示、筛选和导出，不参与绩效任务派发。\n"
    "5. 同一成员在一个周期内只能有 1 个直属项目上级。若文件内或与已保存的关系冲突，将整批拒绝导入并提示行号。"
)
_EXPORT_COLUMNS = (
    ("项目名称_简体中文", "project_name_zh"), ("项目名称_英文", "project_name_en"),
    ("成员姓名", "member_name"), ("成员工号", "member_employee_no"), ("成员角色", "member_role"),
    ("项目上级姓名", "manager_name"), ("项目上级工号", "manager_employee_no"), ("项目上级角色", "manager_role"),
)
_ALLOWED_PART = re.compile(
    r"\[Content_Types\]\.xml|_rels/\.rels|docProps/(?:app|core|custom)\.xml|"
    r"xl/(?:workbook|styles|sharedStrings)\.xml|xl/_rels/workbook\.xml\.rels|"
    r"xl/theme/theme[0-9]+\.xml|xl/worksheets/sheet[0-9]+\.xml"
)
_CELL_REFERENCE = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")


class ReviewRelationWorkbookError(ValueError):
    pass


def _save(workbook):
    with BytesIO() as output:
        workbook.save(output)
        return output.getvalue()


def build_template():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append((_INSTRUCTIONS,))
    sheet.append(_GROUPS)
    sheet.append(_HEADERS)
    for merge in ("A1:L1", "A2:B2", "C2:G2", "H2:L2"):
        sheet.merge_cells(merge)
    sheet.row_dimensions[1].height = 85
    sheet["A1"].font = Font(name="宋体-简", size=10, color="FF000000")
    sheet["A1"].alignment = Alignment(vertical="center", wrap_text=True)
    for row in sheet.iter_rows(min_row=2, max_row=3):
        for cell in row:
            cell.font = Font(name="宋体-简", size=10.5, color="FF000000")
            cell.fill = PatternFill("solid", fgColor="FFE1EAFF")
            cell.alignment = Alignment(horizontal="center")
    for index in range(1, 13):
        column = sheet.column_dimensions[get_column_letter(index)]
        column.width = 20 if index <= 2 else 13
        column.number_format = "@"
    return _save(workbook)


def build_export(items):
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Sheet1")
    if items:
        from openpyxl.cell import WriteOnlyCell

        sheet.append([heading for heading, _ in _EXPORT_COLUMNS])
        for item in items:
            cells = []
            for _, key in _EXPORT_COLUMNS:
                cell = WriteOnlyCell(sheet, value=item[key])
                if item[key] is not None:
                    cell.data_type = "s"
                    cell.number_format = "@"
                cells.append(cell)
            sheet.append(cells)
    return _save(workbook)


def _validate_xml(source):
    parser = ParserCreate(namespace_separator=" ")
    stack = []
    row = column = 0
    validation_list = False
    literal = None

    def start_element(name, attrs):
        nonlocal row, column, validation_list, literal
        tag = name.rsplit(" ", 1)[-1]
        is_sheet = bool(stack and stack[0] == "worksheet")
        if len(stack) >= 48:
            raise ReviewRelationWorkbookError("Excel 文件结构过于复杂")
        if tag in {"externalReferences", "externalReference", "externalLink", "definedName"} or (
            tag == "Relationship" and attrs.get("TargetMode", "").lower() == "external"
        ):
            raise ReviewRelationWorkbookError("Excel 文件不能包含外部链接或命名引用")
        if tag == "dataValidation":
            validation_list = is_sheet and attrs.get("type") == "list"
        if tag in {"f", "formula", "formula1", "formula2"}:
            if tag == "formula1" and validation_list and stack[-1] == "dataValidation":
                literal = ""
            else:
                location = f"第 {row} 行" if is_sheet and "row" in stack else "Excel 文件"
                raise ReviewRelationWorkbookError(f"{location}不能包含公式，请粘贴为文本值")
        if is_sheet and tag == "row":
            number = int(attrs.get("r", row + 1))
            if number <= row or number > _MAX_SHEET_ROW or stack[-1] != "sheetData":
                raise ReviewRelationWorkbookError(f"第 {number} 行：Excel 行号超出范围或顺序错误")
            row, column = number, 0
        if is_sheet and tag == "c":
            ref = _CELL_REFERENCE.fullmatch(attrs.get("r", ""))
            next_column = 0
            if ref and int(ref[2]) == row:
                for letter in ref[1]:
                    next_column = next_column * 26 + ord(letter) - ord("A") + 1
            if not column < next_column <= 16384 or stack[-1] != "row":
                raise ReviewRelationWorkbookError(f"第 {row} 行：Excel 单元格位置或顺序无效")
            column = next_column
        if is_sheet and stack and stack[-1] == "c" and tag in {"v", "is"} and column > 12:
            raise ReviewRelationWorkbookError(f"第 {row} 行：模板仅允许 12 列")
        stack.append(tag)

    def character_data(value):
        nonlocal literal
        if literal is not None:
            literal += value
            if len(literal) > 255:
                raise ReviewRelationWorkbookError("Excel 文件不能包含下拉公式")

    def end_element(_):
        nonlocal literal, validation_list
        tag = stack.pop()
        if tag == "formula1" and literal is not None:
            if not re.fullmatch(r'"[^"\r\n]*"', literal):
                raise ReviewRelationWorkbookError("Excel 文件不能包含下拉公式")
            literal = None
        elif tag == "dataValidation":
            validation_list = False

    def reject_doctype(*_):
        raise ReviewRelationWorkbookError("Excel 文件不能包含 DTD")

    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.CharacterDataHandler = character_data
    parser.StartDoctypeDeclHandler = reject_doctype
    while chunk := source.read(64 * 1024):
        parser.Parse(chunk, False)
    parser.Parse(b"", True)


def _validate_zip(content):
    directory = _EndRecData(content)
    if not directory or directory[_ECD_ENTRIES_TOTAL] > 64 or directory[_ECD_SIZE] > 64 * 1024:
        raise ReviewRelationWorkbookError("文件内容与 .xlsx 格式不符或包含过多内部条目")
    with ZipFile(content) as archive:
        entries = archive.infolist()
        if (
            len(entries) > 64 or sum(entry.file_size for entry in entries) > 12 * 1024 * 1024
            or len({entry.filename.casefold() for entry in entries}) != len(entries)
        ):
            raise ReviewRelationWorkbookError("Excel 文件解压后过大或包含重复文件")
        for entry in entries:
            if (
                entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or entry.flag_bits & 1
                or not _ALLOWED_PART.fullmatch(entry.filename)
            ):
                raise ReviewRelationWorkbookError("Excel 文件包含不支持的内部内容、嵌入对象或外部链接")
            with archive.open(entry) as source:
                _validate_xml(source)


def _read_rows(data):
    with BytesIO(data) as content:
        _validate_zip(content)
        workbook = load_workbook(content, read_only=True, data_only=False, keep_links=False)
        try:
            if len(workbook.sheetnames) != 1 or len(workbook.worksheets) != 1:
                raise ReviewRelationWorkbookError("请使用只含一张工作表的导入模板")
            rows = workbook.worksheets[0].iter_rows(max_col=12, max_row=_MAX_SHEET_ROW)
            instructions = next(rows, ())
            if not instructions or not isinstance(instructions[0].value, str) or not instructions[0].value.startswith("填写须知：") or any(cell.value is not None for cell in instructions[1:]):
                raise ReviewRelationWorkbookError("第 1 行：请保留模板填写须知")
            for number, expected in ((2, _GROUPS), (3, _HEADERS)):
                if tuple(cell.value for cell in next(rows, ())) != expected:
                    raise ReviewRelationWorkbookError(f"第 {number} 行：请保留模板的 12 列表头")
            result = []
            for number, cells in enumerate(rows, 4):
                values = [cell.value for cell in cells]
                if all(value is None or value == "" for value in values):
                    continue
                normalized = []
                for col, (cell, value) in enumerate(zip(cells, values), 1):
                    if value is None or value == "":
                        normalized.append("")
                        continue
                    limit = 256 if col in (1, 2) else 64 if col in (5, 7, 10, 12) else 128
                    if cell.data_type not in {"s", "inlineStr"} or not isinstance(value, str) or len(value.strip()) > limit:
                        letter = get_column_letter(col)
                        raise ReviewRelationWorkbookError(f"第 {number} 行：{letter} 列须为不超过 {limit} 字符的文本，工号请保留前导零")
                    normalized.append(value.strip())
                if any(normalized):
                    result.append((number, normalized))
                if len(result) > MAX_ROWS:
                    raise ReviewRelationWorkbookError(f"第 {number} 行：最多可导入 {MAX_ROWS} 行评估关系")
            return result
        finally:
            workbook.close()


def parse_upload(data, filename):
    if not filename.lower().endswith(".xlsx"):
        raise ReviewRelationWorkbookError("请上传 .xlsx 格式的 Excel 文件")
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise ReviewRelationWorkbookError("Excel 文件为空或超过 5 MB")
    try:
        rows = _read_rows(data)
    except ReviewRelationWorkbookError:
        raise
    except Exception as exc:
        raise ReviewRelationWorkbookError("无法读取 Excel 文件，请使用导入模板并确认文件格式") from exc
    if not rows:
        raise ReviewRelationWorkbookError("Excel 文件中没有可导入的评估关系，请从第 4 行填写")
    return rows
