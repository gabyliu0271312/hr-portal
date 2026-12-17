"""Independent performance OAuth. No Portal credentials or document grants."""
import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import HTTPException
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import Column, DateTime, Index, String, Table, Text, delete, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.db import AsyncSessionLocal, Base
from app.core.jwt import TOKEN_SUBJECT_TYPE_PERFORMANCE_EMPLOYEE

OKR_SCOPE = 'okr:okr.content:readonly'
OKR_SESSIONS = Table('performance_okr_sessions', Base.metadata,
    Column('digest', String(64), primary_key=True), Column('encrypted', Text, nullable=False),
    Column('expires_at', DateTime(timezone=True), nullable=False), Index('ix_perf_okr_session_expiry', 'expires_at'))


def okr_enabled():
    return (settings.PERFORMANCE_OKR_PROVIDER.strip().lower() == 'feishu' and settings.PERFORMANCE_FEISHU_ENABLED
            and settings.PERFORMANCE_FEISHU_APP_ID.strip() != settings.FEISHU_APP_ID.strip()
            and bool(settings.PERFORMANCE_FEISHU_APP_ID.strip() and settings.PERFORMANCE_FEISHU_APP_SECRET.strip()))


def _session(payload, employee_no):
    digest = hashlib.sha256(json.dumps([settings.PERFORMANCE_FEISHU_APP_ID, payload['jti'], payload['sub'],
                                        payload['roster_binding'], employee_no]).encode()).hexdigest()
    key = hmac.digest(settings.PERFORMANCE_FEISHU_APP_SECRET.encode(), ('okr:' + digest).encode(), 'sha256')
    return digest, Fernet(base64.urlsafe_b64encode(key))


def _credentials(viewer, grant):
    scopes = set(grant['scope'].split()) if isinstance(grant.get('scope'), str) else set()
    if not scopes.intersection({OKR_SCOPE, 'okr:okr:readonly', 'okr:okr'}):
        return None
    token, ttl = grant.get('access_token'), grant.get('expires_in')
    if not isinstance(token, str) or not token or not isinstance(ttl, int) or ttl <= 60:
        return None
    refresh = grant.get('refresh_token') if settings.PERFORMANCE_OKR_OFFLINE_ACCESS else None
    return dict(viewer=viewer, token=token, expires=time.time() + ttl - 60, refresh=refresh)


async def retain_okr_grant(db, payload, employee_no, viewer, grant):
    if not okr_enabled() or not (credentials := _credentials(viewer, grant)):
        return
    digest, box = _session(payload, employee_no)
    expiry = datetime.fromtimestamp(payload['exp'], UTC)
    if not credentials['refresh']:
        expiry = min(expiry, datetime.fromtimestamp(credentials['expires'], UTC))
    try:
        await db.execute(delete(OKR_SESSIONS).where(OKR_SESSIONS.c.expires_at <= datetime.now(UTC)))
        await db.execute(OKR_SESSIONS.insert().values(digest=digest, expires_at=expiry,
            encrypted=box.encrypt(json.dumps(credentials).encode()).decode()))
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        logging.getLogger(__name__).warning('OKR session unavailable (%s)', type(exc).__name__)


async def forget_okr_grant(db, payload, employee_no):
    if okr_enabled() and employee_no and payload.get('subject_type') == TOKEN_SUBJECT_TYPE_PERFORMANCE_EMPLOYEE:
        digest, _ = _session(payload, employee_no)
        await db.execute(delete(OKR_SESSIONS).where(OKR_SESSIONS.c.digest == digest))
        await db.commit()


async def viewer_credentials(db, request, employee_no):
    payload = getattr(request.state, 'performance_token_payload', {})
    if not employee_no or not okr_enabled() or payload.get('subject_type') != TOKEN_SUBJECT_TYPE_PERFORMANCE_EMPLOYEE:
        return None
    digest, box = _session(payload, employee_no)
    query = select(OKR_SESSIONS.c.encrypted).where(OKR_SESSIONS.c.digest == digest, OKR_SESSIONS.c.expires_at > datetime.now(UTC))
    def decode(value):
        try:
            return json.loads(box.decrypt(value.encode())) if value else None
        except InvalidToken:
            return None
    data = decode(await db.scalar(query))
    if not data or data['expires'] > time.time():
        return data
    if not settings.PERFORMANCE_OKR_OFFLINE_ACCESS or not data['refresh']:
        return None
    async with AsyncSessionLocal.begin() as session:
        data = decode(await session.scalar(query.with_for_update()))
        if not data or data['expires'] > time.time():
            return data
        if not data['refresh']:
            return None
        async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
            response = await client.post('https://open.feishu.cn/open-apis/authen/v2/oauth/token', json={
                'grant_type': 'refresh_token', 'client_id': settings.PERFORMANCE_FEISHU_APP_ID,
                'client_secret': settings.PERFORMANCE_FEISHU_APP_SECRET, 'refresh_token': data['refresh']})
            grant = response.json()
            if not response.is_success or grant.get('code') != 0:
                if grant.get('code') in (20037, 20064, 20073):
                    await session.execute(delete(OKR_SESSIONS).where(OKR_SESSIONS.c.digest == digest))
                return None
            renewed = _credentials(data['viewer'], grant)
            if not renewed:
                await session.execute(delete(OKR_SESSIONS).where(OKR_SESSIONS.c.digest == digest))
                return None
            info = await client.get('https://open.feishu.cn/open-apis/authen/v1/user_info',
                                    headers={'Authorization': 'Bearer ' + renewed['token']})
            user = info.json()
            if not info.is_success or user.get('code') != 0 or (user.get('data') or {}).get('open_id') != data['viewer']:
                await session.execute(delete(OKR_SESSIONS).where(OKR_SESSIONS.c.digest == digest))
                return None
        await session.execute(OKR_SESSIONS.update().where(OKR_SESSIONS.c.digest == digest).values(
            encrypted=box.encrypt(json.dumps(renewed).encode()).decode()))
        return renewed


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


def portal_state(verifier, user_id):
    return 'p.' + hmac.digest(verifier.encode(), str(user_id).encode(), 'sha256').hex()


async def start_login(db, response, portal_user_id=None):
    require_app()
    now = datetime.now(UTC)
    verifier = secrets.token_urlsafe(48)
    state = portal_state(verifier, portal_user_id) if portal_user_id else secrets.token_urlsafe(32)
    await db.execute(delete(STATE).where(STATE.c.expires_at <= now))
    await db.execute(STATE.insert().values(digest=_digest(state, verifier), expires_at=now + timedelta(seconds=TTL)))
    await db.commit()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = {"client_id": settings.PERFORMANCE_FEISHU_APP_ID, "redirect_uri": settings.PERFORMANCE_FEISHU_REDIRECT_URI,
                       "response_type": "code", "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}
    if okr_enabled():
        params['scope'] = OKR_SCOPE + (' offline_access' if settings.PERFORMANCE_OKR_OFFLINE_ACCESS else '')
    query = urlencode(params)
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


async def exchange_employee(code, verifier):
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
            return open_id, grant
        except (httpx.HTTPError, ValueError):
            raise HTTPException(502, "飞书认证服务不可用") from None
