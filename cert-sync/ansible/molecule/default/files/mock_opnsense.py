#!/usr/bin/env python3
"""Minimal HTTPS mock of the OPNsense trust and webgui restart API for Molecule tests."""

import base64
import json
import os
import shutil
import ssl
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE_DIR = sys.argv[1]
ACTIVE_CERT = os.path.join(STATE_DIR, "opnsense-active.crt")
ACTIVE_KEY = os.path.join(STATE_DIR, "opnsense-active.key")
STAGED_CERT = os.path.join(STATE_DIR, "opnsense-staged.crt")
STAGED_KEY = os.path.join(STATE_DIR, "opnsense-staged.key")
CERT_UUID = "54e4f3fa-dd89-424b-aa5b-7c1b2fb8b09c"
EXPECTED_AUTH = "Basic " + base64.b64encode(b"molecule-opn-key:molecule-opn-secret").decode("ascii")


class DynamicTLSServer(ThreadingHTTPServer):
    def __init__(self, server_address, handler_cls, initial_cert, initial_key):
        super().__init__(server_address, handler_cls)
        self.ctx_lock = threading.Lock()
        self.ssl_ctx = self._build_ctx(initial_cert, initial_key)

    @staticmethod
    def _build_ctx(cert_path, key_path):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert_path, key_path)
        return ctx

    def reload_tls(self, cert_path, key_path):
        new_ctx = self._build_ctx(cert_path, key_path)
        with self.ctx_lock:
            self.ssl_ctx = new_ctx

    def process_request_thread(self, request, client_address):
        with self.ctx_lock:
            ctx = self.ssl_ctx
        try:
            tls_sock = ctx.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            self.close_request(request)
            return
        super().process_request_thread(tls_sock, client_address)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write(f"[mock-opnsense] {self.address_string()} - {fmt % args}\n")

    def send_json(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        return self.headers.get("Authorization") == EXPECTED_AUTH

    def do_GET(self):
        if not self.authorized():
            self.send_json(401, {"status": "unauthorized"})
            return
        if self.path == f"/api/trust/cert/get/{CERT_UUID}":
            self.send_json(200, {"cert": {"descr": "router.test"}})
            return
        self.send_json(404, {"status": "not found"})

    def do_POST(self):
        if not self.authorized():
            self.send_json(401, {"status": "unauthorized"})
            return
        if self.path == f"/api/trust/cert/set/{CERT_UUID}":
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            cert = payload.get("cert", {})
            if cert.get("action") != "import" or not cert.get("crt_payload") or not cert.get("prv_payload"):
                self.send_json(400, {"result": "failed"})
                return
            if cert["crt_payload"].count("BEGIN CERTIFICATE") != 1:
                self.send_json(
                    500,
                    {
                        "errorMessage": "Only a single certificate is allowed",
                        "errorTitle": "Certificate error",
                        "errorLevel": "error",
                    },
                )
                return
            with open(STAGED_CERT, "w", encoding="utf-8") as fh:
                fh.write(cert["crt_payload"])
            with open(STAGED_KEY, "w", encoding="utf-8") as fh:
                fh.write(cert["prv_payload"])
            self.send_json(200, {"result": "saved"})
            return
        if self.path == "/api/core/service/restart/webgui":
            if os.path.exists(STAGED_CERT) and os.path.exists(STAGED_KEY):
                shutil.copyfile(STAGED_CERT, ACTIVE_CERT)
                shutil.copyfile(STAGED_KEY, ACTIVE_KEY)
                self.server.reload_tls(ACTIVE_CERT, ACTIVE_KEY)
            self.send_json(200, {"status": "ok"})
            return
        self.send_json(404, {"status": "not found"})


def main():
    server = DynamicTLSServer(("0.0.0.0", 443), Handler, ACTIVE_CERT, ACTIVE_KEY)
    server.serve_forever()


if __name__ == "__main__":
    main()
