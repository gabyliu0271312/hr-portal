import re
import secrets
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select, update

from app.core.deps import current_user
from app.users.models import User
from .guard import Denied, digest, record
from .models import AuthorizationCode, AuthorizationRequest, Client, Credential, Grant


router = APIRouter()
COOKIE = '__Host-mcp-request'
ME = '/api/v1/me/mcp'


def require(condition, status=400):
    if not condition:
        raise HTTPException(status, 'invalid_request')


def callback(uri):
    if not isinstance(uri, str) or not uri.isascii() or len(uri) > 2048 or re.search(r'[\x00-\x20\x7f*#\\]', uri):
        return False
    try:
        parts = urlsplit(uri)
        if not parts.hostname or parts.username is not None or parts.port == 0:
            return False
        if any(key in ('code', 'state', 'error') for key, _ in parse_qsl(parts.query, keep_blank_values=True)):
            return False
        return parts.scheme == 'https' or (parts.scheme == 'http' and parts.hostname in ('127.0.0.1', '::1', 'localhost'))
    except ValueError:
        return False


@router.get('/.well-known/oauth-protected-resource')
async def resource(request: Request):
    issuer = request.app.state.guard.issuer
    return dict(resource=issuer+'/mcp', authorization_servers=[issuer], scopes_supported=['hr.read'],
                bearer_methods_supported=['header'])


@router.get('/.well-known/oauth-authorization-server')
async def metadata(request: Request):
    issuer = request.app.state.guard.issuer
    return dict(issuer=issuer, registration_endpoint=issuer+'/oauth/register', authorization_endpoint=issuer+'/oauth/authorize',
                token_endpoint=issuer+'/oauth/token', revocation_endpoint=issuer+'/oauth/revoke',
                response_types_supported=['code'], grant_types_supported=['authorization_code', 'refresh_token'],
                scopes_supported=['hr.read'], code_challenge_methods_supported=['S256'], token_endpoint_auth_methods_supported=['none'])


@router.post('/oauth/register', status_code=201)
async def register(request: Request):
    guard = request.app.state.guard
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, 'invalid_request') from None
    require(isinstance(body, dict) and set(body) <= {'client_name', 'redirect_uris', 'token_endpoint_auth_method',
                                                     'grant_types', 'response_types', 'scope'})
    name = body.get('client_name', 'MCP client')
    urls = body.get('redirect_uris')
    grants = body.get('grant_types', ['authorization_code', 'refresh_token'])
    require(isinstance(name, str) and name.isprintable() and name.strip() and len(name) <= 128)
    require(isinstance(urls, list) and 1 <= len(urls) <= 8 and all(map(callback, urls)))
    require(isinstance(grants, list) and 'authorization_code' in grants and all(g in ('authorization_code', 'refresh_token') for g in grants))
    require(body.get('response_types', ['code']) == ['code'] and body.get('scope', 'hr.read') == 'hr.read'
            and body.get('token_endpoint_auth_method', 'none') == 'none')
    client_id = secrets.token_urlsafe(24)
    async with guard.sessions.begin() as db:
        await guard.lock(db)
        minute = guard.clock().replace(second=0, microsecond=0)
        last, count = getattr(request.app.state, 'registrations', (None, 0))
        count = count if last == minute else 0
        require(count < 30, 429)
        request.app.state.registrations = minute, count+1
        db.add(Client(id=client_id, name=name, redirects=urls, active=True, refresh='refresh_token' in grants))
        await record(db, guard.clock(), 'register', client_id=client_id)
    return dict(client_id=client_id, client_name=name, redirect_uris=urls, grant_types=grants,
                token_endpoint_auth_method='none', response_types=['code'], scope='hr.read')


