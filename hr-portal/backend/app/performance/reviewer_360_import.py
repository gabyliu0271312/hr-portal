from contextlib import closing
from io import BytesIO, StringIO
from struct import unpack_from
from xml.parsers.expat import ParserCreate
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, _ECD_ENTRIES_TOTAL, _ECD_SIZE, _EndRecData

from openpyxl import Workbook, load_workbook

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_INVITE_ROWS = 5000
_HEADERS = ("被评估人工号", "360°评估人工号")
_FIELDS = ("target_employee_no", "reviewer_employee_no")
_MAX_XLSX_BYTES = 64 * 1024 * 1024
_MAX_XLSX_ENTRIES = 256
_MAX_XLSX_DIRECTORY_BYTES = 256 * 1024


class DefaultInviteImportError(ValueError):
    pass


def _normalize_rows(numbered_rows):
    seen = set()
    for number, row in numbered_rows:
        if not isinstance(row, dict) or row.keys() != set(_FIELDS):
            raise DefaultInviteImportError(f"第 {number} 行必须包含被评估人工号和 360°评估人工号")
        pair = {}
        for key, label in zip(_FIELDS, _HEADERS):
            value = row[key]
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= 64:
                raise DefaultInviteImportError(
                    f"第 {number} 行：{label}须为 1–64 个字符的文本；请以文本格式重新输入工号，以保留前导零"
                )
            pair[key] = value.strip()
        target, reviewer = pair.values()
        if target == reviewer:
            raise DefaultInviteImportError(f"第 {number} 行：被评估人与 360°评估人不能为同一人")
        if (target, reviewer) in seen:
            raise DefaultInviteImportError(f"第 {number} 行：重复的邀请关系")
        seen.add((target, reviewer))
        yield number, pair


def normalize_default_invite_rows(raw) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > MAX_INVITE_ROWS:
        raise DefaultInviteImportError(f"默认邀请名单必须为不超过 {MAX_INVITE_ROWS} 行的列表")
    return [pair for _, pair in _normalize_rows(enumerate(raw, 1))]


def build_default_invite_template() -> bytes:
    with BytesIO() as output:
        workbook = Workbook()
        try:
            sheet = workbook.active
            sheet.title = "360°默认邀请"
            sheet.append(_HEADERS)
            for column in ("A", "B"):
                sheet.column_dimensions[column].number_format = "@"
            workbook.save(output)
            return output.getvalue()
        finally:
            workbook.close()


def _validate_xlsx_part(source):
    parser = ParserCreate(namespace_separator=" ")
    row = column = 0
    is_sheet = False
    depth = 0

    def reject_doctype(*_):
        raise DefaultInviteImportError("Excel 文件不能包含 DTD")

    def start_element(name, attributes):
        nonlocal depth, is_sheet, row, column
        depth += 1
        if depth > 64:
            raise DefaultInviteImportError("Excel 文件结构过于复杂")
        tag = name.rsplit(" ", 1)[-1]
        if depth == 1:
            is_sheet = tag == "worksheet"
        if tag in {"f", "formula", "formula1", "formula2"}:
            location = f"第 {row} 行" if is_sheet and row else "Excel 文件"
            raise DefaultInviteImportError(f"{location}不能包含公式，请粘贴为文本值")
        if tag in {"externalReference", "externalLink"} or (
            tag == "Relationship" and attributes.get("TargetMode", "").lower() == "external"
        ):
            raise DefaultInviteImportError("Excel 文件不能包含外部链接")
        if is_sheet and tag == "row":
            number = int(attributes.get("r", row + 1))
            if number > MAX_INVITE_ROWS + 1:
                raise DefaultInviteImportError(f"最多可导入 {MAX_INVITE_ROWS} 行邀请关系")
            if number <= row:
                raise DefaultInviteImportError("Excel 行号重复或顺序错误")
            row, column = number, 0
        elif is_sheet and tag == "c":
            ref = attributes.get("r")
            if ref == f"B{row}":
                next_column = 2
            elif ref == f"A{row}":
                next_column = 1
            elif ref is None:
                next_column = column + 1
            else:
                next_column = 0
            if not column < next_column <= 2:
                raise DefaultInviteImportError(f"第 {row} 行：模板仅允许两列工号")
            column = next_column

    def end_element(_):
        nonlocal depth
        depth -= 1

    parser.StartDoctypeDeclHandler = reject_doctype
    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    while chunk := source.read(64 * 1024):
        parser.Parse(chunk, False)
    parser.Parse(b"", True)


