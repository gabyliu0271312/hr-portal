from contextlib import asynccontextmanager
from dataclasses import dataclass
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.system.models import SystemLog
from app.users.models import Role, User, UserRole
from .models import Client, Control, Credential, Grant, RoleAccess


TOOLS = ('search_hr_data_objects', 'get_hr_data_object_detail', 'query_hr_records')


class Denied(Exception):
    pass


def digest(token):
    return sha256(token.encode()).hexdigest()


async def record(db, now, action, user_id=None, trace=None, latency=None, **meta):
    await db.execute(SystemLog.__table__.insert().inline().values(
        category='mcp', action=action, status=action, user_id=user_id, trace_id=trace or uuid4().hex,
        created_at=now, latency_ms=latency, metadata_json=meta))


@dataclass(frozen=True)
class Subject:
    user_id: int
    grant_id: str
    client_id: str
    version: tuple
    policy: tuple | None


class Guard:
    def __init__(self, sessions, clock, issuer, policy):
        self.sessions = sessions
        self.clock = clock
        self.issuer = issuer
        self.policy = policy
        self.inflight = {}
        self.audit_failed = False

    async def lock(self, db, *, management=False):
        state = await db.get(Control, 'platform', with_for_update=True)
        if state is None:
            raise Denied('UNAVAILABLE')
        if not management:
            if not state.enabled:
                raise Denied('STOPPED')
            if self.audit_failed:
                raise Denied('UNAVAILABLE')
        return state

    async def roles(self, db, user_id, switched):
        if switched is not False:
            raise Denied('FORBIDDEN')
        user = (await db.execute(select(User.is_active, User.locked_until)
                                 .where(User.id == user_id))).one_or_none()
        if not user or not user.is_active or (user.locked_until and user.locked_until > self.clock()):
            raise Denied('FORBIDDEN')
        roles = tuple(await db.scalars(select(Role.id).join(UserRole)
                      .where(UserRole.user_id == user_id, Role.is_active).order_by(Role.id)))
        if not await db.scalar(select(RoleAccess.role_id).where(
                RoleAccess.role_id.in_(roles), RoleAccess.mcp_access).with_for_update()):
            raise Denied('FORBIDDEN')
        return roles

    async def credential(self, db, token, kind):
        if not isinstance(token, str) or not token:
            raise Denied('INVALID_TOKEN')
        row = (await db.execute(select(Credential, Grant).join(Grant, Grant.id == Credential.grant_id)
                               .join(Client, Client.id == Grant.client_id)
                               .where(Credential.digest == digest(token), Credential.kind == kind,
                                      Credential.invalidated_at.is_(None), Credential.consumed_at.is_(None),
                                      Grant.revoked_at.is_(None), Grant.issuer == self.issuer,
                                      Grant.resource == self.issuer + '/mcp', Grant.scope == 'hr.read',
                                      Client.active).with_for_update())).one_or_none()
        now = self.clock()
        if not row or not row.Grant.confirmed_at <= now < min(row.Grant.expires_at, row.Credential.expires_at):
            raise Denied('INVALID_TOKEN')
        return row

    @asynccontextmanager
    async def authorizing(self, user_id, *, switched=False):
        async with self.sessions.begin() as db:
            await self.lock(db)
            await self.roles(db, user_id, switched)
            yield db
            await record(db, self.clock(), 'authorize', user_id)

    @asynccontextmanager
    async def renewing(self, token, client_id, *, switched=False):
        async with self.sessions.begin() as db:
            await self.lock(db)
            credential, grant = await self.credential(db, token, 'refresh')
            if grant.client_id != client_id:
                raise Denied('INVALID_TOKEN')
            await self.roles(db, grant.user_id, switched)
            yield db, credential, grant
            await record(db, self.clock(), 'renew', grant.user_id, grant_id=grant.id, client_id=client_id)

    async def inspect(self, db, token, tool=None, *, switched=False, audit=None):
        state = await self.lock(db)
        _, grant = await self.credential(db, token, 'access')
        if audit is not None:
            audit.update(user_id=grant.user_id, client_id=grant.client_id, grant_id=grant.id)
        roles = await self.roles(db, grant.user_id, switched)
        version = (state.version, roles)
        if tool is not None:
            if tool not in TOOLS:
                raise Denied('NOT_AVAILABLE')
            item = await db.get(Control, tool, with_for_update=True)
            if not item or not item.enabled:
                raise Denied('NOT_AVAILABLE')
            version += (item.version,)
        policy = await self.policy(db, grant.user_id, roles)
        if tool is not None and not policy:
            raise Denied('NOT_AVAILABLE')
        return Subject(grant.user_id, grant.id, grant.client_id, version, policy)

    async def tools(self, token, *, switched=False):
        async with self.sessions.begin() as db:
            subject = await self.inspect(db, token, switched=switched)
            if not subject.policy:
                return []
            return list(await db.scalars(select(Control.name).where(Control.name.in_(TOOLS), Control.enabled)))

    async def revoke(self, user_id, grant_id, *, switched=False):
        if switched is not False:
            raise Denied('FORBIDDEN')
        async with self.sessions.begin() as db:
            await self.lock(db, management=True)
            grant = await db.scalar(select(Grant).where(Grant.id == grant_id, Grant.user_id == user_id)
                                    .with_for_update())
            if grant and grant.revoked_at is None:
                grant.revoked_at = self.clock()
                await record(db, self.clock(), 'revoke', user_id, grant_id=grant.id, client_id=grant.client_id)

    async def has_access(self, db, role_id):
        return await db.scalar(select(RoleAccess.mcp_access).where(RoleAccess.role_id == role_id)) is True

    async def write_access(self, db, role_id, enabled, actor=None):
        if type(enabled) is not bool:
            raise Denied('UNAVAILABLE')
        state = await self.lock(db, management=True)
        await db.execute(insert(RoleAccess).values(role_id=role_id, mcp_access=enabled)
                         .on_conflict_do_update(index_elements=[RoleAccess.role_id], set_={'mcp_access': enabled}))
        state.version += 1
        await record(db, self.clock(), 'role_access', actor, role_id=role_id, enabled=enabled)

    async def set_access(self, role_id, enabled):
        async with self.sessions.begin() as db:
            await self.write_access(db, role_id, enabled)

    async def set_enabled(self, enabled, name='platform'):
        if name not in ('platform', *TOOLS) or type(enabled) is not bool:
            raise Denied('UNAVAILABLE')
        async with self.sessions.begin() as db:
            await self.lock(db, management=True)
            state = await db.get(Control, name, with_for_update=True)
            if not state:
                raise Denied('UNAVAILABLE')
            state.enabled = enabled
            state.version += 1
            stopping = tuple(self.inflight.values()) if name == 'platform' and not enabled else ()
            await record(db, self.clock(), 'control', name=name, enabled=enabled)
        for task in stopping:
            task.cancel()

    async def shutdown(self):
        await self.set_enabled(False)
        async with self.sessions.begin() as db:
            await self.lock(db, management=True)
            grants = await db.scalars(update(Grant).where(Grant.revoked_at.is_(None))
                                      .values(revoked_at=self.clock()).returning(Grant.id))
            for grant_id in grants:
                await record(db, self.clock(), 'revoke', grant_id=grant_id)
