import asyncio
import base64
import os
import secrets
import signal
import socket
import subprocess
import sys
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo


ORIGIN = "https://portal.test"
HOST = "127.0.0.1"
PORT = 55432
BATCH = "S1"
PG_BIN = Path("/usr/lib/postgresql/15/bin")


def check_isolation():
    if os.getenv("MCP_TEST_SANDBOX") != "022-synthetic":
        raise RuntimeError("缺少 022 合成验收标记")
    if (HOST, PORT, ORIGIN) != ('127.0.0.1', 55432, 'https://portal.test'):
        raise RuntimeError('拒绝非指定本地目标')
    if BATCH != 'S1':
        raise RuntimeError('合成批次不匹配')
    if any(name == "app" or name.startswith("app.") for name in sys.modules):
        raise RuntimeError("隔离检查必须早于 Portal 导入")
    if Path(".env").exists() or any(
        key.upper().startswith(("APP_", "DB_", "PG", "DATABASE_", "JWT_", "FEISHU_", "PUBLIC_BASE_URL",
                                "SECRET_BOX_KEY", "ADMIN_", "BEISEN_", "PERFORMANCE_", "COST_ALLOCATION_"))
        for key in os.environ
    ):
        raise RuntimeError("禁止继承应用、身份或数据库配置")
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("需要只有回环接口的独立验收环境")
    if {addr[4][0] for addr in socket.getaddrinfo("portal.test", 443)} != {HOST}:
        raise RuntimeError("测试域必须只解析到本地回环地址")
    mounts = [line.split() for line in Path("/proc/self/mountinfo").read_text().splitlines()]
    expected = {
        "/": "ext4", "/proc": "proc", "/dev": "tmpfs", "/tmp": "tmpfs", "/dev/shm": "tmpfs",
        **{f"/dev/{name}": "devtmpfs" for name in ("null", "zero", "random", "urandom")},
    }
    if len(mounts) != len(expected) or {row[4]: row[7] for row in mounts} != expected:
        raise RuntimeError("拒绝未证明隔离的根目录、设备或挂载卷")
    for row in mounts:
        if row[6] != "-" or (row[7] != "devtmpfs" and row[3] != "/"):
            raise RuntimeError("拒绝共享挂载或非临时工作区")
        if row[4] == "/" and "ro" not in row[5].split(","):
            raise RuntimeError("验收根目录必须只读")
    if os.geteuid() == 0 or Path("/proc/self/ns/net").readlink() != Path("/proc/1/ns/net").readlink():
        raise RuntimeError("需要独立的非特权验收进程")


class Sandbox:
    def __init__(self, root):
        if root.parent != Path("/dev/shm") or not root.name.startswith("mcp-022-") or any(root.iterdir()):
            raise RuntimeError("需要本次创建的空白验收目录")
        self.data = root / "pgdata"
        self.database = "mcp_022_" + secrets.token_hex(12)
        self.user = "mcp_reader_" + secrets.token_hex(8)
        self.password = secrets.token_urlsafe(32)
        self.jwt_secret = secrets.token_urlsafe(48)
        self.timezone = ZoneInfo("Asia/Shanghai")

    def issue_certificate(self):
        check_isolation()
        cert = self.data.parent / "portal.pem"
        key = self.data.parent / "portal.key"
        subprocess.run(
            ["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
             "-subj", "/CN=portal.test", "-addext", "subjectAltName=DNS:portal.test",
             "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "extendedKeyUsage=serverAuth",
             "-keyout", key, "-out", cert],
            env={}, check=True, timeout=10, stderr=subprocess.DEVNULL,
        )
        return cert, key

    def check_process(self, postgres):
        check_isolation()
        if postgres.poll() is not None or any(
            path.is_symlink() or os.path.ismount(path) for path in (self.data, self.data.parent)
        ):
            raise RuntimeError("未确认独立 PostgreSQL 进程或数据目录")
        pid = (self.data / "postmaster.pid").read_text().splitlines()
        if len(pid) < 8 or (pid[0], pid[1], pid[3], pid[5], pid[7].strip()) != (
            str(postgres.pid), str(self.data), str(PORT), HOST, "ready"
        ):
            raise RuntimeError("拒绝非本次启动的 PostgreSQL 实例")

        if pid[4] != str(self.data.parent):
            raise RuntimeError("数据库套接字不属于本次验收")

    async def verified_settings(self, postgres):
        self.check_process(postgres)
        import asyncpg

        connection = await asyncpg.connect(
            host=HOST, port=PORT, database=self.database, user=self.user,
            password=self.password, ssl=False, timeout=3, command_timeout=3,
        )
        try:
            identity = await connection.fetchrow(
                "SELECT current_database(), current_user, current_setting('server_version_num')::int / 10000, "
                "host(inet_server_addr()), inet_server_port(), "
                "shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = current_database()"
            )
            expected = (self.database, self.user, 15, HOST, PORT, f"022:synthetic:{BATCH}:{self.database}")
            if identity is None or tuple(identity) != expected:
                raise RuntimeError("数据库身份、版本或合成批次不匹配")
        finally:
            await connection.close()
        return {
            "APP_ENV": "test", "PUBLIC_BASE_URL": ORIGIN, "JWT_SECRET": self.jwt_secret,
            "DB_HOST": HOST, "DB_PORT": str(PORT), "DB_NAME": self.database,
            "DB_USER": self.user, "DB_PASSWORD": self.password,
            "SECRET_BOX_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
            "ADMIN_INIT_PASSWORD": secrets.token_urlsafe(32), "COST_ALLOCATION_APP_URL": "",
        }


