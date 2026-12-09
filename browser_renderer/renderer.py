"""Synthetic native rendering child; HTTP is supplied by a mock broker."""

import base64
import json
import sys

from playwright.sync_api import sync_playwright

MAX_MESSAGE = 12 * 1024 * 1024
MAX_HTML = 5 * 1024 * 1024


def send(message):
    print(json.dumps(message, ensure_ascii=True), flush=True)


def receive():
    line = sys.stdin.buffer.readline(MAX_MESSAGE + 1)
    if not line or len(line) > MAX_MESSAGE:
        raise RuntimeError("Invalid broker response")
    return json.loads(line)


def main():
    source = receive()["source"]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            chromium_sandbox=True,
            proxy={"server": "http://127.0.0.1:1", "bypass": "<-loopback>"},
        )
        try:
            context = browser.new_context(
                accept_downloads=False,
                service_workers="block",
                permissions=[],
            )

            def intercept(route):
                req = route.request
                send(
                    {
                        "kind": "request",
                        "url": req.url,
                        "method": req.method,
                        "resource": req.resource_type,
                    }
                )
                reply = receive()
                if reply.get("blocked"):
                    route.abort()
                    return
                route.fulfill(
                    status=200,
                    content_type=reply["type"],
                    body=base64.b64decode(reply["body"], validate=True),
                )

            context.route("**/*", intercept)
            context.route_web_socket("**/*", lambda ws: ws.close())
            page = context.new_page()
            page.goto(source, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(3500)
            if page.url != source:
                raise RuntimeError("Unexpected navigation")
            html = page.content().encode("utf-8")
            if len(html) > MAX_HTML:
                raise RuntimeError("Rendered document exceeds limit")
            send({"kind": "result", "body": base64.b64encode(html).decode("ascii")})
        finally:
            browser.close()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        send({"kind": "error"})
        sys.exit(1)
