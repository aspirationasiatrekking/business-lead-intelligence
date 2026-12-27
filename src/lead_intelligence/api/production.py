"""Explicit production HTTP policy and compiled frontend hosting."""

import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI
from starlette.datastructures import MutableHeaders
from starlette.responses import FileResponse, JSONResponse
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_BODY_BYTES = 16 * 1024
MAX_CAMPAIGN_IMPORT_BODY_BYTES = 5 * 1024 * 1024
CAMPAIGN_IMPORT_PATH = re.compile(
    r"^/api/v1/email-campaigns/[0-9a-fA-F-]{36}/import(?:/preview)?$"
)


@dataclass(frozen=True, slots=True)
class ProductionConfig:
    enabled: bool = False
    frontend_dir: Path = Path("frontend/dist")

    @classmethod
    def load(cls) -> "ProductionConfig":
        mode = os.getenv("BLI_ENV", "development")
        if mode not in {"development", "production"}:
            raise ValueError("BLI_ENV must be development or production")
        return cls(
            enabled=mode == "production",
            frontend_dir=Path(os.getenv("BLI_FRONTEND_DIR", "frontend/dist")),
        )

    def validate(self, origin: str, development_http: bool) -> None:
        if not self.enabled:
            return
        host = urlsplit(origin).hostname
        if (
            development_http
            or urlsplit(origin).scheme != "https"
            or host in {None, "localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("Production requires an explicit public HTTPS origin")
        if (
            not (self.frontend_dir / "index.html").is_file()
            or not (self.frontend_dir / "assets").is_dir()
        ):
            raise ValueError("Production requires a compiled frontend")


class SecurityMiddleware:
    """Bound request bodies before parsing and apply browser security headers."""

    def __init__(self, app: ASGIApp, *, production: bool = False) -> None:
        self.app = app
        self.production = production

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def secured_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Permissions-Policy"] = (
                    "camera=(), microphone=(), geolocation=()"
                )
                if scope["path"].startswith("/api/"):
                    headers["Cache-Control"] = "no-store"
                if self.production:
                    headers["Strict-Transport-Security"] = "max-age=31536000"
                    headers["Content-Security-Policy"] = (
                        "default-src 'none'; script-src 'self'; style-src 'self'; "
                        "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
                        "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
                    )
            await send(message)

        async def reject(status: int) -> None:
            response = JSONResponse(
                {"code": "invalid_request_body", "message": "Invalid request body"},
                status_code=status,
            )
            await response(scope, receive, secured_send)

        if scope["method"] in {"POST", "PATCH", "PUT", "DELETE"}:
            body_limit = (
                MAX_CAMPAIGN_IMPORT_BODY_BYTES
                if scope["method"] == "POST"
                and CAMPAIGN_IMPORT_PATH.fullmatch(scope["path"])
                else MAX_BODY_BYTES
            )
            lengths = [v for k, v in scope["headers"] if k == b"content-length"]
            if lengths:
                if len(lengths) != 1 or not lengths[0].isdigit():
                    await reject(400)
                    return
                if len(lengths[0]) > 10 or int(lengths[0]) > body_limit:
                    await reject(413)
                    return
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > body_limit:
                    await reject(413)
                    return
                body.extend(chunk)
                if not message.get("more_body", False):
                    break
            delivered = False

            async def replay() -> Message:
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {
                        "type": "http.request",
                        "body": bytes(body),
                        "more_body": False,
                    }
                return await receive()

            await self.app(scope, replay, secured_send)
            return
        await self.app(scope, receive, secured_send)


def mount_frontend(app: FastAPI, directory: Path) -> None:
    """Serve only build assets and explicitly known client-side routes."""
    directory = directory.resolve()
    app.mount("/assets", StaticFiles(directory=directory / "assets"), name="assets")

    async def index() -> FileResponse:
        return FileResponse(
            directory / "index.html", headers={"Cache-Control": "no-store"}
        )

    # Unknown API URLs remain API errors, never HTML fallback responses.
    for path in (
        "/",
        "/extract",
        "/jobs",
        "/jobs/{job_id}",
        "/exports",
        "/campaigns",
        "/employees",
        "/password",
    ):
        app.add_api_route(path, index, methods=["GET"], include_in_schema=False)

    if (directory / "favicon.svg").is_file():

        async def favicon() -> FileResponse:
            return FileResponse(directory / "favicon.svg")

        app.add_api_route(
            "/favicon.svg", favicon, methods=["GET"], include_in_schema=False
        )
