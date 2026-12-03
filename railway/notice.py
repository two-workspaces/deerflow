"""Serve a notice instead of the DeerFlow Gateway when a variable is wrong, so the deploy
settles and the deployer sees what to fix. /health answers 200 (Railway's healthcheck);
everything else, including /health/ready that the web service asks before each page, gets
503 with the message, which the web service shows as the page."""
import html
import json
import os
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    MSG = Path("/tmp/railway-notice.txt").read_text().strip()
except OSError:
    MSG = ""
MSG = MSG or "The Gateway stopped while starting. Its deploy logs on Railway say why."
PAGE = f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>DeerFlow needs a setting</title>
<style>body{{font:16px/1.55 system-ui,sans-serif;max-width:40rem;margin:4rem auto;padding:0 1rem;color:#222}}
@media (prefers-color-scheme:dark){{body{{background:#111;color:#ddd}}}}</style>
<h1>DeerFlow isn't running yet</h1><p>{html.escape(MSG)}</p>
<p>In Railway, open the <b>Gateway</b> service, go to <b>Variables</b>, fix the value and
redeploy it. Its deploy logs say the same.</p>"""


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def do_GET(self):
        if self.path.split("?")[0] == "/health":
            return self._send(200, json.dumps({"status": "needs configuration", "detail": MSG}), "application/json")
        if self.path.startswith("/api/"):
            return self._send(503, json.dumps({"detail": MSG}), "application/json")
        self._send(503, PAGE, "text/html; charset=utf-8")

    do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_GET

    def log_message(self, *a):
        pass


class Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


print(f"railway: serving the notice page on port {os.environ.get('PORT', '8001')}: {MSG}", flush=True)
Server(("::", int(os.environ.get("PORT", "8001"))), H).serve_forever()
