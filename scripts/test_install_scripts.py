#!/usr/bin/env python3
"""Stdlib-only tests for scripts/install.sh using a local loopback HTTP fixture."""

from __future__ import annotations

import hashlib
import http.server
import io
import json
import os
import subprocess
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
INSTALL_SH = ROOT / "scripts" / "install.sh"


def _make_tar_gz(entries: list[tuple[str, bytes, int, str]]) -> bytes:
    """entries: list of (name, data, mode, kind) where kind in ('reg', 'symlink')."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data, mode, kind in entries:
            ti = tarfile.TarInfo(name=name)
            ti.mode = mode
            if kind == "symlink":
                ti.type = tarfile.SYMTYPE
                ti.linkname = data.decode("utf-8")
                tf.addfile(ti)
            else:
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def _make_test_installer(dest: Path, base_url: str) -> Path:
    """Create a test-only transformed copy pointing at loopback HTTP (no production HTTP switch)."""
    src = INSTALL_SH.read_text(encoding="utf-8")
    patched = (
        src.replace('API_BASE="https://api.github.com/repos/${REPO_OWNER}/${REPO_NAME}"', f'API_BASE="{base_url}/api"')
        .replace('WEB_BASE="https://github.com/${REPO_OWNER}/${REPO_NAME}"', f'WEB_BASE="{base_url}/web"')
        .replace("--proto '=https' --proto-redir '=https' --tlsv1.2", "--proto '=http' --proto-redir '=http'")
    )
    out = dest / "install_test.sh"
    out.write_text(patched, encoding="utf-8")
    os.chmod(out, 0o755)
    return out


class _FixtureServer:
    def __init__(self, routes: dict[str, tuple[int, bytes]]) -> None:
        self.routes = routes
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                status, body = outer.routes.get(self.path, (404, b'{"message":"Not Found"}'))
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:
                return

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> str:
        self.thread.start()
        return f"http://127.0.0.1:{self.port}"

    def __exit__(self, *args: Any) -> None:
        self.server.shutdown()
        self.server.server_close()


class InstallScriptTests(unittest.TestCase):
    def test_help_and_usage_errors(self) -> None:
        r = subprocess.run(["sh", str(INSTALL_SH), "--help"], text=True, capture_output=True, check=False)
        self.assertEqual(r.returncode, 0)
        self.assertIn("JChess Desktop Installer", r.stdout)

        for bad_args in (
            ["--unknown-flag"],
            ["--version"],
            ["--prefix", "/usr"],
            ["--version", "not-a-semver"],
            ["--uninstall", "--upgrade"],
        ):
            r_bad = subprocess.run(["sh", str(INSTALL_SH), *bad_args], text=True, capture_output=True, check=False)
            self.assertEqual(r_bad.returncode, 2, f"expected exit 2 for {bad_args}, got {r_bad.returncode}")

    def test_unsupported_env_termux_and_windows(self) -> None:
        env = os.environ.copy()
        env["TERMUX_VERSION"] = "0.118"
        r = subprocess.run(["sh", str(INSTALL_SH)], env=env, text=True, capture_output=True, check=False)
        self.assertEqual(r.returncode, 3)

        with tempfile.TemporaryDirectory() as td:
            fake_bin = Path(td) / "bin"
            fake_bin.mkdir()
            uname = fake_bin / "uname"
            uname.write_text("#!/bin/sh\necho MINGW64_NT-10.0\n", encoding="utf-8")
            os.chmod(uname, 0o755)
            env2 = os.environ.copy()
            env2.pop("TERMUX_VERSION", None)
            env2["PATH"] = f"{fake_bin}:{env2.get('PATH', '')}"
            r2 = subprocess.run(["sh", str(INSTALL_SH)], env=env2, text=True, capture_output=True, check=False)
            self.assertEqual(r2.returncode, 3)
            self.assertIn("POSIX-only", r2.stderr)
            self.assertIn("jchess-windows-x86_64.zip", r2.stderr)

    def test_prerelease_404_exits_4_with_zero_writes(self) -> None:
        with tempfile.TemporaryDirectory() as td, _FixtureServer({}) as base_url:
            base = Path(td)
            inst = _make_test_installer(base, base_url)
            prefix = base / "prefix"
            r = subprocess.run(
                ["sh", str(inst), "--prefix", str(prefix)],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(r.returncode, 4)
            self.assertFalse(prefix.exists())

    def test_tampered_checksum_and_malicious_tar_rejected(self) -> None:
        asset = "jchess-linux-x86_64.tar.gz"
        good_tar = _make_tar_gz([("./jchess-desktop", b"#!/bin/sh\necho ok\n", 0o755, "reg")])
        bad_symlink_tar = _make_tar_gz(
            [
                ("./jchess-desktop", b"#!/bin/sh\necho ok\n", 0o755, "reg"),
                ("./evil", b"/etc/passwd", 0o777, "symlink"),
            ]
        )
        rel_json = json.dumps(
            {"tag_name": "v0.1.0", "draft": False, "prerelease": False, "assets": [{"name": asset}, {"name": "SHA256SUMS.txt"}]}
        ).encode("utf-8")

        # 1. Tampered checksum
        routes_tamper = {
            "/api/releases/latest": (200, rel_json),
            f"/web/releases/download/v0.1.0/{asset}": (200, good_tar),
            "/web/releases/download/v0.1.0/SHA256SUMS.txt": (200, f"{'0' * 64}  {asset}\n".encode()),
        }
        with tempfile.TemporaryDirectory() as td, _FixtureServer(routes_tamper) as base_url:
            base = Path(td)
            inst = _make_test_installer(base, base_url)
            prefix = base / "prefix"
            r = subprocess.run(["sh", str(inst), "--prefix", str(prefix)], text=True, capture_output=True, check=False)
            self.assertEqual(r.returncode, 1)
            self.assertFalse((prefix / "bin" / "jchess").exists())

        # 2. Malicious symlink member in tar (even with valid SHA-256)
        sym_sha = hashlib.sha256(bad_symlink_tar).hexdigest()
        routes_sym = {
            "/api/releases/latest": (200, rel_json),
            f"/web/releases/download/v0.1.0/{asset}": (200, bad_symlink_tar),
            "/web/releases/download/v0.1.0/SHA256SUMS.txt": (200, f"{sym_sha}  {asset}\n".encode()),
        }
        with tempfile.TemporaryDirectory() as td, _FixtureServer(routes_sym) as base_url:
            base = Path(td)
            inst = _make_test_installer(base, base_url)
            prefix = base / "prefix"
            r = subprocess.run(["sh", str(inst), "--prefix", str(prefix)], text=True, capture_output=True, check=False)
            self.assertEqual(r.returncode, 1)
            self.assertFalse((prefix / "bin" / "jchess").exists())

    def test_install_upgrade_launch_and_uninstall_preserve_user_data(self) -> None:
        asset = "jchess-linux-x86_64.tar.gz"
        bin_v1 = (
            b"#!/bin/sh\n"
            b"printf 'v1|%s|%s|%s|%s\\n' \"$JCHESS_DB_PATH\" \"$JCHESS_ASSETS_DIR\" \"$JCHESS_OPENINGS_PATH\" \"$JCHESS_HELPER_PATH\"\n"
        )
        bin_v2 = (
            b"#!/bin/sh\n"
            b"printf 'v2|%s|%s|%s|%s\\n' \"$JCHESS_DB_PATH\" \"$JCHESS_ASSETS_DIR\" \"$JCHESS_OPENINGS_PATH\" \"$JCHESS_HELPER_PATH\"\n"
        )
        tar_v1 = _make_tar_gz(
            [
                ("./jchess-desktop", bin_v1, 0o755, "reg"),
                ("./assets/openings/names.tsv", b"A00\tTest\te4\n", 0o644, "reg"),
                ("./assets/openings/edges.tsv", b"e2e4\n", 0o644, "reg"),
                ("./scripts/desktop_host_helper.py", b"# helper\n", 0o644, "reg"),
            ]
        )
        tar_v2 = _make_tar_gz(
            [
                ("./jchess-desktop", bin_v2, 0o755, "reg"),
                ("./assets/openings/names.tsv", b"A00\tTest\te4\n", 0o644, "reg"),
                ("./assets/openings/edges.tsv", b"e2e4\n", 0o644, "reg"),
                ("./scripts/desktop_host_helper.py", b"# helper v2\n", 0o644, "reg"),
            ]
        )
        sha_v1 = hashlib.sha256(tar_v1).hexdigest()
        sha_v2 = hashlib.sha256(tar_v2).hexdigest()

        def _rel(tag: str) -> bytes:
            return json.dumps(
                {"tag_name": tag, "draft": False, "prerelease": False, "assets": [{"name": asset}, {"name": "SHA256SUMS.txt"}]}
            ).encode("utf-8")

        routes: dict[str, tuple[int, bytes]] = {
            "/api/releases/latest": (200, _rel("v0.1.0")),
            f"/web/releases/download/v0.1.0/{asset}": (200, tar_v1),
            "/web/releases/download/v0.1.0/SHA256SUMS.txt": (200, f"{sha_v1}  {asset}\n".encode()),
            f"/web/releases/download/v0.2.0/{asset}": (200, tar_v2),
            "/web/releases/download/v0.2.0/SHA256SUMS.txt": (200, f"{sha_v2}  {asset}\n".encode()),
        }

        with tempfile.TemporaryDirectory() as td, _FixtureServer(routes) as base_url:
            base = Path(td)
            inst = _make_test_installer(base, base_url)
            prefix = base / "prefix"
            xdg_data = base / "xdg_data"
            other_cwd = base / "other_cwd"
            other_cwd.mkdir()

            env = os.environ.copy()
            env["HOME"] = str(base / "home")
            env["XDG_DATA_HOME"] = str(xdg_data)
            env.pop("JCHESS_DB_PATH", None)
            env.pop("JCHESS_ASSETS_DIR", None)
            env.pop("JCHESS_OPENINGS_PATH", None)
            env.pop("JCHESS_HELPER_PATH", None)

            # Install v0.1.0
            r1 = subprocess.run(["sh", str(inst), "--prefix", str(prefix)], env=env, text=True, capture_output=True, check=False)
            self.assertEqual(r1.returncode, 0, r1.stderr)

            # Create sentinel user DB
            user_db = xdg_data / "jchess" / "jchess_state.db"
            user_db.parent.mkdir(parents=True, exist_ok=True)
            user_db.write_text("USER_SENTINEL_DB", encoding="utf-8")

            # Launch wrapper from a different CWD
            run1 = subprocess.run([str(prefix / "bin" / "jchess")], cwd=other_cwd, env=env, text=True, capture_output=True, check=True)
            self.assertTrue(run1.stdout.startswith(f"v1|{user_db}|"))

            # --check should return 0 (up to date)
            chk1 = subprocess.run(["sh", str(inst), "--prefix", str(prefix), "--check"], env=env, text=True, capture_output=True, check=False)
            self.assertEqual(chk1.returncode, 0)

            # Publish v0.2.0 -> --check returns 10 -> --upgrade swaps atomically
            routes["/api/releases/latest"] = (200, _rel("v0.2.0"))
            chk2 = subprocess.run(["sh", str(inst), "--prefix", str(prefix), "--check"], env=env, text=True, capture_output=True, check=False)
            self.assertEqual(chk2.returncode, 10)

            r2 = subprocess.run(["sh", str(inst), "--prefix", str(prefix), "--upgrade"], env=env, text=True, capture_output=True, check=False)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            run2 = subprocess.run([str(prefix / "bin" / "jchess")], cwd=other_cwd, env=env, text=True, capture_output=True, check=True)
            self.assertTrue(run2.stdout.startswith(f"v2|{user_db}|"))
            self.assertEqual(user_db.read_text(encoding="utf-8"), "USER_SENTINEL_DB")

            # --uninstall removes managed files, preserves user DB
            ru = subprocess.run(["sh", str(inst), "--prefix", str(prefix), "--uninstall"], env=env, text=True, capture_output=True, check=False)
            self.assertEqual(ru.returncode, 0, ru.stderr)
            self.assertFalse((prefix / "bin" / "jchess").exists())
            self.assertFalse((prefix / "lib" / "jchess").exists())
            self.assertEqual(user_db.read_text(encoding="utf-8"), "USER_SENTINEL_DB")


if __name__ == "__main__":
    unittest.main()
