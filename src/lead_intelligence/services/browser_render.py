"""Synthetic-only native browser harness with a bounded HTTP broker."""

import base64
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx

MAX_ASSET = 2 * 1024 * 1024
MAX_TOTAL = 12 * 1024 * 1024
MAX_HTML = 5 * 1024 * 1024
MAX_LINE = 12 * 1024 * 1024
MAX_REQUESTS = 30
RENDER_SECONDS = 45
ALLOWED_TYPES = {
    "script": {"application/javascript", "text/javascript", "application/ecmascript"},
    "stylesheet": {"text/css"},
    "fetch": {"application/json", "text/json", "text/plain", "text/html"},
    "xhr": {"application/json", "text/json", "text/plain", "text/html"},
}


class BrowserRenderError(ValueError):
    """Expected rendering rejection; never exposes child output or URLs."""


def browser_enabled():
    return (
        os.getenv("BLI_BROWSER_FALLBACK") == "1"
        and os.getenv("BLI_ENV") == "development"
    )


def allowed_request(source: str, url: str, method: str, resource: str) -> bool:
    if not isinstance(url, str) or len(url) > 2048 or method != "GET":
        return False
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        return False
    if "\\" in url or "#" in url:
        return False
    try:
        base, target = urlsplit(source), urlsplit(url)
        if (
            target.scheme != "https"
            or target.netloc != base.netloc
            or target.username is not None
            or target.password is not None
            or target.port not in (None, 443)
        ):
            return False
    except ValueError:
        return False
    if resource == "document":
        return url == source
    return resource in ALLOWED_TYPES


def _reply(content: bytes, content_type: str):
    return {"type": content_type, "body": base64.b64encode(content).decode("ascii")}


class RenderBroker:
    def __init__(self, source, html, client, deadline):
        self.source = source
        self.html = html.encode("utf-8")
        self.client = client
        self.deadline = deadline
        self.requests = 0
        self.total = 0
        self.document_served = False
        self.last_request = 0.0

    def reply(self, message):
        self.requests += 1
        if self.requests > MAX_REQUESTS or time.monotonic() >= self.deadline:
            raise BrowserRenderError("Browser request budget exceeded")
        url = message.get("url")
        method = message.get("method")
        resource = message.get("resource")
        if not isinstance(resource, str) or not allowed_request(
            self.source, url, method, resource
        ):
            return {"blocked": True}
        if resource == "document":
            if self.document_served or len(self.html) > MAX_HTML:
                return {"blocked": True}
            self.document_served = True
            self.total += len(self.html)
            return _reply(self.html, "text/html; charset=utf-8")
        delay = 0.5 - (time.monotonic() - self.last_request)
        if delay > 0:
            time.sleep(delay)
        remaining = self.deadline - time.monotonic()
        if remaining <= 0 or self.total >= MAX_TOTAL:
            raise BrowserRenderError("Browser download budget exceeded")
        self.last_request = time.monotonic()
        # No browser-supplied headers, cookies, credentials, POSTs or redirects.
        self.client.cookies.clear()
        try:
            with self.client.stream(
                "GET",
                url,
                headers={"Accept-Encoding": "identity", "Accept": "*/*"},
                follow_redirects=False,
                timeout=min(5.0, remaining),
            ) as response:
                media = response.headers.get("content-type", "").split(";", 1)[0]
                media = media.strip().lower()
                if (
                    response.status_code != 200
                    or media not in ALLOWED_TYPES[resource]
                    or response.headers.get("content-encoding", "identity").lower()
                    not in {"", "identity"}
                ):
                    return {"blocked": True}
                content = bytearray()
                for chunk in response.iter_raw():
                    self.total += len(chunk)
                    if (
                        time.monotonic() >= self.deadline
                        or self.total > MAX_TOTAL
                        or len(content) + len(chunk) > MAX_ASSET
                    ):
                        raise BrowserRenderError("Browser download budget exceeded")
                    content.extend(chunk)
                return _reply(bytes(content), media)
        except httpx.RequestError:
            return {"blocked": True}
        finally:
            self.client.cookies.clear()


def _command():
    child = Path(__file__).resolve().parents[3] / "browser_renderer/renderer.py"
    return [sys.executable, "-I", str(child)]


def _child_env():
    # Do not inherit application database credentials or API keys.
    allowed = {
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        "PATH",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "HOME",
        "LANG",
        "PLAYWRIGHT_BROWSERS_PATH",
    }
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


def render_html(source, html, client):
    if not browser_enabled():
        raise BrowserRenderError("Browser fallback is not enabled in development")
    if source != "https://directory.example.org/operators":
        raise BrowserRenderError(
            "Native browser is restricted to synthetic verification; "
            "network isolation is not yet verified"
        )
    # This runner is a synthetic development harness, not a security sandbox.
    if not isinstance(client._transport, httpx.MockTransport):
        raise BrowserRenderError("Native browser requires a synthetic HTTP transport")
    parts = urlsplit(source)
    source = urlunsplit(parts._replace(path=parts.path or "/"))
    deadline = time.monotonic() + RENDER_SECONDS
    broker = RenderBroker(source, html, client, deadline)
    try:
        process = subprocess.Popen(
            _command(),
            env=_child_env(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise BrowserRenderError("Browser renderer unavailable") from exc
    # Watchdog also interrupts a blocked pipe read/write.
    timer = threading.Timer(RENDER_SECONDS, process.kill)
    timer.start()
    try:
        assert process.stdin is not None and process.stdout is not None

        def send(message):
            process.stdin.write(json.dumps(message).encode("ascii") + b"\n")
            process.stdin.flush()

        send({"source": source})
        while time.monotonic() < deadline:
            line = process.stdout.readline(MAX_LINE + 1)
            if not line or len(line) > MAX_LINE:
                break
            message = json.loads(line)
            if not isinstance(message, dict):
                break
            if message.get("kind") == "request":
                send(broker.reply(message))
            elif message.get("kind") == "result" and broker.document_served:
                raw = base64.b64decode(message["body"], validate=True)
                if len(raw) <= MAX_HTML:
                    return raw.decode("utf-8")
                break
            else:
                break
        raise BrowserRenderError("Browser renderer failed or exceeded its deadline")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, BrowserRenderError):
            raise
        raise BrowserRenderError("Browser rendering failed safely") from exc
    finally:
        timer.cancel()
        if process.poll() is None:
            process.kill()
        try:
            process.wait(timeout=5)
            if process.stdin is not None:
                process.stdin.close()
            if process.stdout is not None:
                process.stdout.close()
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError("Native renderer cleanup failed") from exc
