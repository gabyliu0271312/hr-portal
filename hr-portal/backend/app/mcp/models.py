from sqlalchemy import BigInteger, Boolean, CheckConstraint, Column, DateTime, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import DeclarativeBase

from app.users.models import Role, User


class Base(DeclarativeBase):
    pass


class RoleAccess(Base):
    __tablename__ = 'mcp_role_access'
    role_id = Column(ForeignKey(Role.id, ondelete='CASCADE'), primary_key=True)
    mcp_access = Column(Boolean, nullable=False, server_default='false')


class Control(Base):
    __tablename__ = 'mcp_control'
    name = Column(String(64), primary_key=True)
    enabled = Column(Boolean, nullable=False, server_default='false')
    version = Column(BigInteger, nullable=False, server_default='0')


class Client(Base):
    __tablename__ = 'mcp_clients'
    id = Column(String(64), primary_key=True)
    name = Column(String(128), nullable=False)
    redirects = Column(JSON, nullable=False)
    refresh = Column(Boolean, nullable=False, server_default='false')
    active = Column(Boolean, nullable=False, server_default='false')


class AuthorizationRequest(Base):
    __tablename__ = 'mcp_requests'
    id = Column(String(64), primary_key=True)
    client_id = Column(ForeignKey(Client.id), nullable=False)
    user_id = Column(ForeignKey(User.id))
    redirect_uri = Column(String(2048), nullable=False)
    resource = Column(String(256), nullable=False)
    scope = Column(String(64), nullable=False)
    challenge = Column(String(43), nullable=False)
    session_digest = Column(String(64), nullable=False)
    state = Column(String(512), nullable=False)
    csrf_digest = Column(String(64))
    expires_at = Column(DateTime(timezone=True), nullable=False)
    confirmed_at = Column(DateTime(timezone=True))
    cancelled_at = Column(DateTime(timezone=True))
    __table_args__ = (CheckConstraint('confirmed_at IS NULL OR (user_id IS NOT NULL AND cancelled_at IS NULL)'),)


class AuthorizationCode(Base):
    __tablename__ = 'mcp_codes'
    digest = Column(String(64), primary_key=True)
    request_id = Column(ForeignKey(AuthorizationRequest.id), unique=True, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed_at = Column(DateTime(timezone=True))


class Grant(Base):
    __tablename__ = 'mcp_grants'
    id = Column(String(64), primary_key=True)
    user_id = Column(ForeignKey(User.id), nullable=False)
    client_id = Column(ForeignKey(Client.id), nullable=False)
    issuer = Column(String(256), nullable=False)
    resource = Column(String(256), nullable=False)
    scope = Column(String(64), nullable=False)
    confirmed_at = Column(DateTime(timezone=True), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True))
    last_used_at = Column(DateTime(timezone=True))


class Credential(Base):
    __tablename__ = 'mcp_credentials'
    digest = Column(String(64), primary_key=True)
    grant_id = Column(ForeignKey(Grant.id), nullable=False)
    family = Column(String(64), nullable=False, index=True)
    kind = Column(String(8), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed_at = Column(DateTime(timezone=True))
    invalidated_at = Column(DateTime(timezone=True))
    __table_args__ = (CheckConstraint("kind IN ('access','refresh')"),)


class Cursor(Base):
    __tablename__ = 'mcp_cursors'
    digest = Column(String(64), primary_key=True)
    user_id = Column(ForeignKey(User.id), nullable=False)
    grant_id = Column(ForeignKey(Grant.id), nullable=False)
    object_ref = Column(String(128), nullable=False)
    query_digest = Column(String(64), nullable=False)
    permission_digest = Column(String(64), nullable=False)
    batch = Column(String(64), nullable=False)
    last_sync = Column(DateTime(timezone=True), nullable=False)
    last_key = Column(BigInteger, nullable=False)
    page_limit = Column(Integer, nullable=False)
    next_page = Column(Integer, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    __table_args__ = (CheckConstraint('page_limit BETWEEN 1 AND 2'),)


class Usage(Base):
    __tablename__ = 'mcp_usage'
    user_id = Column(ForeignKey(User.id), primary_key=True)
    window_start = Column(DateTime(timezone=True), primary_key=True)
    used = Column(Integer, nullable=False, server_default='0')
    __table_args__ = (CheckConstraint('used >= 0'),)
