from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.core.deps import current_user
from .guard import Denied
from .models import Client, Grant
from .oauth import ME, require


router = APIRouter(prefix=ME)


@router.get('/grants')
async def grants(request: Request, user=Depends(current_user)):
    require(not request.query_params)
    guard = request.app.state.guard
    async with guard.sessions.begin() as db:
        state = await guard.lock(db, management=True)
        try:
            await guard.roles(db, user.id, False)
            eligible = state.enabled and not guard.audit_failed
        except Denied:
            eligible = False
        rows = await db.execute(select(Grant, Client).join(Client).where(Grant.user_id == user.id)
                                .order_by(Grant.confirmed_at.desc(), Grant.id))
        items = []
        for grant, client in rows:
            status = ('revoked' if grant.revoked_at else 'expired' if grant.expires_at <= guard.clock()
                      else 'active' if client.active else 'disabled')
            items.append(dict(grant_id=grant.id, client_name=client.name, scope=grant.scope, status=status,
                              confirmed_at=grant.confirmed_at, expires_at=grant.expires_at, last_used_at=grant.last_used_at))
        return dict(eligible=eligible, address=guard.issuer+'/mcp' if eligible else None, grants=items)


@router.delete('/grants/{grant_id}', status_code=204)
async def revoke(grant_id: str, request: Request, user=Depends(current_user)):
    guard = request.app.state.guard
    require(not request.query_params and request.headers.get('origin') == guard.issuer, 403)
    await guard.revoke(user.id, grant_id)


async def denied(request, error):
    status = {'FORBIDDEN': 403, 'INVALID_TOKEN': 401}.get(str(error), 503)
    return JSONResponse({'error': 'access_denied' if status == 403 else 'temporarily_unavailable'}, status)
