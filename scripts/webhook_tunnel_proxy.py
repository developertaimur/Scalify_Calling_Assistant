"""Local reverse proxy that exposes ONLY Retell webhook / tool / Custom LLM paths.

Bind: 127.0.0.1:18080
Forwards:
  POST /api/webhooks/retell
  POST /api/webhooks/telnyx/messaging
  POST /api/retell/tools/*
  GET  /llm-websocket/*  (WebSocket upgrade for optional GLM Custom LLM test agent)

Everything else returns 404. Does not terminate TLS (ngrok/Caddy/cloudflared do that).

Reads Content-Length and Transfer-Encoding: chunked bodies unchanged so
x-retell-signature verification can use the original raw bytes upstream.
"""

from __future__ import annotations

import select
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

UPSTREAM = "http://127.0.0.1:8000"
LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 18080
ALLOWED_PREFIXES = (
    "/api/webhooks/retell",
    "/api/webhooks/telnyx/messaging",
    "/api/retell/tools/",
    "/llm-websocket/",
)
_UPSTREAM_PARTS = urlparse(UPSTREAM)
UPSTREAM_HOST = _UPSTREAM_PARTS.hostname or "127.0.0.1"
UPSTREAM_PORT = _UPSTREAM_PARTS.port or (443 if _UPSTREAM_PARTS.scheme == "https" else 80)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        print(f"[webhook-proxy] {self.address_string()} {fmt % args}", flush=True)

    def _path_only(self) -> str:
        return self.path.split("?", 1)[0]

    def _allowed_http(self) -> bool:
        path = self._path_only()
        if path in {"/api/webhooks/retell", "/api/webhooks/telnyx/messaging"}:
            return True
        return path.startswith("/api/retell/tools/")

    def _allowed_ws(self) -> bool:
        return self._path_only().startswith("/llm-websocket/")

    def _read_chunked(self) -> bytes:
        chunks: list[bytes] = []
        while True:
            size_line = self.rfile.readline()
            if not size_line:
                break
            size_text = size_line.split(b";", 1)[0].strip()
            try:
                size = int(size_text, 16)
            except ValueError as exc:
                raise ValueError("Invalid chunk size") from exc
            if size == 0:
                while True:
                    line = self.rfile.readline()
                    if line in (b"\r\n", b"\n", b""):
                        break
                break
            chunk = self.rfile.read(size)
            chunks.append(chunk)
            self.rfile.read(2)
        return b"".join(chunks)

    def _read_body(self) -> bytes:
        encoding = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in encoding:
            return self._read_chunked()
        length_header = self.headers.get("Content-Length")
        if length_header is None or length_header == "":
            return b""
        length = int(length_header)
        if length < 0:
            raise ValueError("Negative Content-Length")
        return self.rfile.read(length) if length else b""

    def do_POST(self) -> None:  # noqa: N802
        if not self._allowed_http():
            self.send_error(404, "Not found")
            return
        try:
            body = self._read_body()
        except ValueError as exc:
            msg = b'{"message":"Bad request body encoding"}'
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            print(
                f"[webhook-proxy] body_read_error path={self._path_only()} detail={exc}",
                flush=True,
            )
            return

        headers = {
            "Content-Type": self.headers.get("Content-Type") or "application/json",
        }
        sig = self.headers.get("X-Retell-Signature") or self.headers.get("x-retell-signature")
        if sig:
            headers["X-Retell-Signature"] = sig
        path = self._path_only()
        print(
            "[webhook-proxy] forward "
            f"path={path} body_bytes={len(body)} "
            f"has_signature={bool(sig)} "
            f"transfer_encoding={(self.headers.get('Transfer-Encoding') or '')!r} "
            f"content_length={(self.headers.get('Content-Length') or '')!r}",
            flush=True,
        )
        req = Request(
            UPSTREAM + path,
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(req, timeout=30) as resp:
                payload = resp.read()
                self.send_response(resp.status)
                ctype = resp.headers.get("Content-Type")
                if ctype:
                    self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if payload:
                    self.wfile.write(payload)
                print(f"[webhook-proxy] upstream_status={resp.status}", flush=True)
        except HTTPError as exc:
            payload = exc.read()
            self.send_response(exc.code)
            self.send_header("Content-Type", exc.headers.get("Content-Type") or "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if payload:
                self.wfile.write(payload)
            print(f"[webhook-proxy] upstream_status={exc.code}", flush=True)
        except URLError as exc:
            msg = f'{{"message":"Upstream unavailable: {exc.reason}"}}'.encode()
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            print(f"[webhook-proxy] upstream_unavailable reason={exc.reason}", flush=True)

    def do_GET(self) -> None:  # noqa: N802
        upgrade = (self.headers.get("Upgrade") or "").lower()
        connection = (self.headers.get("Connection") or "").lower()
        if self._allowed_ws() and upgrade == "websocket" and "upgrade" in connection:
            self._proxy_websocket()
            return
        self.send_error(404, "Not found")

    def _proxy_websocket(self) -> None:
        """Bidirectional TCP tunnel after HTTP Upgrade for /llm-websocket/*."""
        path = self.path
        print(f"[webhook-proxy] websocket_upgrade path={self._path_only()}", flush=True)
        try:
            upstream = socket.create_connection((UPSTREAM_HOST, UPSTREAM_PORT), timeout=15)
        except OSError as exc:
            self.send_error(502, f"Upstream unavailable: {exc}")
            return

        try:
            req_lines = [f"GET {path} HTTP/1.1"]
            # Prefer upstream Host so FastAPI sees local origin; keep other upgrade headers.
            skip = {"host", "content-length"}
            req_lines.append(f"Host: {UPSTREAM_HOST}:{UPSTREAM_PORT}")
            for key, value in self.headers.items():
                if key.lower() in skip:
                    continue
                req_lines.append(f"{key}: {value}")
            raw = ("\r\n".join(req_lines) + "\r\n\r\n").encode("latin-1")
            upstream.sendall(raw)

            # Relay the upstream upgrade response, then shuttle frames.
            client = self.connection
            upstream.setblocking(False)
            client.setblocking(False)
            # First, block briefly to read response headers from upstream.
            upstream.settimeout(15)
            header_buf = b""
            while b"\r\n\r\n" not in header_buf:
                chunk = upstream.recv(4096)
                if not chunk:
                    break
                header_buf += chunk
            if b"\r\n\r\n" not in header_buf:
                self.send_error(502, "Upstream WebSocket handshake incomplete")
                upstream.close()
                return
            header_bytes, remainder = header_buf.split(b"\r\n\r\n", 1)
            status_line = header_bytes.split(b"\r\n", 1)[0]
            if b"101" not in status_line:
                client.sendall(header_buf if header_buf.endswith(b"\r\n\r\n") else header_buf + b"\r\n\r\n")
                upstream.close()
                print(f"[webhook-proxy] websocket_handshake_failed status={status_line!r}", flush=True)
                return

            client.sendall(header_bytes + b"\r\n\r\n" + remainder)
            upstream.setblocking(False)
            client.setblocking(False)
            print("[webhook-proxy] websocket_tunnel_open", flush=True)
            while True:
                readable, _, errored = select.select([client, upstream], [], [client, upstream], 60)
                if errored:
                    break
                if not readable:
                    continue
                if client in readable:
                    data = client.recv(65536)
                    if not data:
                        break
                    upstream.sendall(data)
                if upstream in readable:
                    data = upstream.recv(65536)
                    if not data:
                        break
                    client.sendall(data)
        except OSError as exc:
            print(f"[webhook-proxy] websocket_tunnel_error detail={exc}", flush=True)
        finally:
            try:
                upstream.close()
            except OSError:
                pass
            print("[webhook-proxy] websocket_tunnel_closed", flush=True)
            # BaseHTTPRequestHandler will try to finish; close client socket.
            try:
                self.close_connection = True
            except Exception:
                pass

    def do_PUT(self) -> None:  # noqa: N802
        self.send_error(404, "Not found")

    def do_PATCH(self) -> None:  # noqa: N802
        self.send_error(404, "Not found")

    def do_DELETE(self) -> None:  # noqa: N802
        self.send_error(404, "Not found")


def main() -> None:
    server = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), Handler)
    print(f"Webhook-only proxy on http://{LISTEN_HOST}:{LISTEN_PORT}", flush=True)
    print(f"Allowed: {ALLOWED_PREFIXES}", flush=True)
    print(f"Upstream: {UPSTREAM}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