def _read_xlsx(data):
    with BytesIO(data) as content:
        end_record = _EndRecData(content)
        if not end_record:
            raise DefaultInviteImportError("文件内容与 .xlsx 格式不符")
        if (
            end_record[_ECD_ENTRIES_TOTAL] > _MAX_XLSX_ENTRIES
            or end_record[_ECD_SIZE] > _MAX_XLSX_DIRECTORY_BYTES
        ):
            raise DefaultInviteImportError("Excel 文件包含过多内部条目")
        with ZipFile(content) as archive:
            entries = archive.infolist()
            if (
                len(entries) > _MAX_XLSX_ENTRIES
                or sum(entry.file_size for entry in entries) > _MAX_XLSX_BYTES
                or len({entry.filename.casefold() for entry in entries}) != len(entries)
            ):
                raise DefaultInviteImportError("Excel 文件解压后过大或包含重复文件")
            for entry in entries:
                if entry.is_dir():
                    continue
                if (
                    entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or entry.flag_bits & 1
                    or not entry.filename.endswith((".xml", ".rels"))
                ):
                    raise DefaultInviteImportError("Excel 文件不能包含加密内容或嵌入对象")
                with archive.open(entry) as source:
                    _validate_xlsx_part(source)
        content.seek(0)
        workbook = load_workbook(content, read_only=True, data_only=False, keep_links=False)
        try:
            if len(workbook.sheetnames) != 1 or len(workbook.worksheets) != 1:
                raise DefaultInviteImportError("请使用只含一张工作表的导入模板")
            sheet = workbook.worksheets[0]
            for number, cells in enumerate(sheet.iter_rows(max_col=2, max_row=MAX_INVITE_ROWS + 1), 1):
                if any(cell.data_type == "e" for cell in cells):
                    raise DefaultInviteImportError(f"第 {number} 行：工号不能是 Excel 错误值")
                yield tuple(cell.value for cell in cells)
        finally:
            workbook.close()


