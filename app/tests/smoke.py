"""Launch a disposable web app and exercise it with Chromium."""

import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
import psycopg
from cryptography.fernet import Fernet
from PIL import Image
from psycopg import sql
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from scripts.migrate import migrate
    from scripts.seed import seed

    dsn = os.environ["TEST_DATABASE_URL"]
    schema = "smoke_" + uuid4().hex
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    url = "http://localhost:" + port
    probe_url = "http://127.0.0.1:" + port
    password = secrets.token_urlsafe(22)
    with TemporaryDirectory() as tmp, psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            migrate(conn, "up")
            seed(conn, password, "012345", "a" * 32)
            Image.new("RGB", (16, 16), "teal").save(Path(tmp) / "sample.jpg")
            conn.execute("""INSERT INTO attendances(organization_id,user_id,device_id,type,recorded_at,selfie_key,token_window)
                SELECT u.organization_id,u.id,d.id,'CHECK_IN',date_trunc('minute',now())-interval '3 hours','sample.jpg',1
                FROM users u JOIN devices d ON u.organization_id=d.organization_id WHERE u.role='EMPLOYEE'""")
            env = {
                **os.environ,
                "DATABASE_URL": make_conninfo(dsn, options="-csearch_path=" + schema),
                "HOST": "127.0.0.1",
                "PORT": port,
                "PUBLIC_ORIGIN": url,
                "STORAGE_DRIVER": "local",
                "LOCAL_STORAGE_DIR": tmp,
                "SELFIE_RETENTION_DAYS": "0",
                "JWT_SECRET": secrets.token_urlsafe(44),
                "APP_ENCRYPTION_KEY": Fernet.generate_key().decode(),
            }
            server = subprocess.Popen(
                [sys.executable, "src/main.py", "--log-level", "WARNING"], cwd=ROOT, env=env
            )
            try:
                with httpx.Client(trust_env=False) as client:
                    for _ in range(100):
                        if server.poll() is not None:
                            raise RuntimeError("Web process exited")
                        try:
                            if client.get(probe_url + "/health").status_code == 200:
                                break
                        except httpx.ConnectError:
                            pass
                        time.sleep(0.15)
                    else:
                        raise RuntimeError("Web service not ready")
                subprocess.run(
                    [
                        "node",
                        "node_modules/@playwright/test/cli.js",
                        "test",
                        "--config",
                        "tests/playwright.config.mjs",
                    ],
                    cwd=ROOT,
                    env={
                        **os.environ,
                        "SMOKE_URL": url,
                        "SMOKE_PASSWORD": password,
                        "SMOKE_DEVICE_CODE": "DEMO-01",
                        "SMOKE_DEVICE_SECRET": "a" * 32,
                    },
                    check=True,
                )
            finally:
                server.terminate()
                server.wait(timeout=12)
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    main()