@contextmanager
def sandbox_config():
    check_isolation()
    with TemporaryDirectory(prefix="mcp-022-", dir="/dev/shm") as directory:
        yield Sandbox(Path(directory))


@asynccontextmanager
async def isolated_postgres():
    with sandbox_config() as box:
        root = box.data.parent
        env = {"HOME": str(root), "LANG": "C.UTF-8", "TZ": "Asia/Shanghai"}
        subprocess.run(
            [PG_BIN / "initdb", "-D", box.data, "--auth-local=peer", "--auth-host=scram-sha-256",
             "--encoding=UTF8", "--no-locale", "--no-sync"],
            env=env, check=True, timeout=30, stdout=subprocess.DEVNULL,
        )
        pg = subprocess.Popen(
            [PG_BIN / "postgres", "-D", box.data, "-h", HOST, "-p", str(PORT), "-k", root,
             "-c", "shared_buffers=16MB", "-c", "max_connections=20", "-c", "jit=off",
             "-c", "log_min_error_statement=panic", "-c", "timezone=Asia/Shanghai"],
            env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(15):
                while pg.poll() is None:
                    pid = box.data / "postmaster.pid"
                    if pid.exists() and pid.read_text().rstrip().endswith("ready"):
                        break
                    await asyncio.sleep(0.05)
            box.check_process(pg)
            subprocess.run(
                [PG_BIN / "psql", "-X", "-w", "-v", "ON_ERROR_STOP=1", "-h", root,
                 "-p", str(PORT), "-d", "postgres"],
                input=(f"CREATE ROLE {box.user} LOGIN PASSWORD '{box.password}';\n"
                       f"CREATE DATABASE {box.database} OWNER {box.user};\n"
                       f"COMMENT ON DATABASE {box.database} IS '022:synthetic:{BATCH}:{box.database}';\n"),
                env=env, text=True, check=True, timeout=15, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            yield box, await box.verified_settings(pg)
        finally:
            if pg.poll() is None:
                pg.send_signal(signal.SIGINT)
                try:
                    pg.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pg.kill()
                    pg.wait()
                    raise


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, **delta):
        from datetime import timedelta
        self.now += timedelta(**delta)


async def configure_database(box, owner, auditor_password):
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.core.db import Base
    from app.system.models import SystemLog
    from app.mcp import models
    from app.mcp.guard import TOOLS
    import fixtures

    tables = [model.__table__ for model in (*fixtures.PORTAL_TABLES, SystemLog)]
    access = os.getenv('MCP_STAGE') in ('access', 'tools')
    if access:
        from app.identity_switch.models import IdentitySwitchSession, IdentitySwitchSetting
        from app.users.models import RoleAiCapabilityGrant
        tables.extend(m.__table__ for m in (IdentitySwitchSession, IdentitySwitchSetting, RoleAiCapabilityGrant))
    async with owner.begin() as conn:
        await conn.exec_driver_sql(f'ALTER DATABASE {box.database} OWNER TO postgres')
        await conn.run_sync(Base.metadata.create_all, tables=tables)
        await conn.run_sync(models.Base.metadata.create_all)
        await conn.exec_driver_sql("CREATE UNIQUE INDEX mcp_prepare_once ON system_logs(trace_id) "
                                   "WHERE category='mcp' AND action='prepared'")
    async with async_sessionmaker(owner).begin() as db:
        await fixtures.seed(db)
        db.add_all(models.Control(name=name, enabled=True) for name in ('platform', *TOOLS))
        db.add(models.Client(id='test-client', name='合成客户端', redirects=['https://portal.test/cb'], active=True))
    async with owner.begin() as conn:
        await conn.exec_driver_sql(f"CREATE ROLE mcp_auditor LOGIN PASSWORD '{auditor_password}'")
        await conn.exec_driver_sql('GRANT SELECT ON system_logs TO mcp_auditor')
        await conn.exec_driver_sql(f'GRANT INSERT ON system_logs TO {box.user}')
        await conn.exec_driver_sql(f'GRANT USAGE ON SEQUENCE system_logs_id_seq TO {box.user}')
        await conn.exec_driver_sql("""CREATE FUNCTION invalidate_policy() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN UPDATE mcp_control SET version=version+1 WHERE name='platform'; RETURN NULL; END $$""")
        for model in fixtures.PORTAL_TABLES:
            await conn.exec_driver_sql(f'GRANT SELECT ON {model.__tablename__} TO {box.user}')
            await conn.exec_driver_sql(f'CREATE TRIGGER invalidate_policy BEFORE INSERT OR UPDATE OR DELETE '
                                       f'ON {model.__tablename__} FOR EACH STATEMENT EXECUTE FUNCTION invalidate_policy()')
        await conn.exec_driver_sql(f'GRANT SELECT ON {fixtures.TABLE} TO {box.user}')
        if access:
            await conn.exec_driver_sql('INSERT INTO app_identity_switch_settings (id) VALUES (1)')
            await conn.exec_driver_sql("SELECT setval('roles_id_seq', (SELECT max(id) FROM roles))")
            await conn.exec_driver_sql(f'GRANT SELECT, UPDATE ON app_identity_switch_settings, app_identity_switch_sessions TO {box.user}')
            await conn.exec_driver_sql(f'GRANT SELECT, INSERT, DELETE ON role_ai_capability_grants TO {box.user}')
            await conn.exec_driver_sql(f'GRANT INSERT, UPDATE ON roles, role_menus TO {box.user}')
            await conn.exec_driver_sql(f'GRANT DELETE ON role_menus TO {box.user}')
            await conn.exec_driver_sql(f'GRANT USAGE ON SEQUENCE roles_id_seq, role_menus_id_seq TO {box.user}')
        for table in models.Base.metadata.tables:
            await conn.exec_driver_sql(f'GRANT SELECT, INSERT, UPDATE ON {table} TO {box.user}')


async def verify_s256(verifier, challenge):
    import json
    worker = await asyncio.create_subprocess_exec(
        sys.executable, '-I', '-B', '-c',
        "import sys,json; sys.path.insert(0,'/opt/verification/linux-auth'); "
        "from authlib.oauth2.rfc7636.challenge import compare_s256_code_challenge; "
        "print(json.dumps(compare_s256_code_challenge(*json.load(sys.stdin))))",
        env={}, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        result, _ = await asyncio.wait_for(worker.communicate(json.dumps([verifier, challenge]).encode()), 4)
        return worker.returncode == 0 and result.strip() == b'true'
    finally:
        if worker.returncode is None:
            worker.kill()
            await worker.wait()


def install_access(app):
    from app.mcp import oauth, grants
    from app.mcp.guard import Denied, digest
    from fastapi.responses import JSONResponse
    proofs = {}

    def mock_feishu(client, external):
        proof = secrets.token_urlsafe(32)
        proofs[digest(proof)] = digest(client.cookies.get(oauth.COOKIE)), external
        client.cookies.set('__Host-feishu-proof', proof, domain='portal.test', path='/')

    def verify_feishu(request, session):
        binding = proofs.pop(digest(request.cookies.get('__Host-feishu-proof', '')), None)
        if binding and binding[0] == session and binding[1] in app.state.identities:
            return binding[1]

    app.state.mock_feishu = mock_feishu
    app.state.verify_feishu = verify_feishu
    app.state.verify_s256 = verify_s256
    app.add_exception_handler(Denied, grants.denied)
    app.include_router(oauth.router)
    app.include_router(grants.router)

    @app.middleware('http')
    async def protect(request, call_next):
        if request.url.scheme != 'https' or request.headers.get('host') not in ('portal.test', 'portal.test:443'):
            return JSONResponse({'error': 'invalid_request'}, 400)
        if request.url.path.startswith(('/oauth/', oauth.ME)):
            if len(request.url.query) > 4096 or len(await request.body()) > 16384:
                return JSONResponse({'error': 'invalid_request'}, 413)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response


@asynccontextmanager
async def application():
    async with isolated_postgres() as (box, settings):
        cert, key = box.issue_certificate()
        os.environ.update(settings)
        try:
            from fastapi import FastAPI
            from sqlalchemy import URL
            from sqlalchemy.ext.asyncio import create_async_engine
            from app.core.db import AsyncSessionLocal, engine
            from app.mcp.delivery import Delivery
            from app.mcp.guard import Guard
            import fixtures

            owner = create_async_engine(URL.create('postgresql+asyncpg', username='postgres', database=box.database,
                                        query={'host': str(box.data.parent), 'port': str(PORT)}), hide_parameters=True)
            try:
                audit_password = secrets.token_urlsafe(32)
                await configure_database(box, owner, audit_password)
                clock = Clock(fixtures.START)
                guard = Guard(AsyncSessionLocal, clock, ORIGIN, fixtures.policy)
                app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
                app.state.guard = guard
                us2 = (os.getenv('MCP_STAGE') == 'tools' and os.getenv('MCP_TEST_ROWS') == '022-S1-approved'
                       and os.getenv('MCP_TEST_US2') == 'S1')
                app.state.delivery = Delivery(guard, limit=3, bulk_limit=5 if us2 else None)
                app.state.identities = fixtures.IDENTITIES.copy()
                if os.getenv('MCP_STAGE') in ('access', 'tools'):
                    from app.identity_switch.middleware import IdentitySwitchMiddleware
                    from app.roles.router import router
                    AsyncSessionLocal.configure(info={'mcp_guard': guard})
                    access_app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
                    access_app.state = app.state
                    access_app.add_middleware(IdentitySwitchMiddleware)
                    access_app.include_router(router, prefix='/api/v1')
                    install_access(access_app)
                    if os.getenv('MCP_STAGE') == 'tools':
                        from app.mcp.transport import install
                        install(app)
                        if os.getenv('MCP_TEST_ROWS') == '022-S1-approved':
                            if BATCH != 'S1' or app.state.mcp.rows_enabled is not False:
                                raise RuntimeError('仅允许 S1 隔离明细验收')
                            app.state.mcp.rows_enabled = True
                    app.mount('/', access_app)
                try:
                    yield app, box, audit_password, cert, key
                finally:
                    await guard.shutdown()
            finally:
                await engine.dispose()
                await owner.dispose()
        finally:
            for name in settings:
                os.environ.pop(name, None)


@asynccontextmanager
async def listening(app, cert, key):
    import httpx
    import ssl
    import uvicorn

    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((HOST, 443))
        config = uvicorn.Config(app, host=HOST, port=443, access_log=False, log_config=None, ws='none',
                                ssl_certfile=str(cert), ssl_keyfile=str(key), proxy_headers=False)
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if task.done():
                        raise RuntimeError('HTTPS 启动失败')
                    await asyncio.sleep(0.01)
                async with httpx.AsyncClient(verify=ssl.create_default_context(cafile=str(cert)), trust_env=False) as client:
                    expected = 401 if hasattr(app.state, 'mcp') else 404
                    if (await client.get(ORIGIN + '/mcp')).status_code != expected:
                        raise RuntimeError('工具路由未按预期隔离')
            yield server
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, 5)


async def serve(check):
    async with application() as (app, box, _, cert, key):
        async with listening(app, cert, key) as server:
            print('022 Phase 2: HTTPS loopback ready, no query routes')
            if check:
                server.should_exit = True
            while not server.should_exit:
                await asyncio.sleep(0.1)
    for port in (443, PORT):
        with socket.socket() as sock:
            if sock.connect_ex((HOST, port)) == 0:
                raise RuntimeError('隔离服务未关闭')
    if box.data.parent.exists() or len(asyncio.all_tasks()) != 1:
        raise RuntimeError('隔离临时目录或任务未释放')
    print('022 Phase 2: HTTPS and PG stopped, no pending tasks')


if __name__ == '__main__':
    asyncio.run(serve(sys.argv[1:] == ['serve-check']))
