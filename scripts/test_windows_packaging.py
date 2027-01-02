#!/usr/bin/env python3
"""Static audit & rendering tests for Windows Inno Setup installer and winget/Scoop manifests."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path

import render_windows_manifests as rwm

ROOT = Path(__file__).resolve().parent.parent


class WindowsPackagingTests(unittest.TestCase):
    def test_inno_setup_script_enforces_per_user_python_and_data_preservation(self) -> None:
        iss_path = ROOT / "packaging" / "windows" / "jchess.iss"
        self.assertTrue(iss_path.is_file(), "Missing packaging/windows/jchess.iss")
        text = iss_path.read_text(encoding="utf-8")

        self.assertIn("PrivilegesRequired=lowest", text)
        self.assertIn(r"DefaultDirName={localappdata}\Programs\JChess", text)
        self.assertRegex(text, r"AppId=\{\{[0-9A-F-]{36}\}")
        self.assertIn("ArchitecturesAllowed=x64compatible", text)
        self.assertIn("ArchitecturesInstallIn64BitMode=x64compatible", text)
        self.assertIn(r"UninstallDisplayIcon={app}\{#MyAppExeName}", text)
        self.assertIn(r"SetupIconFile={#RepoRoot}\pkg\app_desktop\jchess.ico", text)
        self.assertTrue((ROOT / "pkg" / "app_desktop" / "jchess.ico").is_file())
        self.assertIn(r'Name: "{userprograms}\JChess\JChess"', text)
        # Must ship bundled Python 3.12 runtime alongside app, assets, helper & notices
        self.assertIn(r'Source: "{#StageDir}\python\*"', text)
        self.assertIn(r'DestDir: "{app}\python"', text)
        self.assertIn(r'Source: "{#StageDir}\README-WINDOWS.txt"', text)

        # Must NEVER delete user data in %LOCALAPPDATA%\jchess or %APPDATA%\jchess
        low_lines = [ln.strip().lower() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith(";")]
        for ln in low_lines:
            if ln.startswith("type:") or "[installdelete]" in ln:
                self.assertNotIn("{localappdata}\\jchess", ln)
                self.assertNotIn("{userappdata}\\jchess", ln)
                self.assertNotIn("jchess_state.db", ln)
        self.assertNotIn("[installdelete]", "\n".join(low_lines))

    def test_render_manifests_deterministic_and_validates_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake_exe = root / "jchess-0.1.0-windows-x86_64-setup.exe"
            fake_zip = root / "jchess-windows-x86_64.zip"
            fake_exe.write_bytes(b"MZ_FAKE_INSTALLER_BYTES")
            fake_zip.write_bytes(b"PK_FAKE_PORTABLE_ZIP_BYTES")
            exp_exe_sha = hashlib.sha256(fake_exe.read_bytes()).hexdigest().upper()
            exp_zip_sha = hashlib.sha256(fake_zip.read_bytes()).hexdigest().lower()

            out1 = root / "out1"
            out2 = root / "out2"
            rc1 = rwm.main([
                "render_windows_manifests.py",
                "--version", "0.1.0",
                "--installer", str(fake_exe),
                "--zip", str(fake_zip),
                "--out", str(out1),
            ])
            rc2 = rwm.main([
                "render_windows_manifests.py",
                "--version", "0.1.0",
                "--installer", str(fake_exe),
                "--zip", str(fake_zip),
                "--out", str(out2),
            ])
            self.assertEqual(rc1, 0)
            self.assertEqual(rc2, 0)

            winget_dir = out1 / "winget" / "JingYongLee" / "JChess" / "0.1.0"
            inst_yaml = (winget_dir / "JingYongLee.JChess.installer.yaml").read_text(encoding="utf-8")
            self.assertIn(f"InstallerSha256: {exp_exe_sha}", inst_yaml)
            self.assertIn("https://github.com/JingYongLee/jchess/releases/download/v0.1.0/jchess-0.1.0-windows-x86_64-setup.exe", inst_yaml)
            self.assertNotRegex(inst_yaml, r"__[A-Z0-9_]+__")

            scoop_raw = (out1 / "scoop" / "jchess.json").read_text(encoding="utf-8")
            scoop_obj = json.loads(scoop_raw)
            self.assertEqual(scoop_obj["version"], "0.1.0")
            self.assertEqual(scoop_obj["architecture"]["64bit"]["hash"], exp_zip_sha)
            self.assertEqual(
                scoop_obj["architecture"]["64bit"]["url"],
                "https://github.com/JingYongLee/jchess/releases/download/v0.1.0/jchess-windows-x86_64.zip",
            )
            self.assertEqual(
                scoop_raw,
                (out2 / "scoop" / "jchess.json").read_text(encoding="utf-8"),
            )

            # Reject bad version / bad hash
            with self.assertRaises(ValueError):
                rwm.render_manifests(
                    version="0.1",
                    installer_sha256=exp_exe_sha,
                    zip_sha256=exp_zip_sha,
                    out_dir=root / "bad_v",
                )
            with self.assertRaises(ValueError):
                rwm.render_manifests(
                    version="0.1.0",
                    installer_sha256="not-a-sha",
                    zip_sha256=exp_zip_sha,
                    out_dir=root / "bad_sha",
                )

    def test_inno_setup_action_pins_https_and_sha256(self) -> None:
        action = (ROOT / ".github" / "actions" / "setup-inno-setup" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("https://github.com/jrsoftware/issrc/releases/download/", action)
        self.assertTrue(re.search(r"[0-9a-f]{64}", action), "setup-inno-setup must pin a 64-hex SHA-256")


if __name__ == "__main__":
    unittest.main()
