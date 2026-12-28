"""Temporary test-only entrypoint. Never start this on the production service."""
import os
import secrets
import tempfile
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import FTPHandler
from pyftpdlib.servers import FTPServer

TEST_SUPABASE = "https://nvywzhunitujqjojfsft.supabase.co"

if os.environ.get("OMA_TESTBED") != "1":
    raise RuntimeError("Explicit testbed mode required")
if os.environ.get("SUPABASE_URL", "").rstrip("/") != TEST_SUPABASE:
    raise RuntimeError("Only the isolated Supabase testbed is permitted")

if not os.environ.get("SUPABASE_SERVICE_ROLE_KEY"):
    app = FastAPI(title="OMA testbed — setup required", docs_url=None, redoc_url=None)
    @app.get("/health")
    def health():
        return {"success": False, "status": "testbed_credentials_required"}
    @app.post("/upload-image")
    @app.post("/upload-only")
    def unavailable():
        raise HTTPException(503, "Testbed setup incomplete")
else:
    public_url = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
    if not public_url.startswith("https://"):
        raise RuntimeError("Testbed public HTTPS URL required")
    root = tempfile.TemporaryDirectory(prefix="oma-testbed-")
    Path(root.name, "Sample").mkdir()
    # FTP is real loopback TCP, using an ephemeral directory and generated
    # credentials. It cannot reach or overwrite the production FTP server.
    password = secrets.token_urlsafe(32)
    authorizer = DummyAuthorizer()
    authorizer.add_user("oma-testbed", password, root.name, perm="elradfmw")
    handler = type("TestFTPHandler", (FTPHandler,), {"authorizer": authorizer})
    ftp_server = FTPServer(("127.0.0.1", 0), handler)
    port = ftp_server.socket.getsockname()[1]
    os.environ.update({
        "FTP_HOST": "127.0.0.1",
        "FTP_PORT": str(port),
        "FTP_USER": "oma-testbed",
        "FTP_PASSWORD": password,
        "FTP_BASE_DIR": "",
        "FTP_SAMPLE_DIR": "Sample",
        "BASE_URL": public_url,
    })
    from main import app
    app.mount("/Sample", StaticFiles(directory=Path(root.name, "Sample")), name="test-images")
    threading.Thread(target=ftp_server.serve_forever, kwargs={"timeout": 0.2, "handle_exit": False}, daemon=True).start()
