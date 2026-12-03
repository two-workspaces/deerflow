"""Run the DeerFlow Gateway on one dual-stack socket. uvicorn --host :: makes an IPv6-only
socket through asyncio, and Railway reaches a service over IPv4 too (our Honcho template never
went healthy that way); --host 0.0.0.0 would drop the IPv6 private network the web service
uses. A socket with IPV6_V6ONLY off takes both. Flags as in upstream's docker-compose.
Once the Gateway answers /health, /tmp/railway-ready marks it started: from then on a crash is
left to Railway's restart policy instead of the notice page."""
import os
import socket
import threading
import time
import urllib.request

import uvicorn

port = int(os.environ.get("PORT", "8001"))
sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
sock.bind(("::", port))


def mark_ready() -> None:
    while True:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as r:
                if r.status == 200:
                    open("/tmp/railway-ready", "w").close()
                    return
        except OSError:
            pass
        time.sleep(2)


threading.Thread(target=mark_ready, daemon=True).start()
config = uvicorn.Config("app.gateway.app:app", workers=1, timeout_graceful_shutdown=10)
uvicorn.Server(config).run(sockets=[sock])
