"""Bounded, identity-free HTTP diagnostics. Trace IDs are not credentials."""
import asyncio
import json
import logging
import re
import traceback
from contextvars import ContextVar
from ipaddress import ip_address
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders

logger = logging.getLogger("uvicorn.error.request_trace")
_UUID = re.compile(rb"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_current = ContextVar("request_trace", default=None)
_ROUTES = {
    ("GET", "/performance/workbench/tasks/{node_id}/distribution-tips"): "distribution_read",
    ("GET", "/performance/projects/{project_id}/calibration-completion/missing-results"): "completion_precheck",
    ("POST", "/performance/projects/{project_id}/calibration-completion/preview"): "completion_preview",
    ("POST", "/performance/projects/{project_id}/calibration-completion/confirm"): "completion_confirm",
    ("GET", "/performance/project-management/calibration-authorization"): "authorization_read",
}
_STAGES = {"lock", "scope", "results", "distribution", "authorize", "notify", "commit", "complete"}
_COUNTS = {"task_count", "member_count", "rule_count", "missing_count", "written_count"}


_COUNT_HEADER = re.compile(rb"[1-9][0-9]{0,4}|100000")


class _SafeASGIError(logging.Filter):
    def filter(self, record):
        if record.exc_info and str(record.msg).strip() == "Exception in ASGI application":
            exc_type, _, tb = record.exc_info
            frames = traceback.extract_tb(tb)
            record.msg, record.args = "Unhandled ASGI exception: %s\n%s", (
                exc_type.__name__, "\n".join(f"  {frame.filename}:{frame.lineno} in {frame.name}" for frame in frames),
            )
            record.exc_info = record.exc_text = record.stack_info = None
        return True


def configure_http_logging():
    logging.getLogger("uvicorn.error").addFilter(_SafeASGIError())


def _header(headers, key, pattern):
    values = [value for name, value in headers if name == key]
    if len(values) == 1 and pattern.fullmatch(values[0]):
        return values[0].decode("ascii").lower()
    return None


_ERROR_CODES = {"CALIBRATION_DISTRIBUTION_VIOLATED", "SUBMISSION_NOT_ALLOWED", "CALIBRATION_SCOPE_CHANGED",
                "CALIBRATION_PHASE_REQUIRED", "TASK_AUTHORIZATION_READ_ONLY", "TASK_NOT_FOUND", "PROJECT_NOT_FOUND",
                "CALIBRATION_SOURCE_CONFLICT", "CALIBRATION_SOURCE_NOT_READY"}


def trace_error(detail):
    state = _current.get()
    code = detail.get("code") if isinstance(detail, dict) else detail
    if state is not None and isinstance(code, str) and code in _ERROR_CODES:
        state["code"] = code


def trace_stage(stage, *, action=None, **counts):
    state = _current.get()
    if state is None or stage not in _STAGES:
        return
    if action in ("authorization_create", "authorization_revoke"):
        state["action"] = action
    now = perf_counter()
    previous = state["stage"]
    timings = state["stage_ms"]
    timings[previous] = timings.get(previous, 0) + round((now - state["since"]) * 1000)
    state.update(stage=stage, since=now)
    state["counts"].update({k: v for k, v in counts.items() if k in _COUNTS and type(v) is int and v >= 0})


class RequestTraceMiddleware:
    def __init__(self, app, prefix):
        self.app = app
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = scope.get("headers", [])
        request_id = _header(headers, b"x-request-id", _UUID) or str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        start = perf_counter()
        state = dict(action=None, stage="http", stage_ms={}, since=start, counts={})
        token = _current.set(state)
        status, result = None, "error"

        async def traced_send(message):
            nonlocal status, result
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
                status = message["status"]
                result = "success" if status < 400 else "error"
            await send(message)

        try:
            await self.app(scope, receive, traced_send)
        except asyncio.CancelledError:
            result = "cancel"
            raise
        except Exception:
            status = status or 500
            result = "error"
            raise
        finally:
            _current.reset(token)
            path = getattr(scope.get("route"), "path", "").removeprefix(self.prefix)
            action = state["action"] or _ROUTES.get((scope["method"], path), "http")
            event = dict(request_id=request_id, action=action, status=status, result=result,
                         duration_ms=round((perf_counter() - start) * 1000))
            if path:
                event["route"] = path  # Matched server template, never the incoming URL.
            if scope["method"] in {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"}:
                event["method"] = scope["method"]
            if path == "/push-targets/{pt_id}/data" and scope.get("client"):
                try:
                    event["client_ip"] = str(ip_address(scope["client"][0].split("%", 1)[0]))
                except ValueError:
                    pass
            if action != "http":
                stage = state["stage"]
                state["stage_ms"][stage] = state["stage_ms"].get(stage, 0) + round((perf_counter() - state["since"]) * 1000)
                if status and status >= 400:
                    event["code"] = state.get("code", f"HTTP_{status}")
                event.update(stage=stage, stage_ms=state["stage_ms"], **state["counts"])
                group = _header(headers, b"x-operation-id", _UUID)
                attempt = _header(headers, b"x-request-attempt", re.compile(b"first|retry"))
                if group and attempt:
                    event.update(operation_id=group, attempt=attempt)
                    if action in {"authorization_create", "authorization_revoke"}:
                        size = _header(headers, b"x-operation-size", _COUNT_HEADER)
                        index = _header(headers, b"x-operation-index", _COUNT_HEADER)
                        if size and index and int(index) <= int(size):
                            event.update(client_reported_size=int(size), client_reported_index=int(index))
            logger.info("%s", json.dumps(event, separators=(",", ":")))
