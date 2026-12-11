"""Independent performance OAuth. No Portal credentials or document grants."""
import base64
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import HTTPException
from sqlalchemy import Column, DateTime, Index, String, Table, delete

from app.core.config import settings
from app.core.db import Base

STATE = Table("performance_feishu_states", Base.metadata,
              Column("digest", String(64), primary_key=True), Column("expires_at", DateTime(timezone=True), nullable=False),
              Index("ix_perf_feishu_state_expiry", "expires_at"))
COOKIE = "performance_feishu_verifier"
COOKIE_PATH = "/api/v1/performance/auth/feishu/callback"
TTL = 300


def require_app():
    if not settings.PERFORMANCE_FEISHU_ENABLED:
        raise HTTPException(403, "绩效飞书登录未启用")
    if settings.PERFORMANCE_FEISHU_APP_ID.strip() == settings.FEISHU_APP_ID.strip():
        raise HTTPException(503, "绩效飞书登录必须使用独立应用")
    if not all(value.strip() for value in (settings.PERFORMANCE_FEISHU_APP_ID, settings.PERFORMANCE_FEISHU_APP_SECRET, settings.PERFORMANCE_FEISHU_REDIRECT_URI)):
        raise HTTPException(503, "绩效飞书登录尚未配置")


def _digest(state, verifier):
    return hashlib.sha256("\0".join((settings.PERFORMANCE_FEISHU_APP_ID, settings.PERFORMANCE_FEISHU_REDIRECT_URI, state, verifier)).encode()).hexdigest()


async def start_login(db, response):
    require_app()
    now = datetime.now(UTC)
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    await db.execute(delete(STATE).where(STATE.c.expires_at <= now))
    await db.execute(STATE.insert().values(digest=_digest(state, verifier), expires_at=now + timedelta(seconds=TTL)))
    await db.commit()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = urlencode({"client_id": settings.PERFORMANCE_FEISHU_APP_ID, "redirect_uri": settings.PERFORMANCE_FEISHU_REDIRECT_URI,
                       "response_type": "code", "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})
    response.set_cookie(COOKIE, verifier, path=COOKIE_PATH, max_age=TTL, httponly=True, samesite="lax",
                        secure=urlsplit(settings.PERFORMANCE_FEISHU_REDIRECT_URI).scheme == "https")
    response.headers["Cache-Control"] = "no-store"
    return {"url": f"https://accounts.feishu.cn/open-apis/authen/v1/authorize?{query}", "state": state}


async def consume_challenge(db, state, verifier):
    require_app()
    if not verifier or len(verifier) > 128:
        raise HTTPException(403, "飞书登录请求已失效")
    used = await db.scalar(delete(STATE).where(STATE.c.digest == _digest(state, verifier),
                                               STATE.c.expires_at > datetime.now(UTC)).returning(STATE.c.digest))
    await db.commit()  # Consume even if the provider or the employee match subsequently fails.
    if used is None:
        raise HTTPException(403, "飞书登录请求已失效")


async def exchange_open_id(code, verifier):
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
        try:
            token = await client.post("https://open.feishu.cn/open-apis/authen/v2/oauth/token", json={
                "grant_type": "authorization_code", "client_id": settings.PERFORMANCE_FEISHU_APP_ID,
                "client_secret": settings.PERFORMANCE_FEISHU_APP_SECRET, "redirect_uri": settings.PERFORMANCE_FEISHU_REDIRECT_URI,
                "code": code, "code_verifier": verifier,
            })
            token.raise_for_status()
            grant = token.json()
            if not isinstance(grant, dict) or grant.get("code") != 0 or not isinstance(grant.get("access_token"), str) or not grant["access_token"]:
                raise HTTPException(401, "飞书授权未通过")
            info = await client.get("https://open.feishu.cn/open-apis/authen/v1/user_info", headers={"Authorization": f"Bearer {grant['access_token']}"})
            info.raise_for_status()
            data = info.json()
            if not isinstance(data, dict) or data.get("code") != 0 or not isinstance(data.get("data"), dict):
                raise HTTPException(401, "飞书身份不可用")
            open_id = data["data"].get("open_id")
            if not isinstance(open_id, str) or not open_id.strip():
                raise HTTPException(401, "飞书身份不可用")
            return open_id
        except (httpx.HTTPError, ValueError):
            raise HTTPException(502, "飞书认证服务不可用") from None
