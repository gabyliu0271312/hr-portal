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
