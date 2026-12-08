#!/usr/bin/env python3
"""Minimal HTTPS mock of the Proxmox VE REST API for Omni Molecule tests."""

from __future__ import annotations

import json
import ssl
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

VALID_TOKENS = frozenset(
    {
        "PVEAPIToken=omni@pve!provider=molecule-proxmox-secret",
        "PVEAPIToken=omni-cp@pve!provider=molecule-proxmox-cp-secret",
    }
)

NODES = (
    ("beelink-eq14-1", "10.0.10.1"),
    ("beelink-eq14-2", "10.0.10.2"),
    ("hp-prodesk-600-3", "10.0.10.3"),
    ("hp-prodesk-600-1", "10.0.10.4"),
)
NODE_NAMES = frozenset(name for name, _ in NODES)


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    """Threaded HTTPS server allowing immediate restart without TIME_WAIT bind errors."""

    allow_reuse_address = True
    daemon_threads = True


def build_nodes_payload() -> list[dict]:
    return [
        {
            "node": name,
            "status": "online",
            "type": "node",
            "cpu": 0.1,
            "maxcpu": 4,
            "mem": 4294967296,
            "maxmem": 17179869184,
            "disk": 10737418240,
            "maxdisk": 107374182400,
            "uptime": 86400,
            "id": f"node/{name}",
        }
        for name, _ in NODES
    ]


def build_cluster_status_payload() -> list[dict]:
    entries: list[dict] = [
        {
            "type": "cluster",
            "id": "cluster",
            "name": "homelab",
            "nodes": len(NODES),
            "quorate": 1,
            "version": 4,
        }
    ]
    for idx, (name, ip) in enumerate(NODES, start=1):
        entries.append(
            {
                "type": "node",
                "id": f"node/{name}",
                "name": name,
                "nodeid": idx,
                "online": 1,
                "local": 1 if idx == 1 else 0,
                "ip": ip,
                "level": "",
            }
        )
    return entries


def build_cluster_resources_payload(resource_type: str | None) -> list[dict]:
    entries: list[dict] = []
    for name, _ in NODES:
        entries.append(
            {
                "id": f"node/{name}",
                "type": "node",
                "node": name,
                "status": "online",
                "cpu": 0.1,
                "maxcpu": 4,
                "mem": 4294967296,
                "maxmem": 17179869184,
                "uptime": 86400,
            }
        )
        entries.append(
            {
                "id": f"storage/{name}/local-zfs",
                "type": "storage",
                "node": name,
                "storage": "local-zfs",
                "plugintype": "zfspool",
                "content": "images,rootdir",
                "status": "available",
                "disk": 107374182400,
                "maxdisk": 214748364800,
            }
        )
    if resource_type:
        return [entry for entry in entries if entry.get("type") == resource_type]
    return entries


class Handler(BaseHTTPRequestHandler):
    """Serve Proxmox VE REST API endpoints over HTTPS with token verification."""

    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:
        # Never log Authorization headers or token secrets.
        sys.stderr.write(f"[mock-proxmox] {self.address_string()} - {fmt % args}\n")

    def _send_json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json;charset=UTF-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _authorized(self) -> bool:
        return self.headers.get("Authorization") in VALID_TOKENS

    def _handle_get(self) -> None:
        if not self._authorized():
            self._send_json(401, {"data": None})
            return

        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/")
        query = parse_qs(parsed.query)

        if path == "/api2/json/version":
            self._send_json(200, {"data": {"version": "9.1.0", "release": "9.1", "repoid": "molecule"}})
            return

        if path == "/api2/json/nodes":
            self._send_json(200, {"data": build_nodes_payload()})
            return

        if path == "/api2/json/cluster/status":
            self._send_json(200, {"data": build_cluster_status_payload()})
            return

        if path == "/api2/json/cluster/resources":
            resource_type = (query.get("type") or [None])[0]
            self._send_json(200, {"data": build_cluster_resources_payload(resource_type)})
            return

        if path == "/api2/json/cluster/nextid":
            self._send_json(200, {"data": "80000"})
            return

        parts = [part for part in path.split("/") if part]
        if len(parts) >= 4 and parts[:3] == ["api2", "json", "nodes"]:
            node = parts[3]
            if node not in NODE_NAMES:
                self._send_json(404, {"data": None})
                return
            subpath = parts[4:]
            if subpath == ["qemu"]:
                self._send_json(200, {"data": []})
                return
            if subpath == ["storage"]:
                self._send_json(
                    200,
                    {
                        "data": [
                            {
                                "storage": "local-zfs",
                                "type": "zfspool",
                                "content": "images,rootdir",
                                "active": 1,
                                "enabled": 1,
                                "avail": 107374182400,
                                "total": 214748364800,
                                "used": 107374182400,
                            }
                        ]
                    },
                )
                return
            if subpath == ["network"]:
                self._send_json(200, {"data": [{"iface": "vmbr0", "type": "bridge", "active": 1}]})
                return
            if subpath == ["status"]:
                self._send_json(
                    200,
                    {
                        "data": {
                            "cpu": 0.1,
                            "cpuinfo": {"cpus": 4},
                            "memory": {"free": 12884901888, "total": 17179869184, "used": 4294967296},
                            "uptime": 86400,
                        }
                    },
                )
                return
            if len(subpath) == 3 and subpath[0] == "tasks" and subpath[2] == "status":
                self._send_json(200, {"data": {"status": "stopped", "exitstatus": "OK", "node": node}})
                return

        if path.startswith("/api2/json"):
            self._send_json(200, {"data": []})
            return

        self._send_json(404, {"data": None})

    def do_GET(self) -> None:
        self._handle_get()

    def do_HEAD(self) -> None:
        self._handle_get()


def main() -> int:
    if len(sys.argv) != 3:
        sys.stderr.write("Usage: mock_proxmox.py <cert_path> <key_path>\n")
        return 2
    cert_path, key_path = sys.argv[1], sys.argv[2]
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert_path, key_path)
    server = ReusableThreadingHTTPServer(("0.0.0.0", 8006), Handler)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