def _ole_workbook_stream(data, log):
    from xlrd.compdoc import EOCSID, CompDoc

    class CheckedCompDoc(CompDoc):
        def _get_stream(self, *args, **kwargs):
            stream = super()._get_stream(*args, **kwargs)
            if kwargs.get("name") != "directory":
                return stream
            if not 128 <= len(stream) <= 128 * 4096 or len(stream) % 128:
                raise DefaultInviteImportError("Excel 文件的复合文档目录无效")
            seen = {0}
            pending = [unpack_from("<i", stream, 76)[0]]
            while pending:
                index = pending.pop()
                if index < 0:
                    continue
                if index in seen or index >= len(stream) // 128:
                    raise DefaultInviteImportError("Excel 文件的复合文档目录无效")
                seen.add(index)
                offset = index * 128
                left, right, child = unpack_from("<iii", stream, offset + 68)
                pending.extend((left, right))
                if stream[offset + 66] == 1:
                    pending.append(child)
            return stream

    if unpack_from("<HH", data, 30) not in ((9, 6), (12, 6)):
        raise DefaultInviteImportError("Excel 文件的复合文档扇区无效")
    document = CheckedCompDoc(data, logfile=log)
    if document.min_size_std_stream != 4096:
        raise DefaultInviteImportError("Excel 文件的复合文档扇区无效")
    for name in ("Workbook", "Book"):
        entry = document._dir_search([name])
        if entry is None:
            continue
        if not entry.tot_size:
            break
        if entry.tot_size < document.min_size_std_stream:
            sector = entry.first_SID
            available = len(document.SSCS) // document.short_sec_size
            for _ in range((entry.tot_size + document.short_sec_size - 1) // document.short_sec_size):
                if not 0 <= sector < min(available, len(document.SSAT)):
                    raise DefaultInviteImportError("Excel 文件的工作簿扇区无效")
                sector = document.SSAT[sector]
            if sector != EOCSID:
                raise DefaultInviteImportError("Excel 文件的工作簿扇区无效")
        return document.locate_named_stream(name)
    raise DefaultInviteImportError("Excel 文件找不到工作簿")


def _read_xls(data):
    import xlrd
    from xlrd import biffh
    from xlrd.compdoc import SIGNATURE

    with StringIO() as log:
        if data.startswith(SIGNATURE):
            stream, position, length = _ole_workbook_stream(data, log)
        else:
            stream, position, length = data, 0, len(data)
        if unpack_from("<H", stream, position)[0] not in biffh.bofcodes:
            raise DefaultInviteImportError("文件内容与 .xls 格式不符")
        biff8 = unpack_from("<H", stream, position + 4)[0] == 0x0600
        end = position + length
        raw_workbook = memoryview(stream)[position:end]
        while position + 4 <= end:
            record, size = unpack_from("<HH", stream, position)
            position += 4
            if position + size > end:
                raise DefaultInviteImportError("Excel 文件记录不完整")
            if record in biffh.XL_FORMULA_OPCODES:
                row = unpack_from("<H", stream, position)[0] + 1
                raise DefaultInviteImportError(f"第 {row} 行：不能包含公式，请粘贴为文本值")
            if (
                record in (biffh.XL_HLINK, biffh.XL_EXTERNNAME)
                or (record == biffh.XL_EXTERNSHEET and not biff8)
                or (record == biffh.XL_SUPBOOK and stream[position + 2:position + size] != b"\x01\x04")
            ):
                raise DefaultInviteImportError("Excel 文件不能包含外部链接")
            if biffh.is_cell_opcode(record) or record in (
                biffh.XL_INTEGER, biffh.XL_NUMBER_B2, biffh.XL_LABEL_B2, biffh.XL_BOOLERR_B2,
            ):
                row, column = unpack_from("<HH", stream, position)
                if record == biffh.XL_MULRK:
                    column = unpack_from("<H", stream, position + size - 2)[0]
                if row > MAX_INVITE_ROWS:
                    raise DefaultInviteImportError(f"最多可导入 {MAX_INVITE_ROWS} 行邀请关系")
                if column > 1:
                    raise DefaultInviteImportError(f"第 {row + 1} 行：模板仅允许两列工号")
            position += size
        workbook = xlrd.open_workbook(
            file_contents=bytes(raw_workbook), logfile=log, on_demand=True, ragged_rows=True,
        )
        try:
            if workbook.nsheets != 1:
                raise DefaultInviteImportError("请使用只含一张工作表的导入模板")
            sheet = workbook.sheet_by_index(0)
            for row in range(sheet.nrows):
                values = sheet.row_values(row)
                yield tuple(values[index] if index < len(values) else None for index in range(2))
        finally:
            workbook.release_resources()


def parse_default_invite_file(data, filename):
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if suffix not in ("xlsx", "xls"):
        raise DefaultInviteImportError("请上传 .xls 或 .xlsx 格式的 Excel 文件")
    if not data:
        raise DefaultInviteImportError("Excel 文件为空")
    try:
        rows = _read_xlsx(data) if suffix == "xlsx" else _read_xls(data)
        with closing(rows):
            if next(rows, None) != _HEADERS:
                raise DefaultInviteImportError(f"第 1 行表头应为：{'、'.join(_HEADERS)}")
            items = list(_normalize_rows(
                (number, dict(zip(_FIELDS, values)))
                for number, values in enumerate(rows, 2)
                if any(value is not None and value != "" for value in values)
            ))
    except (DefaultInviteImportError, ImportError):
        raise
    except Exception as exc:
        raise DefaultInviteImportError("无法读取 Excel 文件，请使用导入模板并确认文件格式") from exc
    if not items:
        raise DefaultInviteImportError("Excel 文件中没有可导入的邀请关系")
    return items
