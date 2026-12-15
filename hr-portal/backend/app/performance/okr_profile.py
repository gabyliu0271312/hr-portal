from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from contextvars import ContextVar
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request, Response
from fastapi.responses import HTMLResponse

from app.core.config import settings
from app.integrations.feishu.feishu_client import FEISHU_OPEN_API

OPEN_ID = re.compile(r"ou_[A-Za-z0-9_-]{1,125}")
SCOPE = "component:user_profile"
ROOT = "/api/v1/performance/okr"
CALLBACK = f"{ROOT}/profile/callback"
STATE_COOKIE = "perf_okr_profile_state"
GRANT_COOKIE = "perf_okr_profile_grant"
NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


OKR_SCOPE = "okr:okr:readonly"
OKR_COOKIE = "perf_okr_viewer"
okr_http = ContextVar("okr_http", default=None)


async def okr_http_scope(request: Request, response: Response):
    token = okr_http.set((request, response))
    try:
        yield
    finally:
        okr_http.reset(token)


def viewer_token(request, session, viewer):
    grant = _read(request, OKR_COOKIE, 7200)
    if grant.get("session") == session and grant.get("viewer") == viewer and grant.get("expires", 0) > time.time():
        return grant.get("access_token")
    return None


def profile_config():
    uri = settings.PERFORMANCE_OKR_PROFILE_REDIRECT_URI.strip()
    try:
        origin = urlsplit(uri)
    except ValueError:
        return None
    if (settings.PERFORMANCE_OKR_PROVIDER.strip().lower() != "feishu"
            or not settings.FEISHU_APP_ID.strip() or not settings.FEISHU_APP_SECRET.strip()
            or origin.scheme != "https" or not origin.hostname or origin.username is not None
            or origin.path != CALLBACK or origin.query or origin.fragment):
        return None
    return uri, f"{origin.scheme}://{origin.netloc}"


def _box(purpose: str) -> Fernet:
    key = hmac.digest(settings.FEISHU_APP_SECRET.encode(), f"performance-okr-profile:{settings.FEISHU_APP_ID}:{purpose}".encode(), "sha256")
    return Fernet(base64.urlsafe_b64encode(key))


def _seal(purpose: str, data: dict) -> str:
    return _box(purpose).encrypt(json.dumps(data).encode()).decode()


def _read(request: Request, cookie: str, ttl: int) -> dict:
    token = request.cookies.get(cookie)
    if not token:
        return {}
    try:
        return json.loads(_box(cookie).decrypt(token.encode(), ttl=ttl))
    except (InvalidToken, ValueError):
        return {}


def _cookie(response: Response, key: str, value: dict, ttl: int, path: str):
    response.set_cookie(key, _seal(key, value), max_age=ttl, path=path, secure=True, httponly=True, samesite="lax")


def profile_page_url(url: str, origin: str) -> str:
    path = url.removeprefix(origin)
    if url != origin + path or not re.fullmatch(r"/performance/[A-Za-z0-9_/-]+", path) or "//" in path:
        raise HTTPException(400, "OKR_PROFILE_URL_INVALID")
    return url


def profile_session_key(request: Request) -> str:
    return hashlib.sha256(request.headers["authorization"].encode()).hexdigest()


def existing_profile_signature(request: Request, session: str, viewer: str, url: str) -> dict | None:
    grant = _read(request, GRANT_COOKIE, 7200)
    if grant.get("session") != session or grant.get("viewer") != viewer or grant.get("expires", 0) <= time.time():
        return None
    nonce = secrets.token_urlsafe(18)
    timestamp = int(time.time() * 1000)
    raw = f"jsapi_ticket={grant['ticket']}&noncestr={nonce}&timestamp={timestamp}&url={url}"
    return {"config": {
        "openId": grant["viewer"], "appId": settings.FEISHU_APP_ID,
        "signature": hashlib.sha1(raw.encode()).hexdigest(), "timestamp": timestamp,
        "nonceStr": nonce, "url": url, "jsApiList": ["user_profile"], "locale": "zh-CN",
    }}


