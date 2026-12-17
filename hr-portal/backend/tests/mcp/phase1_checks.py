import asyncio
import base64
import hashlib
import importlib.util
import json
import os
import secrets
import socket
import ssl
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest.mock import patch

if __name__ != "__main__" or not sys.flags.isolated or not __debug__:
    raise SystemExit("请使用 run_phase1.sh")

sys.path.insert(0, str(Path(__file__).parent))
import sandbox

ROOT = Path("/opt/verification")
CONFIG = tomllib.loads(Path(__file__).with_name("pyproject.toml").read_text())


def preflight():
    with patch.object(subprocess, "run") as spawn:
        for key in ("MCP_TEST_SANDBOX", "DB_NAME", "SECRET_BOX_KEY"):
            with patch.dict(os.environ):
                if key == "MCP_TEST_SANDBOX":
                    del os.environ[key]
                else:
                    os.environ[key] = "synthetic"
                try:
                    sandbox.check_isolation()
                except RuntimeError as error:
                    assert ("合成验收标记" if key == "MCP_TEST_SANDBOX" else "禁止继承") in str(error)
                else:
                    raise AssertionError(key)
        spawn.assert_not_called()
    sandbox.check_isolation()
    assert sys.version_info[:2] == (3, 11)
    print("PASS 1/5: isolated Linux, clean configuration, synthetic marker")


def dependencies():
    from importlib.metadata import version

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    def child(group, directory, source, data=None):
        setup = f"import sys; sys.path.insert(0, '{ROOT / directory}')\n"
        setup += "from importlib.metadata import version\n"
        for pin in CONFIG["dependency-groups"][group]:
            package, expected = pin.split("==")
            setup += f"assert version({package!r}) == {expected!r}\n"
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", setup + source], env={}, check=True,
            input=json.dumps(data), text=True, stdout=subprocess.PIPE, timeout=10,
        )
        return result.stdout

    assert not importlib.util.find_spec("authlib")
    assert [version(p) for p in ("fastapi", "httpx", "cryptography")] == ["0.114.2", "0.27.2", "43.0.3"]
    app = FastAPI()

    @app.post("/probe")
    def probe(data: dict):
        return json.loads(child("oauth-worker", "linux-auth", """
import json
from authlib.oauth2.rfc6749.grants import AuthorizationCodeGrant
from authlib.oauth2.rfc7636.challenge import compare_s256_code_challenge
print(json.dumps(compare_s256_code_challenge(*json.load(sys.stdin))))
""", [data["verifier"], data["challenge"]]))

    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    with TestClient(app, base_url=sandbox.ORIGIN) as client:
        for value, expected in ((verifier, True), (secrets.token_urlsafe(48), False)):
            response = client.post("/probe", json={"verifier": value, "challenge": challenge})
            assert response.status_code == 200 and response.json() is expected
    child("reference-client", "linux-sdk", """
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
""")
    print("PASS 2/5: separate Authlib S256 accept/reject, SDK imports and version pins")


async def transport():
    import httpx

    versions = CONFIG["tool"]["mcp-acceptance"]
    cli = ["node", ROOT / "client/inspector-linux/node_modules/@modelcontextprotocol/inspector/clients/launcher/build/index.js", "--cli"]
    for command, expected in ((["node"], "v" + versions["node"]), (cli, versions["inspector"].split("@")[-1])):
        assert subprocess.check_output([*command, "--version"], text=True, timeout=10).strip() == expected
    methods = []

    async def handle(reader, writer):
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            if headers.startswith(b"GET /health "):
                status = b"204 No Content"
            else:
                size = next(int(h.split(b":")[1]) for h in headers.lower().splitlines()
                            if h.startswith(b"content-length:"))
                assert 0 < size <= 16384
                methods.append(json.loads(await reader.readexactly(size))["method"])
                status = b"503 Service Unavailable"
            writer.write(b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
        finally:
            writer.close()

    with sandbox.sandbox_config() as box:
        cert, key = box.issue_certificate()
        assert key.stat().st_mode & 0o777 == 0o600
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(cert, key)
        trusted = ssl.create_default_context(cafile=str(cert))
        async with await asyncio.start_server(handle, sandbox.HOST, 0, ssl=server) as listener:
            port = listener.sockets[0].getsockname()[1]
            origin = f"{sandbox.ORIGIN}:{port}"
            async with httpx.AsyncClient(verify=trusted, trust_env=False) as client:
                assert (await client.get(origin + "/health")).status_code == 204
            for host, context in (("wrong.test", trusted), ("portal.test", ssl.create_default_context())):
                try:
                    await asyncio.open_connection(sandbox.HOST, port, ssl=context, server_hostname=host)
                except ssl.SSLCertVerificationError:
                    continue
                raise AssertionError("unexpected TLS acceptance")
            process = await asyncio.create_subprocess_exec(
                *cli, "--server-url", origin + "/probe", "--transport", "http", "--method", "tools/list",
                "--stored-auth-only", "--connect-timeout", "3000",
                env={**os.environ, "NODE_EXTRA_CA_CERTS": str(cert)},
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            try:
                out, err = await asyncio.wait_for(process.communicate(), 15)
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            assert process.returncode != 0 and b"503" in out + err and methods == ["initialize"]
    assert not cert.exists() and not key.exists()
    print("PASS 3/5: HTTPS 204, wrong name/untrusted rejected, Inspector initialize -> 503")


async def database():
    import asyncpg

    def released():
        assert not list(Path("/dev/shm").iterdir())
        with socket.socket() as sock:
            assert sock.connect_ex((sandbox.HOST, sandbox.PORT)) != 0

    async def connect(box):
        return await asyncpg.connect(host=sandbox.HOST, port=sandbox.PORT, user=box.user,
                                     database=box.database, password=box.password, ssl=False,
                                     timeout=3, command_timeout=3)

    async with sandbox.isolated_postgres() as (box, settings):
        assert settings["APP_ENV"] == "test" and sandbox.BATCH == "S1"
        connection = await connect(box)
        try:
            role = await connection.fetchrow(
                "SELECT current_setting('TimeZone'), rolsuper, rolcreatedb, rolcreaterole "
                "FROM pg_roles WHERE rolname = current_user"
            )
            assert tuple(role) == ("Asia/Shanghai", False, False, False)
        finally:
            await connection.close()
    released()
    print("PASS 4/5: PG15 S1, timezone, limited role, normal cleanup")

    verify = sandbox.Sandbox.verified_settings

    async def wrong_batch(box, pg):
        box.check_process(pg)
        connection = await connect(box)
        try:
            await connection.execute(f"COMMENT ON DATABASE {box.database} IS '022:synthetic:S2:{box.database}'")
        finally:
            await connection.close()
        return await verify(box, pg)

    with patch.object(sandbox.Sandbox, "verified_settings", wrong_batch):
        try:
            async with sandbox.isolated_postgres():
                raise AssertionError("unexpected S2 acceptance")
        except RuntimeError as error:
            assert "批次不匹配" in str(error)
    released()
    print("PASS 5/5: PG15 S2 rejected before application import, exception cleanup")


async def main():
    preflight()
    sys.path.insert(0, str(ROOT / "linux-portal"))
    dependencies()
    await transport()
    await database()
    sandbox.check_isolation()


asyncio.run(main())