@router.get('/oauth/authorize')
async def authorize(request: Request):
    guard = request.app.state.guard
    p = request.query_params
    require(set(p) == {'client_id', 'redirect_uri', 'response_type', 'resource', 'scope', 'state',
                       'code_challenge', 'code_challenge_method'} and len(p.multi_items()) == len(p))
    require(p['response_type'] == 'code' and p['resource'] == guard.issuer+'/mcp' and p['scope'] == 'hr.read'
            and p['code_challenge_method'] == 'S256' and re.fullmatch('[A-Za-z0-9_-]{43}', p['code_challenge'])
            and 0 < len(p['state']) <= 512 and p['state'].isprintable())
    session, ref = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    async with guard.sessions.begin() as db:
        await guard.lock(db)
        client = await db.get(Client, p['client_id'])
        require(client and client.active and p['redirect_uri'] in client.redirects)
        db.add(AuthorizationRequest(id=ref, client_id=client.id, redirect_uri=p['redirect_uri'], scope=p['scope'],
                                    resource=p['resource'], challenge=p['code_challenge'], state=p['state'],
                                    session_digest=digest(session), expires_at=guard.clock()+timedelta(minutes=5)))
    response = RedirectResponse('/?mcp_request='+ref, status_code=303)
    response.set_cookie(COOKIE, session, secure=True, httponly=True, samesite='lax', max_age=300)
    return response


@router.api_route(ME+'/requests/{ref}', methods=['GET', 'POST'])
async def confirmation(ref: str, request: Request, user=Depends(current_user)):
    guard = request.app.state.guard
    async with guard.sessions.begin() as db:
        await guard.lock(db)
        pending = await db.get(AuthorizationRequest, ref, with_for_update=True)
        require(pending and not pending.confirmed_at and not pending.cancelled_at and pending.expires_at > guard.clock()
                and pending.session_digest == digest(request.cookies.get(COOKIE, '')), 403)
        client = await db.get(Client, pending.client_id)
        require(client and client.active and pending.redirect_uri in client.redirects, 403)
        await guard.roles(db, user.id, False)
        if request.method == 'GET':
            external = request.app.state.verify_feishu(request, pending.session_digest)
            require(external, 403)
            ids = (await db.scalars(select(User.id).where(User.feishu_user_id == external))).all()
            require(ids == [user.id] and pending.user_id in (None, user.id), 403)
            csrf = secrets.token_urlsafe(32)
            pending.user_id, pending.csrf_digest = user.id, digest(csrf)
            return dict(client_name=client.name, resource=pending.resource, scope=pending.scope,
                        display_name=user.display_name, csrf=csrf)
        require(request.headers.get('origin') == guard.issuer and pending.user_id == user.id, 403)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, 'invalid_request') from None
        require(isinstance(body, dict) and set(body) == {'approve', 'csrf'} and type(body['approve']) is bool
                and isinstance(body['csrf'], str) and pending.csrf_digest == digest(body['csrf']), 403)
        if body['approve']:
            pending.confirmed_at = guard.clock()
            code = secrets.token_urlsafe(32)
            db.add(AuthorizationCode(digest=digest(code), request_id=ref, expires_at=guard.clock()+timedelta(seconds=60)))
            params = {'code': code}
        else:
            pending.cancelled_at = guard.clock()
            params = {'error': 'access_denied'}
        await record(db, guard.clock(), 'consent' if body['approve'] else 'cancel', user.id, client_id=client.id)
        sep = '&' if '?' in pending.redirect_uri else '?'
        return {'redirect_uri': pending.redirect_uri+sep+urlencode(dict(params, state=pending.state))}


async def form_data(request):
    require(request.headers.get('content-type', '').split(';')[0] == 'application/x-www-form-urlencoded')
    form = await request.form()
    require(len(form.multi_items()) == len(form) and all(0 < len(v) <= 2048 for v in form.values()))
    return form