def start_profile_auth(request: Request, response: Response, redirect_uri: str, session: str, viewer: str, *, scope=SCOPE) -> dict:
    challenge_data = _read(request, STATE_COOKIE, 300)
    if (challenge_data.get("session"), challenge_data.get("viewer"), challenge_data.get("redirect_uri"), challenge_data.get("scope")) == (session, viewer, redirect_uri, scope):
        state, verifier = challenge_data["state"], challenge_data["verifier"]
    else:
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        _cookie(response, STATE_COOKIE, {"state": state, "verifier": verifier, "session": session, "viewer": viewer,
                                         "redirect_uri": redirect_uri, "scope": scope}, 300, ROOT)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = urlencode({"client_id": settings.FEISHU_APP_ID, "redirect_uri": redirect_uri, "response_type": "code",
                        "state": state, "scope": scope, "code_challenge": challenge, "code_challenge_method": "S256"})
    return {"authorize_url": f"https://accounts.feishu.cn/open-apis/authen/v1/authorize?{params}"}


async def _feishu_json(client: httpx.AsyncClient, method: str, path: str, **kwargs) -> dict:
    response = await client.request(method, f"{FEISHU_OPEN_API}{path}", **kwargs)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise ValueError("Feishu authorization request failed")
    return payload


async def complete_profile_auth(request: Request, code: str, state: str) -> HTMLResponse:
    challenge = _read(request, STATE_COOKIE, 300)
    config = profile_config()
    scope = challenge.get("scope", SCOPE)
    reading_okr = scope == OKR_SCOPE
    value = None
    ttl = 0
    matched = bool(config and state and challenge.get("redirect_uri") == config[0]
                   and hmac.compare_digest(challenge.get("state", "").encode(), state.encode()))
    if matched and code:
        try:
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                grant = await _feishu_json(client, "POST", "/authen/v2/oauth/token", json={
                    "grant_type": "authorization_code", "client_id": settings.FEISHU_APP_ID,
                    "client_secret": settings.FEISHU_APP_SECRET, "redirect_uri": config[0],
                    "code": code, "code_verifier": challenge["verifier"],
                })
                if scope not in grant.get("scope", "").split():
                    raise ValueError("Missing scope")
                headers = {"Authorization": f"Bearer {grant['access_token']}"}
                viewer = await _feishu_json(client, "GET", "/authen/v1/user_info", headers=headers)
                if viewer["data"]["open_id"] != challenge["viewer"]:
                    raise ValueError("Wrong Feishu account")
                if reading_okr:
                    ttl = min(int(grant["expires_in"]) - 60, 7200)
                    value = grant["access_token"]
                else:
                    result = (await _feishu_json(client, "POST", "/jssdk/ticket/get", headers=headers))["data"]
                    ttl = min(int(result["expire_in"]), 7200)
                    value = result["ticket"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            pass
    success = ttl > 0 and isinstance(value, str) and bool(value)
    title = "飞书 OKR 授权" if reading_okr else "飞书名片授权"
    message = "授权成功。请关闭此页，返回绩效页点击「授权完成，重试」。" if success else "授权未完成。请关闭此页，使用与绩效页对应的飞书账号重试。"
    response = HTMLResponse(f"<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>{title}</title><p>{message}</p></html>",
                            headers={**NO_STORE, "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"})
    if matched:
        response.delete_cookie(STATE_COOKIE, path=ROOT, secure=True, httponly=True, samesite="lax")
    if success:
        _cookie(response, OKR_COOKIE if reading_okr else GRANT_COOKIE,
                {"session": challenge["session"], "viewer": challenge["viewer"],
                 ("access_token" if reading_okr else "ticket"): value, "expires": int(time.time()) + ttl},
                ttl, "/api/v1/performance" if reading_okr else ROOT)
    return response
