#!/usr/bin/env python3
"""RAM-only SOPS hybrid post-quantum age key agent with pinentry-mac UX."""

from __future__ import annotations

import argparse
import fcntl
import os
from pathlib import Path
import pty
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import termios
import time

AGE_DIR = Path.home() / ".config" / "sops" / "age"
KEYS_AGE_FILE = AGE_DIR / "keys.txt.age"
SOCK_PATH = AGE_DIR / "agent.sock"
LOCK_PATH = AGE_DIR / "agent.lock"

PINENTRY_BIN = shutil.which("pinentry-mac") or "/opt/homebrew/bin/pinentry-mac"
AGE_BIN = shutil.which("age") or "/opt/homebrew/bin/age"
AGE_KEYGEN_BIN = shutil.which("age-keygen") or "/opt/homebrew/bin/age-keygen"

DEFAULT_IDLE_TTL = int(os.environ.get("SOPS_AGE_AGENT_IDLE_TTL", "3600"))
DEFAULT_MAX_TTL = int(os.environ.get("SOPS_AGE_AGENT_MAX_TTL", "14400"))


def _assuan_escape(text: str) -> str:
    """Percent-escape characters reserved by the Assuan protocol."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _assuan_unescape(text: str) -> str:
    """Decode percent-escaped bytes returned by Assuan D lines."""
    return re.sub(
        r"%([0-9A-Fa-f]{2})",
        lambda match: chr(int(match.group(1), 16)),
        text,
    )


def _query_agent(command: bytes) -> bytes | None:
    """Send a single command to the running Unix socket agent if reachable."""
    if not SOCK_PATH.exists():
        return None
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(5.0)
        sock.connect(str(SOCK_PATH))
        sock.sendall(command)
        chunks: list[bytes] = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
        return b"".join(chunks)
    except (ConnectionRefusedError, FileNotFoundError, ConnectionResetError, BrokenPipeError, OSError):
        return None
    finally:
        sock.close()


def _prompt_pinentry(error_msg: str | None = None) -> str | None:
    """Prompt for the age passphrase using pinentry-mac over Assuan."""
    proc = subprocess.Popen(
        [PINENTRY_BIN, "--no-global-grab"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    assert proc.stdin is not None and proc.stdout is not None
    greeting = proc.stdout.readline()
    if not greeting.startswith("OK"):
        proc.kill()
        proc.wait()
        raise RuntimeError(f"Unexpected pinentry-mac greeting: {greeting!r}")

    def send(cmd: str) -> list[str]:
        proc.stdin.write(cmd + "\n")
        proc.stdin.flush()
        lines: list[str] = []
        while True:
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError("pinentry-mac closed stdout unexpectedly")
            line = line.rstrip("\r\n")
            lines.append(line)
            if line == "OK" or line.startswith("OK ") or line.startswith("ERR "):
                return lines

    try:
        send("SETTITLE SOPS Age Key")
        send(f"SETDESC {_assuan_escape('Enter passphrase to unlock ~/.config/sops/age/keys.txt.age in RAM')}")
        send("SETPROMPT Passphrase:")
        if error_msg:
            send(f"SETERROR {_assuan_escape(error_msg)}")
        resp = send("GETPIN")
        send("BYE")
    finally:
        proc.stdin.close()
        proc.wait()

    last = resp[-1] if resp else "ERR unknown"
    if last.startswith("ERR "):
        return None
    secret_parts = [_assuan_unescape(line[2:]) for line in resp if line.startswith("D ")]
    return "".join(secret_parts)


def _decrypt_keys_with_pty(passphrase: str) -> tuple[bool, bytes, str]:
    """Decrypt keys.txt.age in memory by feeding the passphrase over a controlling PTY."""
    master_fd, slave_fd = pty.openpty()
    attrs = termios.tcgetattr(slave_fd)
    attrs[3] &= ~termios.ECHO
    termios.tcsetattr(slave_fd, termios.TCSANOW, attrs)

    def setup_ctty() -> None:
        os.setsid()
        fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)

    env = {key: val for key, val in os.environ.items() if key != "AGE_PASSPHRASE"}
    proc = subprocess.Popen(
        [AGE_BIN, "-d", str(KEYS_AGE_FILE)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        preexec_fn=setup_ctty,
        close_fds=True,
        pass_fds=(slave_fd,),
        env=env,
    )
    os.close(slave_fd)

    buf = b""
    sent = False
    deadline = time.monotonic() + 10.0
    try:
        while time.monotonic() < deadline and proc.poll() is None:
            readable, _, _ = select.select([master_fd], [], [], 0.05)
            if master_fd in readable:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                if not sent and b":" in buf:
                    os.write(master_fd, passphrase.encode("utf-8") + b"\n")
                    sent = True
                    buf = b""
            elif sent:
                break
        out, err = proc.communicate(timeout=10)
    finally:
        os.close(master_fd)

    return proc.returncode == 0, out, err.decode("utf-8", errors="replace").strip()


def _spawn_daemon(key_bytes: bytes) -> None:
    """Launch the detached RAM-only daemon and transfer the secret key over an anonymous pipe."""
    r_fd, w_fd = os.pipe()
    os.set_inheritable(r_fd, True)
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--daemon-fd", str(r_fd)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        pass_fds=(r_fd,),
        close_fds=True,
        start_new_session=True,
    )
    os.close(r_fd)
    try:
        view = memoryview(key_bytes)
        total = 0
        while total < len(key_bytes):
            total += os.write(w_fd, view[total:])
    finally:
        os.close(w_fd)

    for _ in range(250):
        if _query_agent(b"PING\n") == b"PONG\n":
            return
        time.sleep(0.02)
    raise RuntimeError("Timed out waiting for sops-age-key daemon socket")


def _ensure_unlocked() -> bytes:
    """Return the decrypted age identity from RAM, prompting via pinentry-mac if locked."""
    if not KEYS_AGE_FILE.exists():
        raise FileNotFoundError(f"Missing encrypted age identity file: {KEYS_AGE_FILE}")

    resp = _query_agent(b"GET\n")
    if resp is not None and resp.startswith(b"OK\n"):
        return resp[3:]

    AGE_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(AGE_DIR, 0o700)
    lock_fd = os.open(LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        resp = _query_agent(b"GET\n")
        if resp is not None and resp.startswith(b"OK\n"):
            return resp[3:]

        error_msg: str | None = None
        for _attempt in range(3):
            passphrase = _prompt_pinentry(error_msg=error_msg)
            if passphrase is None:
                raise SystemExit(1)
            ok, plaintext, err = _decrypt_keys_with_pty(passphrase)
            passphrase = ""
            if ok and b"AGE-SECRET-KEY-" in plaintext:
                _spawn_daemon(plaintext)
                return plaintext
            error_msg = err or "Failed to decrypt age key file, please try again."

        raise SystemExit(1)
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


def _run_daemon(pipe_fd: int) -> int:
    """Serve decrypted age identity from RAM over a user-private Unix socket."""
    key_chunks: list[bytes] = []
    try:
        while True:
            chunk = os.read(pipe_fd, 65536)
            if not chunk:
                break
            key_chunks.append(chunk)
    finally:
        os.close(pipe_fd)

    key_buf = bytearray(b"".join(key_chunks))
    key_chunks.clear()
    if not key_buf:
        return 1

    AGE_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(AGE_DIR, 0o700)
    os.umask(0o077)
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    running = True

    def stop_handler(_signum: int, _frame: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)

    try:
        srv.bind(str(SOCK_PATH))
        os.chmod(SOCK_PATH, 0o600)
        srv.listen(32)
        srv.setblocking(False)

        now = time.monotonic()
        last_used = now
        max_deadline = now + DEFAULT_MAX_TTL

        while running:
            now = time.monotonic()
            if now >= max_deadline or (now - last_used) >= DEFAULT_IDLE_TTL:
                break
            readable, _, _ = select.select([srv], [], [], 1.0)
            if srv not in readable:
                continue
            try:
                conn, _ = srv.accept()
            except BlockingIOError:
                continue
            try:
                conn.settimeout(2.0)
                cmd = conn.recv(64).strip()
                if cmd == b"PING":
                    conn.sendall(b"PONG\n")
                elif cmd == b"GET":
                    last_used = time.monotonic()
                    conn.sendall(b"OK\n" + bytes(key_buf))
                elif cmd == b"LOCK":
                    conn.sendall(b"OK\n")
                    running = False
                else:
                    conn.sendall(b"ERR unknown command\n")
            finally:
                conn.close()
    finally:
        for idx in range(len(key_buf)):
            key_buf[idx] = 0
        srv.close()
        try:
            SOCK_PATH.unlink()
        except FileNotFoundError:
            pass
    return 0


def main() -> int:
    """Run CLI entrypoint for SOPS_AGE_KEY_CMD and agent management."""
    parser = argparse.ArgumentParser(description="RAM-only SOPS PQ age key agent")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--unlock", action="store_true", help="Unlock key into RAM daemon without printing it")
    group.add_argument("--lock", action="store_true", help="Lock and clear RAM daemon")
    group.add_argument("--status", action="store_true", help="Print agent lock status")
    group.add_argument("--pubkey", action="store_true", help="Print the public age recipient")
    group.add_argument("--daemon-fd", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.daemon_fd is not None:
        return _run_daemon(args.daemon_fd)

    if args.lock:
        _query_agent(b"LOCK\n")
        return 0

    if args.status:
        print("unlocked" if _query_agent(b"PING\n") == b"PONG\n" else "locked")
        return 0

    if env_key := os.environ.get("SOPS_AGE_KEY", ""):
        key_bytes = env_key.encode("utf-8")
    else:
        key_bytes = _ensure_unlocked()

    if args.unlock:
        return 0

    if args.pubkey:
        pub = subprocess.check_output([AGE_KEYGEN_BIN, "-y"], input=key_bytes)
        sys.stdout.buffer.write(pub)
        return 0

    sys.stdout.buffer.write(key_bytes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
