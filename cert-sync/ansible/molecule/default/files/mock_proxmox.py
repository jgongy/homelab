#!/usr/bin/env python3
"""Minimal HTTPS mock of the Proxmox VE node certificate API for Molecule tests."""

import json
import os
import ssl
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE_PATH = sys.argv[1]
CERT_PATH = sys.argv[2]
KEY_PATH = sys.argv[3]
EXPECTED_AUTH = "PVEAPIToken=cert-sync@pve!tls=molecule-pve-secret"

STATE_LOCK = threading.Lock()
DEFAULT_FP = "00:" * 31 + "00"


def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def save_state(state):
    with open(STATE_PATH, "w", encoding="utf-8") as fh:
        json.dump(state, fh)


def cert_fingerprint(pem_data):
    out = subprocess.check_output(
        ["openssl", "x509", "-noout", "-fingerprint", "-sha256"],
        input=pem_data.encode("utf-8"),
        stderr=subprocess.STDOUT,
    ).decode("utf-8")
    return out.split("=", 1)[1].strip().upper()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write(f"[mock-proxmox] {self.address_string()} - {fmt % args}\n")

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
            self.send_json(401, {"data": None})
            return
        parts = self.path.strip("/").split("/")
        if len(parts) == 6 and parts[:3] == ["api2", "json", "nodes"] and parts[4:] == ["certificates", "info"]:
            node = parts[3]
            with STATE_LOCK:
                fp = load_state().get(node, DEFAULT_FP)
            self.send_json(200, {"data": [{"filename": "pveproxy-ssl.pem", "fingerprint": fp}]})
            return
        self.send_json(404, {"data": None})

    def do_POST(self):
        if not self.authorized():
            self.send_json(401, {"data": None})
            return
        parts = self.path.strip("/").split("/")
        if len(parts) == 6 and parts[:3] == ["api2", "json", "nodes"] and parts[4:] == ["certificates", "custom"]:
            node = parts[3]
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if payload.get("force") != 1 or payload.get("restart") != 1 or not payload.get("certificates") or not payload.get("key"):
                self.send_json(400, {"errors": "invalid custom certificate payload"})
                return
            fp = cert_fingerprint(payload["certificates"])
            with STATE_LOCK:
                state = load_state()
                state[node] = fp
                save_state(state)
            self.send_json(200, {"data": []})
            return
        self.send_json(404, {"data": None})


def main():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERT_PATH, KEY_PATH)
    server = ThreadingHTTPServer(("0.0.0.0", 8006), Handler)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
