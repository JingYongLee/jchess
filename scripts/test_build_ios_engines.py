#!/usr/bin/env python3
"""Unit tests for scripts/build_ios_engines.py (stdlib-only)."""

from __future__ import annotations

import contextlib
import io
import json
import plistlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import build_ios_engines

VALID_PRIVACY_XML = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
    b'"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
    b'<plist version="1.0">\n'
    b"<dict>\n"
    b"  <key>NSPrivacyTracking</key><false/>\n"
    b"</dict>\n"
    b"</plist>\n"
)


def _write_ipa(path: Path, entries: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path


class BuildIosEnginesTests(unittest.TestCase):
    def test_verify_flavor_licenses_real_manifests(self) -> None:
        mit_engines = build_ios_engines.verify_flavor_licenses("appstore_mit")
        self.assertEqual(mit_engines, ["patricia"])
        sideload_engines = build_ios_engines.verify_flavor_licenses("sideload_full")
        self.assertEqual(sideload_engines, ["patricia", "stockfish", "berserk", "plentychess", "lc0"])

    def test_verify_flavor_licenses_rejects_non_mit_engine_in_appstore_mit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            native_dir = Path(td)
            (native_dir / "patricia.json").write_text(json.dumps({"license": "GPL-3.0"}), encoding="utf-8")
            (native_dir / "onnxruntime_ios.json").write_text(json.dumps({"license": "MIT"}), encoding="utf-8")
            with (
                mock.patch.object(build_ios_engines, "NATIVE_DIR", native_dir),
                self.assertRaisesRegex(RuntimeError, "refuses non-MIT engine"),
            ):
                build_ios_engines.verify_flavor_licenses("appstore_mit")

    def test_verify_flavor_licenses_rejects_non_mit_onnxruntime(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            native_dir = Path(td)
            (native_dir / "patricia.json").write_text(json.dumps({"license": "MIT"}), encoding="utf-8")
            (native_dir / "onnxruntime_ios.json").write_text(json.dumps({"license": "Apache-2.0"}), encoding="utf-8")
            with (
                mock.patch.object(build_ios_engines, "NATIVE_DIR", native_dir),
                self.assertRaisesRegex(RuntimeError, "onnxruntime_ios.json must be MIT"),
            ):
                build_ios_engines.verify_flavor_licenses("appstore_mit")

    def test_appstore_mit_ipa_static_linking_passes_with_zero_embedded_frameworks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ipa = _write_ipa(
                Path(td) / "JChess-AppStoreMit.ipa",
                {
                    "Payload/JChess.app/JChess": b"macho-static-patricia-and-ort",
                    "Payload/JChess.app/PrivacyInfo.xcprivacy": VALID_PRIVACY_XML,
                    "Payload/JChess.app/Info.plist": b"<plist/>",
                },
            )
            build_ios_engines.verify_ipa_flavor_compliance(ipa, "appstore_mit")

    def test_appstore_mit_ipa_rejects_nested_dynamic_frameworks(self) -> None:
        for fw in ("JChessPatricia.framework", "UnexpectedThirdParty.framework"):
            with self.subTest(fw=fw), tempfile.TemporaryDirectory() as td:
                ipa = _write_ipa(
                    Path(td) / "JChess-AppStoreMit.ipa",
                    {
                        "Payload/JChess.app/PrivacyInfo.xcprivacy": VALID_PRIVACY_XML,
                        f"Payload/JChess.app/Frameworks/{fw}/bin": b"dylib",
                    },
                )
                with self.assertRaisesRegex(RuntimeError, "non-allowlisted framework"):
                    build_ios_engines.verify_ipa_flavor_compliance(ipa, "appstore_mit")

    def test_appstore_mit_ipa_rejects_gpl_framework_markers(self) -> None:
        for marker in build_ios_engines.GPL_IOS_FRAMEWORK_MARKERS:
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as td:
                ipa = _write_ipa(
                    Path(td) / "JChess-AppStoreMit.ipa",
                    {
                        "Payload/JChess.app/PrivacyInfo.xcprivacy": VALID_PRIVACY_XML,
                        f"Payload/JChess.app/Frameworks/{marker}/bin": b"dylib",
                    },
                )
                with self.assertRaises(RuntimeError):
                    build_ios_engines.verify_ipa_flavor_compliance(ipa, "appstore_mit")

    def test_appstore_mit_ipa_rejects_disallowed_weight_and_model_extensions(self) -> None:
        for ext in (".nnue", ".pb.gz", ".nn", ".bin", ".onnx", ".ONNX"):
            with self.subTest(ext=ext), tempfile.TemporaryDirectory() as td:
                ipa = _write_ipa(
                    Path(td) / "JChess-AppStoreMit.ipa",
                    {
                        "Payload/JChess.app/PrivacyInfo.xcprivacy": VALID_PRIVACY_XML,
                        f"Payload/JChess.app/assets/model{ext}": b"weights",
                    },
                )
                with self.assertRaisesRegex(RuntimeError, "disallowed engine/weight artifacts"):
                    build_ios_engines.verify_ipa_flavor_compliance(ipa, "appstore_mit")

    def test_ipa_requires_privacy_manifest_and_valid_xml(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing_ipa = _write_ipa(
                Path(td) / "missing.ipa",
                {
                    "Payload/JChess.app/JChess": b"macho",
                },
            )
            with self.assertRaisesRegex(RuntimeError, "missing Payload/<App>.app/PrivacyInfo.xcprivacy"):
                build_ios_engines.verify_ipa_flavor_compliance(missing_ipa, "appstore_mit")

            bad_xml_ipa = _write_ipa(
                Path(td) / "bad.ipa",
                {
                    "Payload/JChess.app/PrivacyInfo.xcprivacy": b"<plist><unclosed",
                },
            )
            with self.assertRaisesRegex(RuntimeError, "invalid PrivacyInfo.xcprivacy XML"):
                build_ios_engines.verify_ipa_flavor_compliance(bad_xml_ipa, "appstore_mit")

    def test_patch_patricia_sources_and_exit_grep_gate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src"
            (src / "fathom/src").mkdir(parents=True)
            # Mirror real Patricia 5.1 CRLF line endings in bitboard.h and position.h
            (src / "bitboard.h").write_text(
                'default:\r\n  printf("Unexpected error!\\n");\r\n  exit(1);\r\n',
                encoding="utf-8",
                newline="",
            )
            (src / "position.h").write_text(
                'default:\r\n  printf("Error parsing FEN: %s\\n", f.c_str());\r\n  std::exit(1);\r\n'
                'default:\r\n  print_board(position);\r\n  std::exit(1);\r\n',
                encoding="utf-8",
                newline="",
            )
            (src / "fathom/src/tbprobe.c").write_text(
                'if (data == NULL) {\n  fprintf(stderr, "Could not map %s%s into memory.\\n", name, suffix);\n'
                '  exit(EXIT_FAILURE);\n}\n'
                'if (!pieceEntry || !pawnEntry) {\n  fprintf(stderr, "Out of memory.\\n");\n'
                '  exit(EXIT_FAILURE);\n}\n',
                encoding="utf-8",
                newline="",
            )

            # Negative control: unpatched sources MUST fail the grep gate loudly
            with self.assertRaisesRegex(RuntimeError, "Reachable exit\\(\\)/std::exit\\(\\)"):
                build_ios_engines.verify_patricia_no_exit_calls(src)

            patched = build_ios_engines.patch_patricia_sources_for_ios(src)
            self.assertEqual(patched, 5)
            # Patched sources must pass the grep gate cleanly
            build_ios_engines.verify_patricia_no_exit_calls(src)
            self.assertIn("return;", (src / "bitboard.h").read_text(encoding="utf-8"))
            self.assertIn('return "";', (src / "position.h").read_text(encoding="utf-8"))
            self.assertIn("close_tb(fd); return NULL;", (src / "fathom/src/tbprobe.c").read_text(encoding="utf-8"))
            self.assertIn("return false;", (src / "fathom/src/tbprobe.c").read_text(encoding="utf-8"))

            # Negative control 2: injecting a stray exit() in search.h must still fail the gate
            (src / "search.h").write_text("void oops() { std::exit(2); }\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "search\\.h"):
                build_ios_engines.verify_patricia_no_exit_calls(src)

    def test_write_framework_plist_parameterized_version_and_platform(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for sdk, expected_platform in (("iphoneos", "iPhoneOS"), ("iphonesimulator", "iPhoneSimulator")):
                with self.subTest(sdk=sdk):
                    plist_path = Path(td) / f"Info-{sdk}.plist"
                    build_ios_engines._write_framework_plist(
                        plist_path,
                        "JChessPatricia",
                        "io.github.jingyonglee.jchess.patricia",
                        "5.1",
                        sdk,
                    )
                    parsed = plistlib.loads(plist_path.read_bytes())
                    self.assertEqual(parsed["CFBundleShortVersionString"], "5.1")
                    self.assertEqual(parsed["CFBundleSupportedPlatforms"], [expected_platform])
                    self.assertEqual(parsed["UIDeviceFamily"], [1, 2])
                    self.assertEqual(parsed["CFBundlePackageType"], "FMWK")

    def test_stage_ort_headers_from_xcframework_and_nupkg_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            fw = base / "onnxruntime.xcframework"
            hdrs = fw / "ios-arm64/onnxruntime.framework/Headers"
            hdrs.mkdir(parents=True)
            (hdrs / "onnxruntime_c_api.h").write_text("#define ORT_API_VERSION 1\n", encoding="utf-8")
            (hdrs / "coreml_provider_factory.h").write_text("// coreml\n", encoding="utf-8")

            inc_out = base / "include/onnxruntime"
            staged = build_ios_engines._stage_ort_headers(fw, inc_out)
            self.assertEqual(staged, inc_out)
            self.assertTrue((inc_out / "onnxruntime_c_api.h").is_file())
            self.assertTrue((inc_out / "coreml_provider_factory.h").is_file())

            # Fallback to build/native/include/*.h inside nupkg when xcframework has no Headers/
            empty_fw = base / "empty.xcframework"
            empty_fw.mkdir()
            nupkg = base / "ort.nupkg"
            with zipfile.ZipFile(nupkg, "w") as zf:
                zf.writestr("build/native/include/onnxruntime_c_api.h", "#define ORT_API_VERSION 1\n")
            inc_out2 = base / "include2/onnxruntime"
            build_ios_engines._stage_ort_headers(empty_fw, inc_out2, nupkg)
            self.assertTrue((inc_out2 / "onnxruntime_c_api.h").is_file())

    def test_check_only_log_is_not_misleading(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = build_ios_engines.main(["build_ios_engines.py", "--flavor", "sideload_full", "--check-only"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertNotIn("verified (5 engines", out)
        self.assertIn("check-only", out)


if __name__ == "__main__":
    unittest.main()
