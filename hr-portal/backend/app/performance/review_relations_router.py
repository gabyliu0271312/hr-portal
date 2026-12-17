from pathlib import PurePosixPath
import re
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from multipart.exceptions import MultipartParseError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.core.db import get_session
from app.performance.auth_context import PerformanceAccessContext, require_performance_permission
from app.performance.review_relations_service import ReviewRelationService
from app.performance.review_relations_workbook import (
    MAX_UPLOAD_BYTES, ReviewRelationWorkbookError, build_export, build_template, parse_upload,
)


class ReviewRelationRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                fields = "、".join(dict.fromkeys(str(error["loc"][-1]) for error in exc.errors()))
                raise HTTPException(422, detail=f"请求参数无效：{fields}") from exc

        return handle


_permission = require_performance_permission("performance.cycles.manage")
Actor = Annotated[PerformanceAccessContext, Depends(_permission)]
router = APIRouter(prefix="/{cycle_id}/review-relations", dependencies=[Depends(_permission)], route_class=ReviewRelationRoute)
Page = Annotated[int, Query(ge=1, le=2_147_483_647)]
PageSize = Annotated[int, Query(ge=1, le=100)]
Project = Annotated[str | None, Query(max_length=2048)]
Employee = Annotated[str | None, Query(max_length=64)]


async def _cycle_service(cycle_id: int, actor: Actor, db=Depends(get_session)):
    service = ReviewRelationService(db, actor)
    return service, await service.cycles.get_cycle(cycle_id)


CycleService = Annotated[tuple, Depends(_cycle_service)]


def _download(data, filename):
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}", "Cache-Control": "no-store"},
    )


@router.get("")
async def list_review_relations(cycle_service: CycleService, project: Project = None, member: Employee = None,
                                manager: Employee = None, page: Page = 1, page_size: PageSize = 20):
    service, cycle = cycle_service
    return await service.relations(cycle, project, member, manager, page=page, page_size=page_size)


@router.get("/export")
async def export_review_relations(cycle_service: CycleService, project: Project = None, member: Employee = None,
                                  manager: Employee = None):
    service, cycle = cycle_service
    items = await service.relations(cycle, project, member, manager)
    return _download(await run_in_threadpool(build_export, items), "直属项目上级评估关系.xlsx")


@router.get("/template")
async def download_review_relation_template(cycle_service: CycleService):
    return _download(await run_in_threadpool(build_template), "项目合作关系导入模板.xlsx")


@router.get("/logs")
async def list_review_relation_import_logs(cycle_service: CycleService, page: Page = 1, page_size: PageSize = 20):
    service, cycle = cycle_service
    return await service.logs(cycle, page, page_size)


async def _uploaded_file(request):
    if request.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise HTTPException(422, detail="请上传 .xlsx 格式的 Excel 文件")

    async def bounded_stream():
        read = 0
        async for chunk in request.stream():
            read += len(chunk)
            if read > MAX_UPLOAD_BYTES + 32 * 1024:
                raise MultiPartException("Excel 文件不能超过 5 MB")
            yield chunk

    parser = MultiPartParser(request.headers, bounded_stream(), max_files=1, max_fields=0)
    try:
        form = await parser.parse()
    except MultiPartException as exc:
        raise HTTPException(422, detail=exc.message) from exc
    except MultipartParseError as exc:
        for file in parser._files_to_close_on_error:
            file.close()
        raise HTTPException(422, detail="无法读取上传文件") from exc
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile) or not file.filename:
            raise HTTPException(422, detail="请上传 .xlsx 格式的 Excel 文件")
        filename = PurePosixPath(file.filename.replace("\\", "/")).name
        filename = re.sub(r"[\x00-\x1f\x7f]", "", filename)
        if len(filename) > 255:
            raise HTTPException(422, detail="文件名不能超过 255 个字符")
        return await file.read(MAX_UPLOAD_BYTES + 1), filename
    finally:
        await form.close()


@router.post("/import", openapi_extra={"requestBody": {"required": True, "content": {
    "multipart/form-data": {"schema": {"type": "object", "required": ["file"], "properties": {"file": {"type": "string", "format": "binary"}}}},
}}})
async def import_review_relations(request: Request, cycle_service: CycleService, actor: Actor):
    from app.performance.history_archive import require_writable_cycle
    service, cycle = cycle_service
    require_writable_cycle(cycle)
    data, filename = await _uploaded_file(request)
    try:
        rows = await run_in_threadpool(parse_upload, data, filename)
        return await service.import_rows(cycle, rows, actor=actor, filename=filename)
    except ReviewRelationWorkbookError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