def issue(db, grant, now, refresh, family=None):
    family = family or secrets.token_urlsafe(24)
    access = secrets.token_urlsafe(32)
    expires = min(grant.expires_at, now+timedelta(minutes=5))
    db.add(Credential(digest=digest(access), grant_id=grant.id, family=family, kind='access', expires_at=expires))
    result = dict(access_token=access, token_type='Bearer', expires_in=int((expires-now).total_seconds()), scope='hr.read')
    if refresh:
        token = secrets.token_urlsafe(48)
        db.add(Credential(digest=digest(token), grant_id=grant.id, family=family, kind='refresh', expires_at=grant.expires_at))
        result['refresh_token'] = token
    return result


@router.post('/oauth/token')
async def exchange(request: Request):
    p = await form_data(request)
    guard = request.app.state.guard
    require(p.get('resource') == guard.issuer+'/mcp' and p.get('client_id'))
    invalid = JSONResponse({'error': 'invalid_grant'}, 400)
    async with guard.sessions.begin() as db:
        await guard.lock(db)
        now = guard.clock()
        client = await db.get(Client, p['client_id'])
        if not client or not client.active:
            return invalid
        if p.get('grant_type') == 'authorization_code':
            require(set(p) == {'grant_type', 'client_id', 'code', 'resource', 'redirect_uri', 'code_verifier'})
            code = await db.get(AuthorizationCode, digest(p['code']), with_for_update=True)
            if not code or code.consumed_at or code.expires_at <= now:
                return invalid
            pending = await db.get(AuthorizationRequest, code.request_id)
            if (not pending or not pending.confirmed_at or pending.cancelled_at or pending.client_id != client.id
                    or pending.redirect_uri != p['redirect_uri'] or pending.redirect_uri not in client.redirects
                    or pending.resource != p['resource'] or pending.scope != 'hr.read'
                    or not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}', p['code_verifier'])
                    or not await request.app.state.verify_s256(p['code_verifier'], pending.challenge)):
                return invalid
            await guard.roles(db, pending.user_id, False)
            code.consumed_at = now
            grant = Grant(id=secrets.token_urlsafe(24), client_id=client.id, user_id=pending.user_id,
                          issuer=guard.issuer, scope=pending.scope, resource=pending.resource,
                          confirmed_at=pending.confirmed_at, expires_at=pending.confirmed_at+timedelta(hours=2))
            db.add(grant)
            await db.flush()
            result = issue(db, grant, now, client.refresh)
            action = 'authorize'
        else:
            require(p.get('grant_type') == 'refresh_token' and p.get('scope', 'hr.read') == 'hr.read'
                    and set(p)-{'scope'} == {'client_id', 'grant_type', 'refresh_token', 'resource'})
            credential = await db.get(Credential, digest(p['refresh_token']), with_for_update=True)
            if not credential or credential.kind != 'refresh' or not client.refresh:
                return invalid
            grant = await db.get(Grant, credential.grant_id, with_for_update=True)
            if not grant or grant.client_id != client.id or grant.resource != p['resource']:
                return invalid
            if credential.consumed_at:
                await db.execute(update(Credential).where(Credential.family == credential.family).values(invalidated_at=now))
                if not grant.revoked_at:
                    grant.revoked_at = now
                await record(db, now, 'refresh_reuse', grant.user_id, grant_id=grant.id, client_id=client.id)
                return invalid
            try:
                await guard.credential(db, p['refresh_token'], 'refresh')
            except Denied:
                return invalid
            await guard.roles(db, grant.user_id, False)
            credential.consumed_at = now
            result = issue(db, grant, now, True, credential.family)
            action = 'renew'
        await record(db, now, action, grant.user_id, grant_id=grant.id, client_id=client.id)
        return result


@router.post('/oauth/revoke')
async def revoke(request: Request):
    guard = request.app.state.guard
    form = await form_data(request)
    require(set(form)-{'token_type_hint'} == {'client_id', 'token'})
    async with guard.sessions() as db:
        grant = await db.scalar(select(Grant).join(Credential).where(Credential.digest == digest(form['token']),
                                                                    Grant.client_id == form['client_id']))
        if grant:
            await guard.revoke(grant.user_id, grant.id)
    return {}
