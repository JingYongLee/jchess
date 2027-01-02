#!/usr/bin/env python3
"""Unit tests for scripts/build_ios_engines.py (stdlib-only)."""

from __future__ import annotations

import contextlib
import io
import json
import plistlib
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import build_ios_engines  # noqa: E402

VALID_PRIVACY_XML = (Path(__file__).resolve().parent.parent / "ios/PrivacyInfo.xcprivacy").read_bytes()

VALID_INFO_PLIST = plistlib.dumps(
    {
        "CFBundleExecutable": "JChess",
        "CFBundleIdentifier": "io.github.jingyonglee.jchess",
        "CFBundleName": "JChess",
    },
    fmt=plistlib.FMT_XML,
)


def _valid_app_entries(**extra: bytes) -> dict[str, bytes]:
    entries = {
        "Payload/JChess.app/JChess": b"\xcf\xfa\xed\xfemacho-static-patricia-and-ort",
        "Payload/JChess.app/PrivacyInfo.xcprivacy": VALID_PRIVACY_XML,
        "Payload/JChess.app/Info.plist": VALID_INFO_PLIST,
    }
    entries.update(extra)
    return entries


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
                _valid_app_entries(),
            )
            build_ios_engines.verify_ipa_flavor_compliance(ipa, "appstore_mit")

    def test_appstore_mit_ipa_rejects_empty_archive_and_missing_bundle_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # Empty plist privacy-only archive MUST fail (P1-10)
            empty_privacy_ipa = _write_ipa(
                Path(td) / "empty-privacy-only.ipa",
                {
                    "Payload/JChess.app/PrivacyInfo.xcprivacy": (
                        b'<?xml version="1.0" encoding="UTF-8"?>\n'
                        b'<plist version="1.0"><dict/></plist>\n'
                    ),
                },
            )
            with self.assertRaisesRegex(RuntimeError, "missing Payload/JChess.app/Info.plist"):
                build_ios_engines.verify_ipa_flavor_compliance(empty_privacy_ipa, "appstore_mit")

            # Missing declared executable MUST fail
            missing_exec_ipa = _write_ipa(
                Path(td) / "missing-exec.ipa",
                {
                    "Payload/JChess.app/Info.plist": VALID_INFO_PLIST,
                    "Payload/JChess.app/PrivacyInfo.xcprivacy": VALID_PRIVACY_XML,
                },
            )
            with self.assertRaisesRegex(RuntimeError, "missing non-empty declared executable"):
                build_ios_engines.verify_ipa_flavor_compliance(missing_exec_ipa, "appstore_mit")

            # Zero-byte executable MUST fail
            zero_exec_ipa = _write_ipa(
                Path(td) / "zero-exec.ipa",
                {
                    "Payload/JChess.app/JChess": b"",
                    "Payload/JChess.app/Info.plist": VALID_INFO_PLIST,
                    "Payload/JChess.app/PrivacyInfo.xcprivacy": VALID_PRIVACY_XML,
                },
            )
            with self.assertRaisesRegex(RuntimeError, "missing non-empty declared executable"):
                build_ios_engines.verify_ipa_flavor_compliance(zero_exec_ipa, "appstore_mit")

            # Empty PrivacyInfo dict even with Info.plist + executable MUST fail
            empty_privacy_dict_ipa = _write_ipa(
                Path(td) / "empty-privacy-dict.ipa",
                _valid_app_entries(
                    **{
                        "Payload/JChess.app/PrivacyInfo.xcprivacy": (
                            b'<?xml version="1.0" encoding="UTF-8"?>\n'
                            b'<plist version="1.0"><dict/></plist>\n'
                        )
                    }
                ),
            )
            with self.assertRaisesRegex(RuntimeError, "NSPrivacyTracking"):
                build_ios_engines.verify_ipa_flavor_compliance(empty_privacy_dict_ipa, "appstore_mit")

            # Multiple Payload/*.app roots MUST fail
            two_apps_ipa = _write_ipa(
                Path(td) / "two-apps.ipa",
                _valid_app_entries(**{"Payload/Other.app/Info.plist": VALID_INFO_PLIST}),
            )
            with self.assertRaisesRegex(RuntimeError, "exactly one Payload/<App>.app root"):
                build_ios_engines.verify_ipa_flavor_compliance(two_apps_ipa, "appstore_mit")

    def test_verify_link_map_compliance_accepts_mit_and_rejects_gpl(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            good_map = Path(td) / "good.map"
            good_map.write_text(
                "# Path: /Build/Products/Release-iphoneos/JChess.app/JChess\n"
                "# Arch: arm64\n"
                "# Object files:\n"
                "[  0] linker synthesized\n"
                "[  1] /build/ios/device-arm64/libjchess_ios.a(app_ios.o)\n"
                "[  2] /build/ios/device-arm64/libblood_metal_ios.a(metal_host.o)\n"
                "[  3] /build/ios/frameworks/JChessPatricia.xcframework/ios-arm64/libjchess_patricia.a(patricia_ios_bridge.o)\n"
                "[  4] /build/ios/frameworks/onnxruntime.xcframework/ios-arm64/onnxruntime.framework/onnxruntime(session.o)\n"
                "[  5] /build/ios/dd-JChess-AppStoreMit/Build/Intermediates.noindex/JChess.build/Release-iphoneos/JChess-AppStoreMit.build/Objects-normal/arm64/JChessApp.o\n"
                "[  6] /build/ios/dd-JChess-AppStoreMit/Build/Products/Release-iphoneos/Sentry.o\n"
                "[  7] /build/ios/dd-JChess-AppStoreMit/Build/Products/Release-iphoneos/SentryCppHelper.o\n"
                "[  8] /build/ios/dd-JChess-AppStoreMit/Build/Intermediates.noindex/Sentry.build/Release-iphoneos/SentryCrash.build/Objects-normal/arm64/SentryCrash.o\n"
                "[  9] /Applications/Xcode_16.2.app/Contents/Developer/Platforms/iPhoneOS.platform/Developer/SDKs/iPhoneOS18.2.sdk/System/Library/Frameworks/Metal.framework/Metal.tbd\n"
                "[ 10] /Applications/Xcode_16.2.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/clang/16/lib/darwin/libclang_rt.ios.a(addtf3.c.o)\n"
                "# Sections:\n",
                encoding="utf-8",
            )
            build_ios_engines.verify_link_map_compliance(good_map, "appstore_mit")

            bad_map = Path(td) / "bad.map"
            bad_map.write_text(
                "# Object files:\n"
                "[  1] /build/ios/frameworks/JChessPatricia.xcframework/ios-arm64/libjchess_patricia.a(patricia_ios_bridge.o)\n"
                "[  2] /build/ios/frameworks/libstockfish.a(search.o)\n"
                "# Sections:\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "forbidden engine inputs"):
                build_ios_engines.verify_link_map_compliance(bad_map, "appstore_mit")

            # P1-10: Any unexpected non-allowlisted static archive alongside Patricia MUST fail
            unexpected_map = Path(td) / "unexpected.map"
            unexpected_map.write_text(
                "# Object files:\n"
                "[  0] linker synthesized\n"
                "[  1] /build/ios/frameworks/JChessPatricia.xcframework/ios-arm64/libjchess_patricia.a(patricia_ios_bridge.o)\n"
                "[  2] /build/ios/frameworks/libunexpected_engine.a(search.o)\n"
                "# Sections:\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "unapproved archive/object"):
                build_ios_engines.verify_link_map_compliance(unexpected_map, "appstore_mit")

            # P1-10: An unexpected standalone .o inside JChess's own Objects-normal dir MUST also fail
            unexpected_obj_map = Path(td) / "unexpected_obj.map"
            unexpected_obj_map.write_text(
                "# Object files:\n"
                "[  0] linker synthesized\n"
                "[  1] /build/ios/frameworks/JChessPatricia.xcframework/ios-arm64/libjchess_patricia.a(patricia_ios_bridge.o)\n"
                "[  2] /build/ios/dd-JChess-AppStoreMit/Build/Intermediates.noindex/JChess.build/Release-iphoneos/JChess-AppStoreMit.build/Objects-normal/arm64/unexpected_engine.o\n"
                "# Sections:\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "unapproved archive/object"):
                build_ios_engines.verify_link_map_compliance(unexpected_obj_map, "appstore_mit")

            # P1-10: Unexpected object/archive under Sentry or sibling target paths MUST fail
            for bad_entry in (
                "/build/Sentry.build/Release-iphoneos/SentryCppHelper.build/Objects-normal/arm64/unexpected_engine.o",
                "/build/Products/Release-iphoneos/Sentry.framework/libunexpected_engine.a(search.o)",
                "/build/ios/dd-JChess-AppStoreMit/Build/Intermediates.noindex/OtherEngine.build/Release-iphoneos/OtherEngine.build/Objects-normal/arm64/SentryCppHelper.o",
                "/build/ios/dd-JChess-AppStoreMit/Build/Intermediates.noindex/OtherEngine.build/Release-iphoneos/OtherEngine.build/Objects-normal/arm64/master.o",
                "/build/Products/Release-iphoneos/otheronnxruntime.framework/onnxruntime(search.o)",
                "/build/ios/dd-JChess-AppStoreMit/Build/Intermediates.noindex/JChess.build/Release-iphoneos/JChess-SideloadFull.build/Objects-normal/arm64/master.o",
                "/build/ios/dd-JChess-AppStoreMit/Build/Intermediates.noindex/JChess.build/Release-iphoneos/JChess-SideloadFull.build/Objects-normal/arm64/EngineSupervisor.o",
                "/build/ios/dd-JChess-AppStoreMit/Build/Intermediates.noindex/JChess.build/Release-iphoneos/OtherEngine.build/Objects-normal/arm64/master.o",
                "/build/ios/dd-JChess-AppStoreMit/Build/Intermediates.noindex/Sentry.build/Release-iphoneos/OtherEngine.build/Objects-normal/arm64/SentryCppHelper.o",
                "/build/ios/dd-JChess-AppStoreMit/Build/Products/Release-iphoneos/OtherEngine.framework/SentryCppHelper.o",
            ):
                sentry_spoof_map = Path(td) / "sentry_spoof.map"
                sentry_spoof_map.write_text(
                    "# Object files:\n"
                    "[  0] linker synthesized\n"
                    "[  1] /build/ios/frameworks/JChessPatricia.xcframework/ios-arm64/libjchess_patricia.a(patricia_ios_bridge.o)\n"
                    f"[  2] {bad_entry}\n"
                    "# Sections:\n",
                    encoding="utf-8",
                )
                with self.assertRaisesRegex(RuntimeError, "unapproved archive/object"):
                    build_ios_engines.verify_link_map_compliance(sentry_spoof_map, "appstore_mit")

            missing_patricia_map = Path(td) / "nopat.map"
            missing_patricia_map.write_text(
                "# Object files:\n"
                "[  1] /build/ios/device-arm64/libjchess_ios.a(app_ios.o)\n"
                "# Sections:\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "does not reference static Patricia bridge"):
                build_ios_engines.verify_link_map_compliance(missing_patricia_map, "appstore_mit")

    def test_privacy_manifest_rejects_bogus_reason_and_missing_collected_purposes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base_privacy = plistlib.loads(VALID_PRIVACY_XML)
            self.assertIsInstance(base_privacy, dict)

            # 1. Bogus API reason code ("bogus") MUST fail loudly
            bogus_reason = plistlib.loads(VALID_PRIVACY_XML)
            bogus_reason["NSPrivacyAccessedAPITypes"][0]["NSPrivacyAccessedAPITypeReasons"] = ["bogus"]
            bogus_ipa = _write_ipa(
                Path(td) / "bogus-reason.ipa",
                _valid_app_entries(
                    **{"Payload/JChess.app/PrivacyInfo.xcprivacy": plistlib.dumps(bogus_reason, fmt=plistlib.FMT_XML)}
                ),
            )
            with self.assertRaisesRegex(RuntimeError, "invalid reason code"):
                build_ios_engines.verify_ipa_flavor_compliance(bogus_ipa, "appstore_mit")

            # 2. Missing NSPrivacyCollectedDataTypePurposes MUST fail loudly
            missing_purposes = plistlib.loads(VALID_PRIVACY_XML)
            del missing_purposes["NSPrivacyCollectedDataTypes"][0]["NSPrivacyCollectedDataTypePurposes"]
            missing_purposes_ipa = _write_ipa(
                Path(td) / "missing-purposes.ipa",
                _valid_app_entries(
                    **{
                        "Payload/JChess.app/PrivacyInfo.xcprivacy": plistlib.dumps(
                            missing_purposes, fmt=plistlib.FMT_XML
                        )
                    }
                ),
            )
            with self.assertRaisesRegex(RuntimeError, "missing or malformed NSPrivacyCollectedDataTypePurposes"):
                build_ios_engines.verify_ipa_flavor_compliance(missing_purposes_ipa, "appstore_mit")

            # 3. Empty NSPrivacyCollectedDataTypePurposes array MUST also fail loudly
            empty_purposes = plistlib.loads(VALID_PRIVACY_XML)
            empty_purposes["NSPrivacyCollectedDataTypes"][0]["NSPrivacyCollectedDataTypePurposes"] = []
            empty_purposes_ipa = _write_ipa(
                Path(td) / "empty-purposes.ipa",
                _valid_app_entries(
                    **{
                        "Payload/JChess.app/PrivacyInfo.xcprivacy": plistlib.dumps(
                            empty_purposes, fmt=plistlib.FMT_XML
                        )
                    }
                ),
            )
            with self.assertRaisesRegex(RuntimeError, "missing or malformed NSPrivacyCollectedDataTypePurposes"):
                build_ios_engines.verify_ipa_flavor_compliance(empty_purposes_ipa, "appstore_mit")

            # 4. Unexpected tracking domain MUST fail loudly
            tracking_domain = plistlib.loads(VALID_PRIVACY_XML)
            tracking_domain["NSPrivacyTrackingDomains"] = ["tracker.example.com"]
            tracking_ipa = _write_ipa(
                Path(td) / "tracking-domain.ipa",
                _valid_app_entries(
                    **{
                        "Payload/JChess.app/PrivacyInfo.xcprivacy": plistlib.dumps(
                            tracking_domain, fmt=plistlib.FMT_XML
                        )
                    }
                ),
            )
            with self.assertRaisesRegex(RuntimeError, "empty NSPrivacyTrackingDomains"):
                build_ios_engines.verify_ipa_flavor_compliance(tracking_ipa, "appstore_mit")

            # 5. Whitespace-padded and duplicate API reasons MUST fail loudly
            padded_reason = plistlib.loads(VALID_PRIVACY_XML)
            padded_reason["NSPrivacyAccessedAPITypes"][0]["NSPrivacyAccessedAPITypeReasons"] = [" CA92.1 "]
            padded_ipa = _write_ipa(
                Path(td) / "padded-reason.ipa",
                _valid_app_entries(
                    **{"Payload/JChess.app/PrivacyInfo.xcprivacy": plistlib.dumps(padded_reason, fmt=plistlib.FMT_XML)}
                ),
            )
            with self.assertRaisesRegex(RuntimeError, "missing or malformed NSPrivacyAccessedAPITypeReasons"):
                build_ios_engines.verify_ipa_flavor_compliance(padded_ipa, "appstore_mit")

            dup_reason = plistlib.loads(VALID_PRIVACY_XML)
            dup_reason["NSPrivacyAccessedAPITypes"][0]["NSPrivacyAccessedAPITypeReasons"] = ["CA92.1", "CA92.1"]
            dup_ipa = _write_ipa(
                Path(td) / "dup-reason.ipa",
                _valid_app_entries(
                    **{"Payload/JChess.app/PrivacyInfo.xcprivacy": plistlib.dumps(dup_reason, fmt=plistlib.FMT_XML)}
                ),
            )
            with self.assertRaisesRegex(RuntimeError, "duplicate reason code"):
                build_ios_engines.verify_ipa_flavor_compliance(dup_ipa, "appstore_mit")

            # 6. Whitespace-padded and duplicate collected-data purposes MUST also fail loudly
            padded_purpose = plistlib.loads(VALID_PRIVACY_XML)
            padded_purpose["NSPrivacyCollectedDataTypes"][0]["NSPrivacyCollectedDataTypePurposes"] = [
                " NSPrivacyCollectedDataTypePurposeAppFunctionality "
            ]
            padded_purpose_ipa = _write_ipa(
                Path(td) / "padded-purpose.ipa",
                _valid_app_entries(
                    **{
                        "Payload/JChess.app/PrivacyInfo.xcprivacy": plistlib.dumps(
                            padded_purpose, fmt=plistlib.FMT_XML
                        )
                    }
                ),
            )
            with self.assertRaisesRegex(RuntimeError, "missing or malformed NSPrivacyCollectedDataTypePurposes"):
                build_ios_engines.verify_ipa_flavor_compliance(padded_purpose_ipa, "appstore_mit")

            dup_purpose = plistlib.loads(VALID_PRIVACY_XML)
            dup_purpose["NSPrivacyCollectedDataTypes"][0]["NSPrivacyCollectedDataTypePurposes"] = [
                "NSPrivacyCollectedDataTypePurposeAppFunctionality",
                "NSPrivacyCollectedDataTypePurposeAppFunctionality",
            ]
            dup_purpose_ipa = _write_ipa(
                Path(td) / "dup-purpose.ipa",
                _valid_app_entries(
                    **{"Payload/JChess.app/PrivacyInfo.xcprivacy": plistlib.dumps(dup_purpose, fmt=plistlib.FMT_XML)}
                ),
            )
            with self.assertRaisesRegex(RuntimeError, "duplicate purpose"):
                build_ios_engines.verify_ipa_flavor_compliance(dup_purpose_ipa, "appstore_mit")

    def test_verify_ipa_cli_returns_without_rebuilding_frameworks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ipa = _write_ipa(Path(td) / "JChess-AppStoreMit.ipa", _valid_app_entries())
            out_dir = Path(td) / "frameworks"
            out_dir.mkdir()
            sentinel = out_dir / "staged.marker"
            sentinel.write_text("unchanged", encoding="utf-8")
            with (
                mock.patch.object(build_ios_engines, "fetch_onnxruntime_ios_xcframework") as fetch_mock,
                mock.patch.object(build_ios_engines, "build_patricia_ios_xcframework") as build_mock,
            ):
                rc = build_ios_engines.main(
                    [
                        "build_ios_engines.py",
                        "--flavor",
                        "appstore_mit",
                        "--output-dir",
                        str(out_dir),
                        "--verify-ipa",
                        str(ipa),
                    ]
                )
            self.assertEqual(rc, 0)
            fetch_mock.assert_not_called()
            build_mock.assert_not_called()
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "unchanged")

    def test_appstore_mit_ipa_rejects_nested_dynamic_frameworks(self) -> None:
        for fw in ("JChessPatricia.framework", "UnexpectedThirdParty.framework"):
            with self.subTest(fw=fw), tempfile.TemporaryDirectory() as td:
                ipa = _write_ipa(
                    Path(td) / "JChess-AppStoreMit.ipa",
                    _valid_app_entries(**{f"Payload/JChess.app/Frameworks/{fw}/bin": b"dylib"}),
                )
                with self.assertRaisesRegex(RuntimeError, "non-allowlisted framework"):
                    build_ios_engines.verify_ipa_flavor_compliance(ipa, "appstore_mit")

    def test_appstore_mit_ipa_rejects_gpl_framework_markers(self) -> None:
        for marker in build_ios_engines.GPL_IOS_FRAMEWORK_MARKERS:
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as td:
                ipa = _write_ipa(
                    Path(td) / "JChess-AppStoreMit.ipa",
                    _valid_app_entries(**{f"Payload/JChess.app/Frameworks/{marker}/bin": b"dylib"}),
                )
                with self.assertRaises(RuntimeError):
                    build_ios_engines.verify_ipa_flavor_compliance(ipa, "appstore_mit")

    def test_appstore_mit_ipa_rejects_disallowed_weight_and_model_extensions(self) -> None:
        for ext in (".nnue", ".pb.gz", ".nn", ".bin", ".onnx", ".ONNX"):
            with self.subTest(ext=ext), tempfile.TemporaryDirectory() as td:
                ipa = _write_ipa(
                    Path(td) / "JChess-AppStoreMit.ipa",
                    _valid_app_entries(**{f"Payload/JChess.app/assets/model{ext}": b"weights"}),
                )
                with self.assertRaisesRegex(RuntimeError, "disallowed engine/weight artifacts"):
                    build_ios_engines.verify_ipa_flavor_compliance(ipa, "appstore_mit")

    def test_ipa_requires_privacy_manifest_and_valid_xml(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing_ipa = _write_ipa(
                Path(td) / "missing.ipa",
                {
                    "Payload/JChess.app/JChess": b"macho",
                    "Payload/JChess.app/Info.plist": VALID_INFO_PLIST,
                },
            )
            with self.assertRaisesRegex(RuntimeError, "missing Payload/<App>.app/PrivacyInfo.xcprivacy"):
                build_ios_engines.verify_ipa_flavor_compliance(missing_ipa, "appstore_mit")

            bad_xml_ipa = _write_ipa(
                Path(td) / "bad.ipa",
                _valid_app_entries(**{"Payload/JChess.app/PrivacyInfo.xcprivacy": b"<plist><unclosed"}),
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

            (src / "search.h").write_text(
                "  // Tell threads to start\r\n"
                "  idle_barrier.arrive_and_wait();\r\n"
                "\r\n"
                "  thread_data.stop = false;\r\n"
                "  iterative_deepen(position, thread_info, TT);\r\n",
                encoding="utf-8",
                newline="",
            )

            # Negative control: unpatched sources MUST fail the grep gate loudly
            with self.assertRaisesRegex(RuntimeError, "Reachable exit\\(\\)/std::exit\\(\\)"):
                build_ios_engines.verify_patricia_no_exit_calls(src)

            patched = build_ios_engines.patch_patricia_sources_for_ios(src)
            self.assertEqual(patched, 6)
            # Patched sources must pass the grep gate cleanly
            build_ios_engines.verify_patricia_no_exit_calls(src)
            self.assertIn("return;", (src / "bitboard.h").read_text(encoding="utf-8"))
            self.assertIn('return "";', (src / "position.h").read_text(encoding="utf-8"))
            self.assertIn("close_tb(fd); return NULL;", (src / "fathom/src/tbprobe.c").read_text(encoding="utf-8"))
            self.assertIn("return false;", (src / "fathom/src/tbprobe.c").read_text(encoding="utf-8"))
            self.assertNotIn("thread_data.stop = false;", (src / "search.h").read_text(encoding="utf-8"))

            # Negative control 2: drifted search.h without pinned snippet MUST fail loudly
            (src / "search.h").write_text("void search_position() { /* changed */ }\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "did not match expected pinned post-barrier stop reset"):
                build_ios_engines.patch_patricia_sources_for_ios(src)

            # Negative control 3: injecting a stray exit() in search.h must still fail the gate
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

    def test_appstore_mit_ipa_rejects_engine_resources_folder(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ipa = _write_ipa(
                Path(td) / "JChess-AppStoreMit.ipa",
                _valid_app_entries(**{"Payload/JChess.app/EngineResources/README.txt": b"not allowed"}),
            )
            with self.assertRaisesRegex(RuntimeError, "disallowed engine/weight artifacts"):
                build_ios_engines.verify_ipa_flavor_compliance(ipa, "appstore_mit")

    def test_sideload_full_ipa_and_link_map_compliance(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            sideload_entries = _valid_app_entries(
                **{
                    "Payload/JChess.app/Frameworks/JChessStockfish.framework/JChessStockfish": b"macho-sf",
                    "Payload/JChess.app/Frameworks/JChessBerserk.framework/JChessBerserk": b"macho-bk",
                    "Payload/JChess.app/Frameworks/JChessPlentyChess.framework/JChessPlentyChess": b"macho-pc",
                    "Payload/JChess.app/Frameworks/JChessLc0.framework/JChessLc0": b"macho-lc0",
                    "Payload/JChess.app/EngineResources/stockfish/nn-1a298aa575a0.nnue": b"nnue-sf",
                    "Payload/JChess.app/EngineResources/berserk/berserk-9b84c340af7e.nn": b"nn-bk",
                    "Payload/JChess.app/EngineResources/plentychess/processed-arm64-ios.bin": b"bin-pc",
                    "Payload/JChess.app/EngineResources/lc0/t1-256x10-distilled-swa-2432500.pb.gz": b"gz-lc0",
                }
            )
            good_ipa = _write_ipa(base / "JChess-SideloadFull.ipa", sideload_entries)
            good_map = base / "sideload.map"
            good_map.write_text(
                "# Object files:\n"
                "[  0] linker synthesized\n"
                "[  1] /build/ios/device-arm64/libjchess_ios.a(app_ios.o)\n"
                "[  2] /build/ios/frameworks/JChessPatricia.xcframework/ios-arm64/libjchess_patricia.a(patricia_ios_bridge.o)\n"
                "# Sections:\n",
                encoding="utf-8",
            )
            build_ios_engines.verify_ipa_flavor_compliance(good_ipa, "sideload_full", link_map=good_map)

            # Missing one GPL framework must fail
            missing_fw_entries = dict(sideload_entries)
            del missing_fw_entries["Payload/JChess.app/Frameworks/JChessLc0.framework/JChessLc0"]
            missing_fw_ipa = _write_ipa(base / "missing-fw.ipa", missing_fw_entries)
            with self.assertRaisesRegex(RuntimeError, "missing required embedded GPL framework"):
                build_ios_engines.verify_ipa_flavor_compliance(missing_fw_ipa, "sideload_full")

            # Missing one EngineResources weight must fail
            missing_res_entries = dict(sideload_entries)
            del missing_res_entries["Payload/JChess.app/EngineResources/stockfish/nn-1a298aa575a0.nnue"]
            missing_res_ipa = _write_ipa(base / "missing-res.ipa", missing_res_entries)
            with self.assertRaisesRegex(RuntimeError, "missing required EngineResources weight"):
                build_ios_engines.verify_ipa_flavor_compliance(missing_res_ipa, "sideload_full")

            # GPL object statically linked into main app binary must fail link-map check
            bad_map = base / "bad-sideload.map"
            bad_map.write_text(
                "# Object files:\n"
                "[  1] /build/ios/frameworks/JChessPatricia.xcframework/ios-arm64/libjchess_patricia.a(patricia_ios_bridge.o)\n"
                "[  2] /build/ios/frameworks/JChessStockfish.xcframework/ios-arm64/libstockfish.a(uci.o)\n"
                "# Sections:\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "must not link GPL engine objects"):
                build_ios_engines.verify_link_map_compliance(bad_map, "sideload_full")

    def test_sideload_patchers_and_exit_abort_grep_gates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # 1. Stockfish synthetic tree
            sf = root / "sf"
            (sf / "nnue").mkdir(parents=True)
            (sf / "syzygy").mkdir(parents=True)
            (sf / "misc.h").write_text("#define sync_cout std::cout << IO_LOCK\n", encoding="utf-8")
            (sf / "shm.h").write_text("#if defined(__APPLE__)\n#endif\n", encoding="utf-8")
            (sf / "uci.h").write_text(
                "void loop();\n[[noreturn]] void terminate_on_critical_error(const std::string& message);\n",
                encoding="utf-8",
            )
            (sf / "uci.cpp").write_text(
                "namespace Stockfish {\nvoid UCIEngine::terminate_on_critical_error(const std::string& message) { std::exit(1); }\n}  // namespace Stockfish\n",
                encoding="utf-8",
            )
            (sf / "memory.h").write_text(
                "[[noreturn]] inline void report_failed_allocation(usize bytes) { std::exit(EXIT_FAILURE); }\n",
                encoding="utf-8",
            )
            (sf / "nnue/network.cpp").write_text("void v() { exit(EXIT_FAILURE); }\n", encoding="utf-8")
            (sf / "thread.cpp").write_text("void t() { std::exit(EXIT_FAILURE); }\n", encoding="utf-8")
            (sf / "tt.cpp").write_text("void r() { exit(EXIT_FAILURE); }\n", encoding="utf-8")
            (sf / "ucioption.cpp").write_text("void a() { std::exit(EXIT_FAILURE); }\n", encoding="utf-8")
            (sf / "misc.cpp").write_text("void m() { exit(EXIT_FAILURE); }\n", encoding="utf-8")
            (sf / "memory.cpp").write_text("void f() { exit(EXIT_FAILURE); exit(EXIT_FAILURE); }\n", encoding="utf-8")
            (sf / "benchmark.cpp").write_text("int b() { int list = 0; exit(EXIT_FAILURE); return list; }\n", encoding="utf-8")
            (sf / "numa.h").write_text(
                ("std::exit(EXIT_FAILURE);\n" * 9) + "abort();\n",
                encoding="utf-8",
            )
            (sf / "syzygy/tbprobe.cpp").write_text(
                'std::cerr << "TB hash table size too low!" << std::endl;\nexit(EXIT_FAILURE);\n'
                + ("exit(EXIT_FAILURE);\n" * 7),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "Reachable exit\\(\\)/abort\\(\\)"):
                build_ios_engines.verify_stockfish_no_exit_calls(sf)
            self.assertGreaterEqual(build_ios_engines.patch_stockfish_sources_for_ios(sf), 30)
            build_ios_engines.verify_stockfish_no_exit_calls(sf)

            # 2. Berserk synthetic tree
            bk = root / "bk"
            (bk / "nn").mkdir(parents=True)
            (bk / "pyrrhic").mkdir(parents=True)
            (bk / "board.c").write_text('printf("Failed to set cuckoo tables.\\n"), exit(1);\n', encoding="utf-8")
            (bk / "pyrrhic/tbprobe.c").write_text(
                'fprintf(stderr, "Could not map %s%s into memory.\\n", name, suffix);\nexit(EXIT_FAILURE);\n'
                'fprintf(stderr, "Out of memory.\\n");\nexit(EXIT_FAILURE);\n',
                encoding="utf-8",
            )
            (bk / "nn/evaluate.c").write_text(
                '#include "../incbin.h"\nINCBIN(Embed, EVALFILE);\n'
                "void LoadDefaultNN() {\n  InitLookupIndices();\n  CopyData(EmbedData);\n}\n"
                'int LoadNetwork(char* path) {\n  uint8_t* data = malloc(NETWORK_SIZE);\n'
                '  if (fread(data, sizeof(uint8_t), NETWORK_SIZE, fin) != NETWORK_SIZE) {\n'
                '    printf("info string Error reading file at %s\\n", path);\n'
                "    return 0;\n  }\n  CopyData(data);\n  return 1;\n}\n",
                encoding="utf-8",
            )
            (bk / "uci.c").write_text("void PrintUCIOptions() {}\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "Reachable exit\\(\\)/abort\\(\\)"):
                build_ios_engines.verify_berserk_no_exit_calls(bk)
            self.assertEqual(build_ios_engines.patch_berserk_sources_for_ios(bk), 8)
            build_ios_engines.verify_berserk_no_exit_calls(bk)

            # 3. PlentyChess synthetic tree (verifies threads.exit() does NOT false-positive)
            pc = root / "pc"
            (pc / "fathom/src").mkdir(parents=True)
            (pc / "nnue.cpp").write_text(
                '#include "incbin/incbin.h"\n// comment\nINCBIN(NETWORK, EVALFILE);\n'
                "void initNetworkData() { globalNetworkData = (NetworkData*)gNETWORKData; }\n",
                encoding="utf-8",
            )
            (pc / "uci.cpp").write_text('void p() { std::cout << "hi"; exit(-1); }\n', encoding="utf-8")
            (pc / "search.cpp").write_text('void s() { std::cout << "bestmove e2e4"; }\n', encoding="utf-8")
            (pc / "magic.cpp").write_text('void m() { std::cout << "err"; exit(-1); }\n', encoding="utf-8")
            (pc / "spsa.h").write_text('void sp() { std::cout << "opt"; }\n', encoding="utf-8")
            (pc / "thread.h").write_text(
                "void exit();\nvoid cleanup() { threads.exit(); exit(); }\n" + ("std::exit(1);\n" * 5),
                encoding="utf-8",
            )
            (pc / "fathom/src/tbprobe.c").write_text(
                'fprintf(stderr, "Could not map %s%s into memory.\\n", name, suffix);\nexit(EXIT_FAILURE);\n'
                'fprintf(stderr, "Out of memory.\\n");\nexit(EXIT_FAILURE);\n',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "Reachable exit\\(\\)/abort\\(\\)"):
                build_ios_engines.verify_plentychess_no_exit_calls(pc)
            self.assertGreaterEqual(build_ios_engines.patch_plentychess_sources_for_ios(pc), 15)
            build_ios_engines.verify_plentychess_no_exit_calls(pc)

            # 4. Lc0 synthetic tree
            lc = root / "lc"
            (lc / "src/neural/backends/blas").mkdir(parents=True)
            (lc / "src/search/classic").mkdir(parents=True)
            (lc / "meson.build").write_text(
                "if get_option('lc0')\n  files += common_files\n"
                "  executable('lc0', 'src/main.cc', files)\nendif\n",
                encoding="utf-8",
            )
            (lc / "src/neural/backends/blas/blas.h").write_text("#ifdef __APPLE__\n#endif\n", encoding="utf-8")
            (lc / "src/search/classic/search.h").write_text("void run() { abort(); }\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "Reachable exit\\(\\)/abort\\(\\)"):
                build_ios_engines.verify_lc0_no_exit_calls(lc)
            self.assertEqual(build_ios_engines.patch_lc0_sources_for_ios(lc), 3)
            build_ios_engines.verify_lc0_no_exit_calls(lc)


if __name__ == "__main__":
    unittest.main()
