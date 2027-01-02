#!/usr/bin/env python3
"""Build, fetch & verify embedded iOS `.xcframework` dependencies:
- MIT Patricia 5.1 (`JChessPatricia.xcframework`, static `libjchess_patricia.a` for AppStoreMit)
- MIT Microsoft ONNX Runtime 1.30.0 (`onnxruntime.xcframework`, static, linked by Maia2OrtBridge)
- Build-time Patricia `exit()`/`std::exit()` patch & grep gate
- Flavor license compliance checks (`AppStoreMit` vs `SideloadFull`).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from engine_build_lib import extract_tar_safe, fetch_verified

ROOT = Path(__file__).resolve().parent.parent
NATIVE_DIR = ROOT / "native"
DEFAULT_FW_OUT = ROOT / "build/ios/frameworks"
DEFAULT_ORT_INCLUDE_OUT = ROOT / "build/ios/include/onnxruntime"
DEFAULT_ENGINE_RESOURCES_OUT = ROOT / "build/ios/EngineResources"

FLAVOR_ENGINES: dict[str, list[str]] = {
    "appstore_mit": ["patricia"],
    "sideload_full": ["patricia", "stockfish", "berserk", "plentychess", "lc0"],
}

SIDELOAD_FULL_FRAMEWORKS: tuple[str, ...] = (
    "JChessStockfish.framework",
    "JChessBerserk.framework",
    "JChessPlentyChess.framework",
    "JChessLc0.framework",
)

SIDELOAD_FULL_REQUIRED_RESOURCES: tuple[str, ...] = (
    "EngineResources/stockfish/nn-1a298aa575a0.nnue",
    "EngineResources/berserk/berserk-9b84c340af7e.nn",
    "EngineResources/plentychess/processed-arm64-ios.bin",
    "EngineResources/lc0/t1-256x10-distilled-swa-2432500.pb.gz",
)

# AppStoreMit statically links both libjchess_patricia.a and onnxruntime.xcframework (embed: false),
# removing dlopen and nested dynamic framework signing from AppStoreMit IPAs altogether.
APPSTORE_MIT_ALLOWED_FRAMEWORKS: frozenset[str] = frozenset()

GPL_IOS_FRAMEWORK_MARKERS: tuple[str, ...] = (
    "JChessStockfish.framework",
    "JChessBerserk.framework",
    "JChessPlentyChess.framework",
    "JChessLc0.framework",
)

GPL_LINK_MAP_FORBIDDEN_MARKERS: tuple[str, ...] = (
    "stockfish",
    "berserk",
    "plentychess",
    "lc0",
    "jchessstockfish",
    "jchessberserk",
    "jchessplentychess",
    "jchesslc0",
)

EXPECTED_PRIVACY_API_REASONS: dict[str, frozenset[str]] = {
    "NSPrivacyAccessedAPICategoryUserDefaults": frozenset({"CA92.1"}),
    "NSPrivacyAccessedAPICategoryFileTimestamp": frozenset({"C617.1"}),
    "NSPrivacyAccessedAPICategorySystemBootTime": frozenset({"35F9.1"}),
}

EXPECTED_PRIVACY_COLLECTED_PURPOSES: dict[str, frozenset[str]] = {
    "NSPrivacyCollectedDataTypeOtherDiagnosticData": frozenset(
        {"NSPrivacyCollectedDataTypePurposeAppFunctionality"}
    ),
}

REQUIRED_PRIVACY_API_CATEGORIES: frozenset[str] = frozenset(EXPECTED_PRIVACY_API_REASONS.keys())

REQUIRED_PRIVACY_COLLECTED_TYPES: frozenset[str] = frozenset(EXPECTED_PRIVACY_COLLECTED_PURPOSES.keys())

APPSTORE_MIT_ALLOWED_STATIC_ARCHIVES: frozenset[str] = frozenset(
    {
        "libjchess_ios.a",
        "libblood_metal_ios.a",
        "libjchess_patricia.a",
        "libSentry.a",
        "libSentryPrivate.a",
    }
)

APPSTORE_MIT_ALLOWED_SYNTHETIC_OBJECTS: frozenset[str] = frozenset(
    {
        "linker synthesized",
        "dtrace",
    }
)

APPSTORE_MIT_ALLOWED_STANDALONE_OBJECTS: frozenset[str] = frozenset(
    {
        "Sentry.o",
        "SentryPrivate.o",
        "SentryCrash.o",
        "SentryCppHelper.o",
    }
)

APPSTORE_MIT_ALLOWED_APP_OBJECTS: frozenset[str] = frozenset(
    {
        "AudioHapticsService.o",
        "BleChessTransport.o",
        "BloodFFI.o",
        "ChessComService.o",
        "ClipboardClassifier.o",
        "EngineSupervisor.o",
        "JChess.o",
        "JChess-AppStoreMit.o",
        "JChess-AppStoreMit_vers.o",
        "JChess-Swift.o",
        "JChessApp.o",
        "JChessSurfaceHost.o",
        "JChess_vers.o",
        "LichessService.o",
        "Maia2OrtBridge.o",
        "Maia2Service.o",
        "SentryService.o",
        "SystemServices.o",
        "master.o",
    }
)

_LINK_MAP_OBJ_LINE_RE = re.compile(r"^\[\s*\d+\]\s+(.+)$")
_LINK_MAP_ARCHIVE_MEMBER_RE = re.compile(r"^(.+)\(([^()]+)\)$")
_APPSTORE_MIT_APP_OBJ_RE = re.compile(r"/jchess-appstoremit\.build/objects-normal/[^/]+/([^/]+\.o)$")
_APPSTORE_MIT_DIRECT_PRODUCT_OBJ_RE = re.compile(r"/build/products/[^/]+/([^/]+\.o)$")
_APPSTORE_MIT_SENTRY_TARGET_OBJ_RE = re.compile(
    r"/(?:sentry|sentryprivate|sentrycrash|sentrycpphelper)\.build/objects-normal/[^/]+/([^/]+\.o)$"
)
_APPLE_TOOLCHAIN_PREFIXES: tuple[str, ...] = (
    "/applications/xcode",
    "/library/developer/",
    "/system/library/",
    "/usr/lib/",
)
_APPLE_TOOLCHAIN_MARKERS: tuple[str, ...] = (
    ".sdk/system/library/",
    ".sdk/usr/lib/",
    "toolchains/xcodedefault.xctoolchain/",
    "/platforms/iphoneos.platform/",
    "/platforms/iphonesimulator.platform/",
)
_APPLE_RUNTIME_ARCHIVE_RE = re.compile(r"^lib(?:clang_rt\.|swift|arclite_)[a-z0-9_.\-]+\.a$", re.IGNORECASE)

DISALLOWED_APPSTORE_WEIGHT_EXTENSIONS: tuple[str, ...] = (
    ".nnue",
    ".pb.gz",
    ".nn",
    ".bin",
    ".onnx",
)

PATRICIA_EXPORTED_SYMBOLS: tuple[str, ...] = (
    "_jchess_uci_start",
    "_jchess_uci_send",
    "_jchess_uci_read",
    "_jchess_uci_stop",
    "_jchess_uci_running",
    "_jchess_uci_last_fault",
)

PATRICIA_REACHABLE_SOURCES: tuple[str, ...] = (
    "bitboard.h",
    "defs.h",
    "human.h",
    "incbin.h",
    "movegen.h",
    "movepick.h",
    "nnue.h",
    "params.h",
    "position.h",
    "search.h",
    "simd.h",
    "tm.h",
    "utils.h",
    "fathom/src/tbprobe.c",
    "fathom/src/tbprobe.h",
)

_EXIT_CALL_RE = re.compile(r"\b(?:std::)?exit\s*\(")
_GENERIC_EXIT_CALL_RE = re.compile(r"(?<![.\w>])(?:std::exit\s*\(|_?[eE]xit\s*\(\s*[^)\s])")
_ABORT_CALL_RE = re.compile(r"(?<![.\w>])(?:std::)?abort\s*\(")
_POST_BARRIER_STOP_RESET_RE = re.compile(
    r"(idle_barrier\.arrive_and_wait\(\);\s*\r?\n\s*)"
    r"thread_data\.stop\s*=\s*false;\s*\r?\n"
    r"(\s*iterative_deepen\(position,\s*thread_info,\s*TT\);)"
)


def verify_flavor_licenses(flavor: str) -> list[str]:
    engines = FLAVOR_ENGINES[flavor]
    for eng in engines:
        manifest_path = NATIVE_DIR / f"{eng}.json"
        if not manifest_path.is_file():
            raise RuntimeError(f"missing native engine manifest: {manifest_path}")
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        lic = str(data.get("license", ""))
        if flavor == "appstore_mit" and lic != "MIT":
            raise RuntimeError(f"AppStoreMit flavor refuses non-MIT engine {eng!r} (license={lic!r})")
        if flavor == "sideload_full":
            if eng == "patricia" and lic != "MIT":
                raise RuntimeError(f"SideloadFull expects MIT Patricia (license={lic!r})")
            if eng != "patricia" and not lic.startswith("GPL-3.0"):
                raise RuntimeError(f"SideloadFull expects GPL-3.0* engine {eng!r} (license={lic!r})")
    ort_manifest = NATIVE_DIR / "onnxruntime_ios.json"
    if not ort_manifest.is_file():
        raise RuntimeError(f"missing ONNX Runtime iOS manifest: {ort_manifest}")
    ort_data = json.loads(ort_manifest.read_text(encoding="utf-8"))
    if str(ort_data.get("license", "")) != "MIT":
        raise RuntimeError(f"onnxruntime_ios.json must be MIT (got {ort_data.get('license')!r})")
    return engines


def _is_apple_sdk_or_toolchain_path(path_lower: str) -> bool:
    return any(path_lower.startswith(prefix) for prefix in _APPLE_TOOLCHAIN_PREFIXES) or any(
        marker in path_lower for marker in _APPLE_TOOLCHAIN_MARKERS
    )


def _is_allowed_appstore_mit_link_entry(entry: str) -> bool:
    low = entry.lower()
    if low in APPSTORE_MIT_ALLOWED_SYNTHETIC_OBJECTS:
        return True
    member_match = _LINK_MAP_ARCHIVE_MEMBER_RE.match(entry)
    if member_match is not None:
        archive_path = member_match.group(1)
        archive_low = archive_path.lower()
        archive_name = Path(archive_path).name
        if archive_name in APPSTORE_MIT_ALLOWED_STATIC_ARCHIVES:
            return True
        if archive_low.endswith("/onnxruntime.framework/onnxruntime") or archive_low.endswith(
            "/onnxruntime.framework/versions/a/onnxruntime"
        ):
            return True
        if (
            archive_low.endswith("/sentry.framework/sentry")
            or archive_low.endswith("/sentry.framework/versions/a/sentry")
            or archive_low.endswith("/sentryprivate.framework/sentryprivate")
            or archive_low.endswith("/sentryprivate.framework/versions/a/sentryprivate")
        ):
            return True
        if _is_apple_sdk_or_toolchain_path(archive_low) and _APPLE_RUNTIME_ARCHIVE_RE.match(archive_name):
            return True
        return False

    if _is_apple_sdk_or_toolchain_path(low):
        return True
    if low.endswith(".o"):
        obj_name = Path(entry).name
        if obj_name in APPSTORE_MIT_ALLOWED_STANDALONE_OBJECTS and (
            _APPSTORE_MIT_DIRECT_PRODUCT_OBJ_RE.search(low) is not None
            or _APPSTORE_MIT_SENTRY_TARGET_OBJ_RE.search(low) is not None
        ):
            return True
        if obj_name in APPSTORE_MIT_ALLOWED_APP_OBJECTS and _APPSTORE_MIT_APP_OBJ_RE.search(low) is not None:
            return True
    return False


def verify_link_map_compliance(link_map_path: Path, flavor: str) -> None:
    """Inspect an Apple ld64/ld-prime Release link map to enforce a strict positive allowlist
    of approved static archives/objects and reject any unexpected or GPL engine inputs."""
    if not link_map_path.is_file():
        raise RuntimeError(f"Release link map not found: {link_map_path}")
    text = link_map_path.read_text(encoding="utf-8", errors="replace")
    if "# Object files:" not in text:
        raise RuntimeError(f"Release link map {link_map_path.name} missing '# Object files:' section")

    obj_lines: list[str] = []
    in_objects = False
    for line in text.splitlines():
        if line.startswith("# Object files:"):
            in_objects = True
            continue
        if in_objects and line.startswith("# "):
            break
        if in_objects and line.strip():
            obj_lines.append(line.strip())

    if not obj_lines:
        raise RuntimeError(f"Release link map {link_map_path.name} has zero linked object entries")

    if flavor == "appstore_mit":
        forbidden_hits = [
            line
            for line in obj_lines
            if any(marker in line.lower() for marker in GPL_LINK_MAP_FORBIDDEN_MARKERS)
        ]
        if forbidden_hits:
            raise RuntimeError(
                f"AppStoreMit Release link map {link_map_path.name} links forbidden engine inputs: "
                f"{forbidden_hits[:5]}"
            )

        unapproved_hits: list[str] = []
        has_patricia_archive = False
        for line in obj_lines:
            parsed = _LINK_MAP_OBJ_LINE_RE.match(line)
            if parsed is None:
                unapproved_hits.append(line)
                continue
            entry = parsed.group(1).strip()
            if not _is_allowed_appstore_mit_link_entry(entry):
                unapproved_hits.append(line)
                continue
            member_match = _LINK_MAP_ARCHIVE_MEMBER_RE.match(entry)
            if member_match is not None and Path(member_match.group(1)).name == "libjchess_patricia.a":
                has_patricia_archive = True

        if unapproved_hits:
            raise RuntimeError(
                f"AppStoreMit Release link map {link_map_path.name} links unapproved archive/object(s): "
                f"{unapproved_hits[:5]}"
            )
        if not has_patricia_archive:
            raise RuntimeError(
                f"AppStoreMit Release link map {link_map_path.name} does not reference static Patricia bridge"
            )
    elif flavor == "sideload_full":
        forbidden_hits = [
            line
            for line in obj_lines
            if any(marker in line.lower() for marker in GPL_LINK_MAP_FORBIDDEN_MARKERS)
        ]
        if forbidden_hits:
            raise RuntimeError(
                f"SideloadFull main app link map {link_map_path.name} must not link GPL engine objects "
                f"(GPL engines must be dynamically embedded frameworks): {forbidden_hits[:5]}"
            )
        has_patricia_archive = False
        for line in obj_lines:
            parsed = _LINK_MAP_OBJ_LINE_RE.match(line)
            if parsed is None:
                continue
            entry = parsed.group(1).strip()
            member_match = _LINK_MAP_ARCHIVE_MEMBER_RE.match(entry)
            if member_match is not None and Path(member_match.group(1)).name == "libjchess_patricia.a":
                has_patricia_archive = True
                break
        if not has_patricia_archive:
            raise RuntimeError(
                f"SideloadFull link map {link_map_path.name} does not reference static Patricia bridge"
            )


def _verify_privacy_manifest_contents(parsed_privacy: dict[object, object], ipa_name: str) -> None:
    tracking = parsed_privacy.get("NSPrivacyTracking")
    if not isinstance(tracking, bool) or tracking is not False:
        raise RuntimeError(f"IPA {ipa_name} PrivacyInfo.xcprivacy must declare NSPrivacyTracking = false")

    tracking_domains = parsed_privacy.get("NSPrivacyTrackingDomains")
    if not isinstance(tracking_domains, list) or len(tracking_domains) != 0:
        raise RuntimeError(
            f"IPA {ipa_name} PrivacyInfo.xcprivacy must declare empty NSPrivacyTrackingDomains array"
        )

    api_types = parsed_privacy.get("NSPrivacyAccessedAPITypes")
    if not isinstance(api_types, list) or not api_types:
        raise RuntimeError(f"IPA {ipa_name} PrivacyInfo.xcprivacy missing non-empty NSPrivacyAccessedAPITypes")
    found_categories: set[str] = set()
    for entry in api_types:
        if not isinstance(entry, dict):
            raise RuntimeError(f"IPA {ipa_name} PrivacyInfo.xcprivacy has non-dict NSPrivacyAccessedAPITypes entry")
        cat = entry.get("NSPrivacyAccessedAPIType")
        reasons = entry.get("NSPrivacyAccessedAPITypeReasons")
        if not isinstance(cat, str) or not cat.strip():
            raise RuntimeError(f"IPA {ipa_name} PrivacyInfo.xcprivacy has empty NSPrivacyAccessedAPIType")
        if cat in found_categories:
            raise RuntimeError(f"IPA {ipa_name} PrivacyInfo.xcprivacy has duplicate API category {cat!r}")
        if cat not in EXPECTED_PRIVACY_API_REASONS:
            raise RuntimeError(
                f"IPA {ipa_name} PrivacyInfo.xcprivacy declares unexpected API category {cat!r}"
            )
        if not isinstance(reasons, list) or not reasons or not all(isinstance(r, str) and r and r == r.strip() for r in reasons):
            raise RuntimeError(
                f"IPA {ipa_name} PrivacyInfo.xcprivacy category {cat!r} missing or malformed NSPrivacyAccessedAPITypeReasons"
            )
        if len(reasons) != len(set(reasons)):
            raise RuntimeError(
                f"IPA {ipa_name} PrivacyInfo.xcprivacy category {cat!r} has duplicate reason code(s)"
            )
        expected_reasons = EXPECTED_PRIVACY_API_REASONS[cat]
        actual_reasons = frozenset(reasons)
        if actual_reasons != expected_reasons:
            raise RuntimeError(
                f"IPA {ipa_name} PrivacyInfo.xcprivacy category {cat!r} has invalid reason code(s) "
                f"{sorted(actual_reasons)} (expected {sorted(expected_reasons)})"
            )
        found_categories.add(cat)
    missing_cats = sorted(REQUIRED_PRIVACY_API_CATEGORIES - found_categories)
    if missing_cats:
        raise RuntimeError(
            f"IPA {ipa_name} PrivacyInfo.xcprivacy missing required API categories: {missing_cats}"
        )

    collected = parsed_privacy.get("NSPrivacyCollectedDataTypes")
    if not isinstance(collected, list) or not collected:
        raise RuntimeError(
            f"IPA {ipa_name} PrivacyInfo.xcprivacy missing non-empty NSPrivacyCollectedDataTypes array"
        )
    found_collected: set[str] = set()
    for entry in collected:
        if not isinstance(entry, dict):
            raise RuntimeError(
                f"IPA {ipa_name} PrivacyInfo.xcprivacy has non-dict NSPrivacyCollectedDataTypes entry"
            )
        dtype = entry.get("NSPrivacyCollectedDataType")
        if not isinstance(dtype, str) or not dtype.strip():
            raise RuntimeError(f"IPA {ipa_name} PrivacyInfo.xcprivacy has empty NSPrivacyCollectedDataType")
        if dtype in found_collected:
            raise RuntimeError(f"IPA {ipa_name} PrivacyInfo.xcprivacy has duplicate collected type {dtype!r}")
        if dtype not in EXPECTED_PRIVACY_COLLECTED_PURPOSES:
            raise RuntimeError(
                f"IPA {ipa_name} PrivacyInfo.xcprivacy declares unexpected collected type {dtype!r}"
            )
        if entry.get("NSPrivacyCollectedDataTypeTracking") is not False:
            raise RuntimeError(
                f"IPA {ipa_name} PrivacyInfo.xcprivacy collected type {dtype!r} must set Tracking=false"
            )
        if entry.get("NSPrivacyCollectedDataTypeLinked") is not False:
            raise RuntimeError(
                f"IPA {ipa_name} PrivacyInfo.xcprivacy collected type {dtype!r} must set Linked=false"
            )
        purposes = entry.get("NSPrivacyCollectedDataTypePurposes")
        if not isinstance(purposes, list) or not purposes or not all(isinstance(p, str) and p and p == p.strip() for p in purposes):
            raise RuntimeError(
                f"IPA {ipa_name} PrivacyInfo.xcprivacy collected type {dtype!r} missing or malformed NSPrivacyCollectedDataTypePurposes"
            )
        if len(purposes) != len(set(purposes)):
            raise RuntimeError(
                f"IPA {ipa_name} PrivacyInfo.xcprivacy collected type {dtype!r} has duplicate purpose(s)"
            )
        expected_purposes = EXPECTED_PRIVACY_COLLECTED_PURPOSES[dtype]
        actual_purposes = frozenset(purposes)
        if actual_purposes != expected_purposes:
            raise RuntimeError(
                f"IPA {ipa_name} PrivacyInfo.xcprivacy collected type {dtype!r} has invalid purpose(s) "
                f"{sorted(actual_purposes)} (expected {sorted(expected_purposes)})"
            )
        found_collected.add(dtype)
    missing_collected = sorted(REQUIRED_PRIVACY_COLLECTED_TYPES - found_collected)
    if missing_collected:
        raise RuntimeError(
            f"IPA {ipa_name} PrivacyInfo.xcprivacy missing required collected data declarations: {missing_collected}"
        )


def verify_ipa_flavor_compliance(ipa_path: Path, flavor: str, link_map: Path | None = None) -> None:
    """Hard-fail if an IPA lacks a single valid Payload/<App>.app root, Info.plist, declared
    executable, expected PrivacyInfo.xcprivacy declarations, or if an AppStoreMit IPA contains
    any non-allowlisted framework, GPL engine marker, or bundled weight/model file."""
    if not ipa_path.is_file():
        raise RuntimeError(f"IPA not found: {ipa_path}")
    with zipfile.ZipFile(ipa_path, "r") as zf:
        infos = {info.filename: info for info in zf.infolist()}
        names = list(infos.keys())

        app_root_re = re.compile(r"^(Payload/[^/]+\.app)(?:/|$)")
        app_roots = sorted({m.group(1) for n in names if (m := app_root_re.match(n)) is not None})
        if len(app_roots) != 1:
            raise RuntimeError(
                f"IPA {ipa_path.name} must contain exactly one Payload/<App>.app root (found {app_roots})"
            )
        app_root = app_roots[0]

        info_plist_entry = f"{app_root}/Info.plist"
        if info_plist_entry not in infos:
            raise RuntimeError(f"IPA {ipa_path.name} is missing {info_plist_entry}")
        try:
            parsed_info = plistlib.loads(zf.read(info_plist_entry))
        except Exception as exc:
            raise RuntimeError(f"IPA {ipa_path.name} has invalid Info.plist: {exc}") from exc
        if not isinstance(parsed_info, dict):
            raise RuntimeError(f"IPA {ipa_path.name} Info.plist root must be a plist dict")

        bundle_exec = parsed_info.get("CFBundleExecutable")
        if not isinstance(bundle_exec, str) or not bundle_exec.strip() or "/" in bundle_exec:
            raise RuntimeError(f"IPA {ipa_path.name} Info.plist missing valid CFBundleExecutable")
        exec_entry = f"{app_root}/{bundle_exec}"
        if exec_entry not in infos or infos[exec_entry].file_size == 0:
            raise RuntimeError(f"IPA {ipa_path.name} missing non-empty declared executable {exec_entry}")

        bundle_id = parsed_info.get("CFBundleIdentifier")
        if not isinstance(bundle_id, str) or not bundle_id.strip():
            raise RuntimeError(f"IPA {ipa_path.name} Info.plist missing valid CFBundleIdentifier")

        privacy_entry = f"{app_root}/PrivacyInfo.xcprivacy"
        if privacy_entry not in infos:
            raise RuntimeError(f"IPA {ipa_path.name} is missing Payload/<App>.app/PrivacyInfo.xcprivacy")
        try:
            parsed_privacy = plistlib.loads(zf.read(privacy_entry))
        except Exception as exc:
            raise RuntimeError(f"IPA {ipa_path.name} has invalid PrivacyInfo.xcprivacy XML: {exc}") from exc
        if not isinstance(parsed_privacy, dict):
            raise RuntimeError(f"IPA {ipa_path.name} PrivacyInfo.xcprivacy root must be a plist dict")
        _verify_privacy_manifest_contents(parsed_privacy, ipa_path.name)

    if flavor == "appstore_mit":
        fw_re = re.compile(r"^Payload/[^/]+\.app/Frameworks/([^/]+\.framework)(?:/|$)")
        embedded_frameworks = sorted({m.group(1) for n in names if (m := fw_re.match(n)) is not None})
        disallowed_frameworks = [fw for fw in embedded_frameworks if fw not in APPSTORE_MIT_ALLOWED_FRAMEWORKS]
        if disallowed_frameworks:
            raise RuntimeError(
                f"AppStoreMit IPA {ipa_path.name} embeds non-allowlisted framework(s): "
                f"{disallowed_frameworks} (allowed: {sorted(APPSTORE_MIT_ALLOWED_FRAMEWORKS)})"
            )
        forbidden = [
            n
            for n in names
            if any(marker in n for marker in GPL_IOS_FRAMEWORK_MARKERS)
            or n.lower().endswith(DISALLOWED_APPSTORE_WEIGHT_EXTENSIONS)
            or "/engineresources/" in n.lower()
            or "/engine-resources/" in n.lower()
        ]
        if forbidden:
            raise RuntimeError(
                f"AppStoreMit IPA {ipa_path.name} contains disallowed engine/weight artifacts: {forbidden[:5]}"
            )
    elif flavor == "sideload_full":
        fw_re = re.compile(r"^Payload/[^/]+\.app/Frameworks/([^/]+\.framework)(?:/|$)")
        embedded_frameworks = sorted({m.group(1) for n in names if (m := fw_re.match(n)) is not None})
        allowed_sideload_frameworks = (
            frozenset(SIDELOAD_FULL_FRAMEWORKS)
            | APPSTORE_MIT_ALLOWED_FRAMEWORKS
            | frozenset({"Sentry.framework"})
        )
        unexpected = [fw for fw in embedded_frameworks if fw not in allowed_sideload_frameworks]
        if unexpected:
            raise RuntimeError(
                f"SideloadFull IPA {ipa_path.name} embeds unexpected framework(s): {unexpected}"
            )
        missing_fws: list[str] = []
        for fw in SIDELOAD_FULL_FRAMEWORKS:
            fw_bin = f"{app_root}/Frameworks/{fw}/{fw.removesuffix('.framework')}"
            if fw_bin not in infos or infos[fw_bin].file_size == 0:
                missing_fws.append(fw)
        if missing_fws:
            raise RuntimeError(
                f"SideloadFull IPA {ipa_path.name} missing required embedded GPL framework(s): {missing_fws}"
            )
        missing_res = [
            rel
            for rel in SIDELOAD_FULL_REQUIRED_RESOURCES
            if f"{app_root}/{rel}" not in infos or infos[f"{app_root}/{rel}"].file_size == 0
        ]
        if missing_res:
            raise RuntimeError(
                f"SideloadFull IPA {ipa_path.name} missing required EngineResources weight(s): {missing_res}"
            )

    if link_map is not None:
        verify_link_map_compliance(link_map, flavor)


def _safe_extract_zip(zf: zipfile.ZipFile, dest: Path) -> None:
    dest_resolved = dest.resolve()
    for info in zf.infolist():
        target = (dest_resolved / info.filename).resolve()
        if not str(target).startswith(str(dest_resolved)):
            raise RuntimeError(f"unsafe zip path traversal entry: {info.filename}")
        if info.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_f, target.open("wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f)


def _stage_ort_headers(
    fw_path: Path,
    include_dir: Path = DEFAULT_ORT_INCLUDE_OUT,
    nupkg_path: Path | None = None,
) -> Path:
    """Stage ONNX Runtime C/C++ headers into build/ios/include/onnxruntime/ so
    `#include <onnxruntime/onnxruntime_c_api.h>` resolves cleanly in Xcode."""
    if include_dir.exists():
        shutil.rmtree(include_dir)
    include_dir.mkdir(parents=True, exist_ok=True)

    header_candidates = (
        fw_path / "ios-arm64/onnxruntime.framework/Headers",
        fw_path / "ios-arm64_x86_64-simulator/onnxruntime.framework/Headers",
        fw_path / "ios-arm64/Headers",
        fw_path / "Headers",
    )
    copied = 0
    for src_dir in header_candidates:
        if src_dir.is_dir():
            for hdr in sorted(src_dir.glob("*.h")):
                shutil.copy2(hdr, include_dir / hdr.name)
                copied += 1
            if copied > 0:
                break

    if copied == 0 and nupkg_path is not None and nupkg_path.is_file():
        with zipfile.ZipFile(nupkg_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                norm = info.filename.replace("\\", "/")
                if norm.startswith("build/native/include/") and norm.endswith(".h"):
                    dest = include_dir / Path(norm).name
                    with zf.open(info, "r") as src_f, dest.open("wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)
                    copied += 1

    c_api_hdr = include_dir / "onnxruntime_c_api.h"
    if not c_api_hdr.is_file():
        raise RuntimeError(f"failed to stage ONNX Runtime headers into {include_dir} (missing onnxruntime_c_api.h)")
    return include_dir


def fetch_onnxruntime_ios_xcframework(
    out_dir: Path,
    include_dir: Path = DEFAULT_ORT_INCLUDE_OUT,
) -> Path:
    """Fetch SHA-256-verified Microsoft.ML.OnnxRuntime NuGet package, extract onnxruntime.xcframework,
    and stage ONNX Runtime headers into build/ios/include/onnxruntime/."""
    pins = json.loads((NATIVE_DIR / "onnxruntime_ios.json").read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    fw_path = out_dir / "onnxruntime.xcframework"
    marker = fw_path / ".jchess_ort_version"
    cache = ROOT / "build/ios/cache"
    nupkg = cache / f"microsoft.ml.onnxruntime.{pins['version']}.nupkg"
    if fw_path.is_dir() and marker.is_file() and marker.read_text(encoding="utf-8").strip() == str(pins["version"]):
        if not (include_dir / "onnxruntime_c_api.h").is_file():
            _stage_ort_headers(fw_path, include_dir, nupkg if nupkg.is_file() else None)
        print(f"OK: cached {fw_path} ({pins['version']}, headers in {include_dir})")
        return fw_path

    cache.mkdir(parents=True, exist_ok=True)
    fetch_verified(pins["url"], nupkg, pins["sha256"])

    if fw_path.exists():
        shutil.rmtree(fw_path)
    with zipfile.ZipFile(nupkg, "r") as outer:
        xc_bytes = outer.read(pins["xcframework_entry"])
    with zipfile.ZipFile(io.BytesIO(xc_bytes), "r") as inner:
        _safe_extract_zip(inner, out_dir)

    dev_slice = fw_path / "ios-arm64/onnxruntime.framework/onnxruntime"
    sim_slice = fw_path / "ios-arm64_x86_64-simulator/onnxruntime.framework/onnxruntime"
    if not dev_slice.is_file() or not sim_slice.is_file():
        raise RuntimeError(f"extracted {fw_path} missing expected iOS slices")
    _stage_ort_headers(fw_path, include_dir, nupkg)
    marker.write_text(str(pins["version"]), encoding="utf-8")
    print(f"OK: extracted {fw_path} ({pins['version']}, device + simulator slices & headers verified)")
    return fw_path


def _write_framework_plist(plist_path: Path, name: str, bundle_id: str, version: str, sdk: str) -> None:
    if sdk == "iphoneos":
        supported_platform = "iPhoneOS"
    elif sdk == "iphonesimulator":
        supported_platform = "iPhoneSimulator"
    else:
        raise ValueError(f"unsupported iOS SDK for framework Info.plist: {sdk!r}")
    plist_path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n'
        "<dict>\n"
        "  <key>CFBundleDevelopmentRegion</key><string>en</string>\n"
        f"  <key>CFBundleExecutable</key><string>{xml_escape(name)}</string>\n"
        f"  <key>CFBundleIdentifier</key><string>{xml_escape(bundle_id)}</string>\n"
        "  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>\n"
        f"  <key>CFBundleName</key><string>{xml_escape(name)}</string>\n"
        "  <key>CFBundlePackageType</key><string>FMWK</string>\n"
        f"  <key>CFBundleShortVersionString</key><string>{xml_escape(version)}</string>\n"
        "  <key>CFBundleVersion</key><string>1</string>\n"
        f"  <key>CFBundleSupportedPlatforms</key><array><string>{supported_platform}</string></array>\n"
        "  <key>UIDeviceFamily</key><array><integer>1</integer><integer>2</integer></array>\n"
        "  <key>MinimumOSVersion</key><string>16.0</string>\n"
        "</dict>\n"
        "</plist>\n",
        encoding="utf-8",
    )


def _strip_c_comments(text: str) -> str:
    """Remove // and /* */ comments so exit() grep checks inspect executable code only."""
    no_block = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", no_block)


def patch_patricia_sources_for_ios(src_dir: Path) -> int:
    """Patch reachable exit()/std::exit() calls out of staged Patricia 5.1 sources so
    malformed FENs or tablebase allocation errors never terminate the iOS host process.
    Returns total patched call sites."""
    patched_sites = 0

    bitboard_h = src_dir / "bitboard.h"
    if bitboard_h.is_file():
        raw = bitboard_h.read_bytes().decode("utf-8")
        new_raw, count = re.subn(r"\bexit\s*\(\s*1\s*\)\s*;", "return;", raw)
        if count > 0:
            bitboard_h.write_bytes(new_raw.encode("utf-8"))
            patched_sites += count

    position_h = src_dir / "position.h"
    if position_h.is_file():
        raw = position_h.read_bytes().decode("utf-8")
        # 1. set_board() (void) -> return;
        raw, c1 = re.subn(
            r'(printf\("Error parsing FEN: %s\\n",\s*f\.c_str\(\)\);\s*\r?\n\s*)std::exit\s*\(\s*1\s*\)\s*;',
            r"\1return;",
            raw,
        )
        # 2. export_fen() (std::string) -> return "";
        raw, c2 = re.subn(
            r'(print_board\(position\);\s*\r?\n\s*)std::exit\s*\(\s*1\s*\)\s*;',
            r'\1return "";',
            raw,
        )
        if c1 + c2 > 0:
            position_h.write_bytes(raw.encode("utf-8"))
            patched_sites += c1 + c2

    tbprobe_c = src_dir / "fathom/src/tbprobe.c"
    if tbprobe_c.is_file():
        raw = tbprobe_c.read_bytes().decode("utf-8")
        # 1. map_tb() -> close_tb(fd); return NULL;
        raw, c1 = re.subn(
            r'(fprintf\(stderr,\s*"Could not map %s%s into memory\.\\n",\s*name,\s*suffix\);\s*\r?\n\s*)exit\s*\(\s*EXIT_FAILURE\s*\)\s*;',
            r"\1close_tb(fd); return NULL;",
            raw,
        )
        # 2. tb_init_impl() -> free partial allocations and return false;
        raw, c2 = re.subn(
            r'(fprintf\(stderr,\s*"Out of memory\.\\n"\);\s*\r?\n\s*)exit\s*\(\s*EXIT_FAILURE\s*\)\s*;',
            r"\1free(pieceEntry); free(pawnEntry); pieceEntry = NULL; pawnEntry = NULL; return false;",
            raw,
        )
        if c1 + c2 > 0:
            tbprobe_c.write_bytes(raw.encode("utf-8"))
            patched_sites += c1 + c2

    search_h = src_dir / "search.h"
    if search_h.is_file():
        raw = search_h.read_bytes().decode("utf-8")
        new_raw, count = _POST_BARRIER_STOP_RESET_RE.subn(
            r"\1// Patched by JChess iOS: pre-launch reset in patricia_ios_bridge.cpp is the sole stop reset.\n\2",
            raw,
        )
        if count != 1:
            raise RuntimeError(
                f"Patricia search.h did not match expected pinned post-barrier stop reset (matched {count} site(s))"
            )
        search_h.write_bytes(new_raw.encode("utf-8"))
        patched_sites += count

    return patched_sites


def verify_patricia_no_exit_calls(src_dir: Path) -> None:
    """Build-time grep gate: hard-fail if any reachable Patricia source compiled into
    libjchess_patricia.a still contains an exit()/std::exit() call or post-barrier stop reset."""
    violations: list[str] = []
    for rel in PATRICIA_REACHABLE_SOURCES:
        fpath = src_dir / rel
        if not fpath.is_file():
            continue
        code = _strip_c_comments(fpath.read_text(encoding="utf-8"))
        for lineno, line in enumerate(code.splitlines(), 1):
            if _EXIT_CALL_RE.search(line):
                violations.append(f"{rel}:{lineno}: {line.strip()}")
    if violations:
        raise RuntimeError(
            f"Reachable exit()/std::exit() call(s) found in Patricia iOS sources: {violations[:6]}"
        )
    search_h = src_dir / "search.h"
    if search_h.is_file():
        search_code = _strip_c_comments(search_h.read_text(encoding="utf-8"))
        if re.search(r"\bthread_data\.stop\s*=\s*false\s*;", search_code):
            raise RuntimeError(
                "Patricia search.h still contains thread_data.stop = false; (breaks early stop/shutdown)"
            )


def _write_patricia_bridge_header(header_path: Path) -> None:
    header_path.parent.mkdir(parents=True, exist_ok=True)
    header_path.write_text(
        "#ifndef JCHESS_PATRICIA_BRIDGE_H\n"
        "#define JCHESS_PATRICIA_BRIDGE_H\n\n"
        "#include <stdbool.h>\n"
        "#include <stddef.h>\n"
        "#include <stdint.h>\n\n"
        "#ifdef __cplusplus\n"
        'extern "C" {\n'
        "#endif\n\n"
        "int32_t  jchess_uci_start(const char *nnue_dir);\n"
        "int32_t  jchess_uci_send(const char *line);\n"
        "intptr_t jchess_uci_read(char *buf, size_t max_len);\n"
        "void     jchess_uci_stop(void);\n"
        "bool     jchess_uci_running(void);\n"
        "intptr_t jchess_uci_last_fault(char *buf, size_t max_len);\n\n"
        "#ifdef __cplusplus\n"
        "}\n"
        "#endif\n\n"
        "#endif // JCHESS_PATRICIA_BRIDGE_H\n",
        encoding="utf-8",
    )


def build_patricia_ios_xcframework(out_dir: Path) -> Path:
    """Compile Patricia 5.1 (MIT) with patricia_ios_bridge.cpp into a static library
    XCFramework (`JChessPatricia.xcframework` containing `libjchess_patricia.a`)."""
    if platform.system() != "Darwin":
        raise RuntimeError("build_patricia_ios_xcframework requires macOS with Xcode command-line tools")

    pins = json.loads((NATIVE_DIR / "patricia.json").read_text(encoding="utf-8"))
    cache = ROOT / "build/patricia"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = cache / f"patricia-{pins['version']}.tar.gz"
    fetch_verified(pins["url"], tarball, pins["sha256"])

    src_root = cache / pins["subdir"]
    if not src_root.exists():
        extract_tar_safe(tarball, cache)

    bridge_cpp = ROOT / "ios/Engines/patricia_ios_bridge.cpp"
    if not bridge_cpp.is_file():
        raise RuntimeError(f"missing Patricia iOS bridge: {bridge_cpp}")

    stage = ROOT / "build/ios/patricia-stage"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)

    # Copy Patricia src/ into stage before patching so the verified tarball extract stays pristine.
    patched_src = stage / "src"
    shutil.copytree(src_root / "src", patched_src)
    if not (patched_src / "search.h").is_file():
        raise RuntimeError(f"missing pinned Patricia search.h in {patched_src}")
    patched_count = patch_patricia_sources_for_ios(patched_src)
    if patched_count < 6:
        raise RuntimeError(f"expected >= 6 Patricia iOS patch sites (5 exit + 1 search.h stop reset), got {patched_count}")
    verify_patricia_no_exit_calls(patched_src)
    print(f"OK: patched {patched_count} Patricia site(s) and verified 0 reachable exit()/stop-reset issues", flush=True)

    headers_dir = stage / "headers"
    _write_patricia_bridge_header(headers_dir / "jchess_patricia_bridge.h")

    libs: list[Path] = []
    for sdk, target_triple in (
        ("iphoneos", "arm64-apple-ios16.0"),
        ("iphonesimulator", "arm64-apple-ios16.0-simulator"),
    ):
        sdk_path = subprocess.check_output(["xcrun", "--sdk", sdk, "--show-sdk-path"], text=True).strip()
        cc = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "clang"], text=True).strip()
        cxx = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "clang++"], text=True).strip()
        libtool = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "libtool"], text=True).strip()

        slice_dir = stage / sdk
        slice_dir.mkdir(parents=True, exist_ok=True)
        tb_obj = slice_dir / "tbprobe.o"
        bridge_obj = slice_dir / "patricia_ios_bridge.o"
        out_lib = slice_dir / "libjchess_patricia.a"

        print(f"Building static libjchess_patricia.a ({sdk} / {target_triple})...", flush=True)
        subprocess.run(
            [
                cc,
                "-O3",
                "-fPIC",
                "-fvisibility=hidden",
                "-target",
                target_triple,
                "-isysroot",
                sdk_path,
                "-c",
                str(patched_src / "fathom/src/tbprobe.c"),
                "-o",
                str(tb_obj),
            ],
            cwd=src_root,
            check=True,
        )
        subprocess.run(
            [
                cxx,
                "-O3",
                "-std=c++20",
                "-fPIC",
                "-fvisibility=hidden",
                "-target",
                target_triple,
                "-isysroot",
                sdk_path,
                "-I",
                str(patched_src),
                "-c",
                str(bridge_cpp),
                "-o",
                str(bridge_obj),
            ],
            cwd=src_root,
            check=True,
        )
        subprocess.run(
            [
                libtool,
                "-static",
                "-o",
                str(out_lib),
                str(bridge_obj),
                str(tb_obj),
            ],
            cwd=stage,
            check=True,
        )
        libs.append(out_lib)

    out_dir.mkdir(parents=True, exist_ok=True)
    xcfw = out_dir / "JChessPatricia.xcframework"
    if xcfw.exists():
        shutil.rmtree(xcfw)
    cmd = ["xcodebuild", "-create-xcframework"]
    for lib_path in libs:
        cmd.extend(["-library", str(lib_path), "-headers", str(headers_dir)])
    cmd.extend(["-output", str(xcfw)])
    subprocess.run(cmd, check=True)
    built_slices = sorted(xcfw.glob("*/libjchess_patricia.a"))
    if len(built_slices) < 2:
        raise RuntimeError(f"packaged {xcfw} missing expected static libjchess_patricia.a slices: {built_slices}")
    print(f"OK: packaged static {xcfw} ({len(built_slices)} slices)")
    return xcfw


def _verify_dynamic_exported_symbols(dylib_path: Path, engine_label: str) -> None:
    """Hard-fail unless the dynamic framework Mach-O exports strictly the 6 C-ABI symbols."""
    out = subprocess.check_output(["nm", "-gU", str(dylib_path)], text=True)
    exported: set[str] = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1] in ("T", "D", "S", "B", "R"):
            exported.add(parts[2])
    expected = set(PATRICIA_EXPORTED_SYMBOLS)
    if exported != expected:
        raise RuntimeError(
            f"{engine_label} ({dylib_path.name}) exported symbols mismatch: "
            f"got {sorted(exported)}, expected {sorted(expected)}"
        )


def _package_dynamic_xcframework(
    fw_name: str,
    bundle_id: str,
    version: str,
    slice_dylibs: list[tuple[str, Path]],
    stage_dir: Path,
    out_dir: Path,
) -> Path:
    """Wrap device + simulator Mach-O dylibs into `.framework` bundles and create an `.xcframework`."""
    fw_bundles: list[Path] = []
    for sdk, dylib_path in slice_dylibs:
        _verify_dynamic_exported_symbols(dylib_path, f"{fw_name}/{sdk}")
        fw_dir = stage_dir / f"bundle-{sdk}" / f"{fw_name}.framework"
        if fw_dir.exists():
            shutil.rmtree(fw_dir)
        fw_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(dylib_path, fw_dir / fw_name)
        _write_framework_plist(fw_dir / "Info.plist", fw_name, bundle_id, version, sdk)
        fw_bundles.append(fw_dir)

    out_dir.mkdir(parents=True, exist_ok=True)
    xcfw = out_dir / f"{fw_name}.xcframework"
    if xcfw.exists():
        shutil.rmtree(xcfw)
    cmd = ["xcodebuild", "-create-xcframework"]
    for fw_dir in fw_bundles:
        cmd.extend(["-framework", str(fw_dir)])
    cmd.extend(["-output", str(xcfw)])
    subprocess.run(cmd, check=True)
    built_bins = sorted(xcfw.glob(f"*/{fw_name}.framework/{fw_name}"))
    if len(built_bins) < 2:
        raise RuntimeError(f"packaged {xcfw} missing expected dynamic slices: {built_bins}")
    print(f"OK: packaged dynamic {xcfw} ({len(built_bins)} slices, strictly 6 C-ABI exports)")
    return xcfw


def _scan_no_exit_or_abort(root_dir: Path, files: list[Path], engine_label: str) -> None:
    violations: list[str] = []
    for fpath in files:
        if not fpath.is_file():
            continue
        code = _strip_c_comments(fpath.read_text(encoding="utf-8", errors="replace"))
        rel = fpath.relative_to(root_dir)
        for lineno, line in enumerate(code.splitlines(), 1):
            if _GENERIC_EXIT_CALL_RE.search(line) or _ABORT_CALL_RE.search(line):
                violations.append(f"{rel}:{lineno}: {line.strip()}")
    if violations:
        raise RuntimeError(
            f"Reachable exit()/abort() call(s) found in {engine_label} iOS sources: {violations[:8]}"
        )


def _replace_exact(
    path: Path,
    pattern: str,
    replacement: str,
    expected_min: int = 1,
    flags: int = 0,
    *,
    regex_repl: bool = False,
) -> int:
    raw = path.read_text(encoding="utf-8")
    if regex_repl:
        new_raw, count = re.subn(pattern, replacement, raw, flags=flags)
    else:
        new_raw, count = re.subn(pattern, lambda _m: replacement, raw, flags=flags)
    if count < expected_min:
        raise RuntimeError(
            f"{path.name}: expected >= {expected_min} match(es) for {pattern!r}, got {count}"
        )
    path.write_text(new_raw, encoding="utf-8")
    return count


def patch_stockfish_sources_for_ios(src_dir: Path) -> int:
    """Patch staged Stockfish 19 sources for iOS dynamic framework embedding:
    - Redirect `sync_cout` to `jchess_stockfish_ostream()`
    - Disable POSIX SHM on iOS (`shm.h`)
    - Add `UCIEngine::jchess_process_line(const std::string&)`
    - Strip every reachable `exit()`/`std::exit()`/`abort()` call."""
    patched = 0

    # 1. misc.h: redirect sync_cout & declare bridge hooks
    patched += _replace_exact(
        src_dir / "misc.h",
        r"#define sync_cout std::cout << IO_LOCK",
        'extern "C" std::ostream& jchess_stockfish_ostream(void);\n'
        'extern "C" void jchess_stockfish_record_fault(const char*);\n'
        "#define sync_cout jchess_stockfish_ostream() << IO_LOCK",
    )
    # 1b. Redirect direct `std::cout` calls (e.g. `on_bestmove`'s `std::cout << " ponder " ... << sync_endl`)
    # so entire UCI lines including `sync_endl` flush into `jchess_stockfish_ostream()`.
    for sf_rel in ("uci.cpp", "engine.cpp", "search.cpp", "misc.cpp"):
        sf_file = src_dir / sf_rel
        if sf_file.is_file():
            sf_raw = sf_file.read_text(encoding="utf-8")
            if "std::cout" in sf_raw:
                sf_file.write_text(sf_raw.replace("std::cout", "jchess_stockfish_ostream()"), encoding="utf-8")
                patched += 1

    # 2. shm.h: skip USE_UNIX_SHM on iOS sandbox
    patched += _replace_exact(
        src_dir / "shm.h",
        r"defined\(__APPLE__\)",
        "(defined(__APPLE__) && !defined(__IPHONE_OS_VERSION_MIN_REQUIRED))",
    )

    # 3. uci.h: expose jchess_process_line & drop [[noreturn]] on terminate_on_critical_error
    patched += _replace_exact(
        src_dir / "uci.h",
        r"\bvoid loop\(\);",
        "void loop();\n    bool jchess_process_line(const std::string& cmd);",
    )
    patched += _replace_exact(
        src_dir / "uci.h",
        r"\[\[noreturn\]\]\s+void terminate_on_critical_error\(",
        "void terminate_on_critical_error(",
    )

    # 4. uci.cpp: patch terminate_on_critical_error + append jchess_process_line
    patched += _replace_exact(
        src_dir / "uci.cpp",
        r"\bstd::exit\s*\(\s*1\s*\)\s*;",
        'jchess_stockfish_record_fault(message.c_str()); return;',
    )
    uci_cpp = src_dir / "uci.cpp"
    uci_raw = uci_cpp.read_text(encoding="utf-8")
    helper_impl = (
        "\nbool UCIEngine::jchess_process_line(const std::string& cmd) {\n"
        "    currentCmd = cmd;\n"
        "    std::istringstream is(cmd);\n"
        "    std::string token;\n"
        "    is >> token;\n"
        '    if (token == "quit") { engine.stop(); return false; }\n'
        '    else if (token == "stop") { engine.stop(); }\n'
        '    else if (token == "ponderhit") { engine.set_ponderhit(false); }\n'
        '    else if (token == "uci") {\n'
        '        sync_cout << "id name " << engine_info(true) << "\\n"\n'
        '                  << engine.get_options() << sync_endl;\n'
        '        sync_cout << "uciok" << sync_endl;\n'
        "    }\n"
        '    else if (token == "setoption") { setoption(is); }\n'
        '    else if (token == "go") { go(is); }\n'
        '    else if (token == "position") { position(is); }\n'
        '    else if (token == "ucinewgame") { engine.search_clear(); }\n'
        '    else if (token == "isready") { sync_cout << "readyok" << sync_endl; }\n'
        '    else if (token == "d") { sync_cout << engine.visualize() << sync_endl; }\n'
        '    else if (token == "eval") { engine.trace_eval(); }\n'
        "    return true;\n"
        "}\n"
    )
    ns_close = "}  // namespace Stockfish"
    if ns_close not in uci_raw:
        raise RuntimeError("Stockfish uci.cpp missing expected namespace close marker")
    uci_cpp.write_text(uci_raw.replace(ns_close, helper_impl + "\n" + ns_close, 1), encoding="utf-8")
    patched += 1

    # 5. Strip reachable exit()/std::exit()/abort() calls across compiled Stockfish TUs
    patched += _replace_exact(
        src_dir / "memory.h",
        r"\[\[noreturn\]\]\s+inline void report_failed_allocation\(usize bytes\)\s*\{[^}]*\}",
        'inline void report_failed_allocation(usize bytes) {\n'
        '    std::cerr << "Failed to allocate " << bytes << " bytes." << std::endl;\n'
        '    return;\n'
        '}',
    )
    for rel, repl, expected_min in (
        ("nnue/network.cpp", 'jchess_stockfish_record_fault("stockfish_network_verify_failed"); return;', 1),
        ("thread.cpp", 'jchess_stockfish_record_fault("stockfish_thread_create_failed"); return;', 1),
        ("tt.cpp", 'jchess_stockfish_record_fault("stockfish_tt_alloc_failed"); return;', 1),
        ("ucioption.cpp", 'jchess_stockfish_record_fault("stockfish_duplicate_option"); return;', 1),
        ("misc.cpp", 'jchess_stockfish_record_fault("stockfish_log_open_failed"); return;', 1),
        ("memory.cpp", "return;", 2),
        ("benchmark.cpp", 'jchess_stockfish_record_fault("stockfish_benchmark_open_failed"); return list;', 1),
    ):
        patched += _replace_exact(
            src_dir / rel,
            r"\b(?:std::)?exit\s*\(\s*EXIT_FAILURE\s*\)\s*;",
            repl,
            expected_min=expected_min,
        )

    # numa.h: dead Linux/Win32 NUMA failure exits + unreachable abort()
    patched += _replace_exact(
        src_dir / "numa.h",
        r"\bstd::exit\s*\(\s*EXIT_FAILURE\s*\)\s*;",
        "(void)0;",
        expected_min=9,
    )
    patched += _replace_exact(
        src_dir / "numa.h",
        r"\babort\s*\(\s*\)\s*;",
        "return {};",
        expected_min=1,
    )

    # syzygy/tbprobe.cpp: map() & init_table() return nullptr, insert() returns void
    tb_cpp = src_dir / "syzygy/tbprobe.cpp"
    if tb_cpp.is_file():
        tb_raw = tb_cpp.read_text(encoding="utf-8")
        tb_raw, c_insert = re.subn(
            r'(std::cerr << "TB hash table size too low!" << std::endl;\s*\r?\n\s*)exit\s*\(\s*EXIT_FAILURE\s*\)\s*;',
            r"\1return;",
            tb_raw,
        )
        tb_raw, c_map = re.subn(
            r"\bexit\s*\(\s*EXIT_FAILURE\s*\)\s*;",
            "return nullptr;",
            tb_raw,
        )
        if c_insert != 1 or c_map < 7:
            raise RuntimeError(
                f"Stockfish syzygy/tbprobe.cpp exit patch count mismatch (insert={c_insert}, map={c_map})"
            )
        tb_cpp.write_text(tb_raw, encoding="utf-8")
        patched += c_insert + c_map

    return patched


def verify_stockfish_no_exit_calls(src_dir: Path) -> None:
    files = sorted(
        p
        for pat in (
            "*.h",
            "*.cpp",
            "nnue/*.h",
            "nnue/*.cpp",
            "nnue/features/*.h",
            "nnue/features/*.cpp",
            "nnue/layers/*.h",
            "syzygy/*.h",
            "syzygy/*.cpp",
        )
        for p in src_dir.glob(pat)
        if p.is_file() and p.name != "main.cpp"
    )
    _scan_no_exit_or_abort(src_dir, files, "Stockfish")


def patch_berserk_sources_for_ios(src_dir: Path) -> int:
    """Patch staged Berserk 14 sources for iOS dynamic framework embedding."""
    patched = 0

    # 1. Create prefix header redirecting printf -> jchess_berserk_printf
    (src_dir / "berserk_printf_redirect.h").write_text(
        "#ifndef JCHESS_BERSERK_PRINTF_REDIRECT_H\n"
        "#define JCHESS_BERSERK_PRINTF_REDIRECT_H\n"
        "#include <stdio.h>\n"
        "#ifdef __cplusplus\n"
        'extern "C" {\n'
        "#endif\n"
        "int jchess_berserk_printf(const char *fmt, ...);\n"
        "void jchess_berserk_record_fault(const char *msg);\n"
        "#ifdef __cplusplus\n"
        "}\n"
        "#endif\n"
        "#define printf(...) jchess_berserk_printf(__VA_ARGS__)\n"
        "#endif\n",
        encoding="utf-8",
    )
    patched += 1

    # 2. board.c: strip InitCuckoo() exit(1)
    patched += _replace_exact(
        src_dir / "board.c",
        r'printf\("Failed to set cuckoo tables\.\\n"\)\s*,\s*exit\s*\(\s*1\s*\)\s*;',
        'jchess_berserk_record_fault("berserk_cuckoo_init_failed"); return;',
    )

    # 3. pyrrhic/tbprobe.c: strip both exit(EXIT_FAILURE) calls
    tb_c = src_dir / "pyrrhic/tbprobe.c"
    raw_tb = tb_c.read_text(encoding="utf-8")
    raw_tb, c1 = re.subn(
        r'(fprintf\(stderr,\s*"Could not map %s%s into memory\.\\n",\s*name,\s*suffix\);\s*\r?\n\s*)exit\s*\(\s*EXIT_FAILURE\s*\)\s*;',
        r"\1close_tb(fd); return NULL;",
        raw_tb,
    )
    raw_tb, c2 = re.subn(
        r'(fprintf\(stderr,\s*"Out of memory\.\\n"\);\s*\r?\n\s*)exit\s*\(\s*EXIT_FAILURE\s*\)\s*;',
        r"\1free(pieceEntry); free(pawnEntry); pieceEntry = NULL; pawnEntry = NULL; return false;",
        raw_tb,
    )
    if c1 != 1 or c2 != 1:
        raise RuntimeError(f"Berserk pyrrhic/tbprobe.c exit patch count mismatch (c1={c1}, c2={c2})")
    tb_c.write_text(raw_tb, encoding="utf-8")
    patched += c1 + c2

    # 4. nn/evaluate.c: guard INCBIN under JCHESS_BERSERK_NO_EMBED + fix LoadNetwork InitLookupIndices & leaks
    eval_c = src_dir / "nn/evaluate.c"
    patched += _replace_exact(
        eval_c,
        r'#include "\.\./incbin\.h"\s*\r?\n\s*INCBIN\(Embed,\s*EVALFILE\);',
        '#ifndef JCHESS_BERSERK_NO_EMBED\n#include "../incbin.h"\nINCBIN(Embed, EVALFILE);\n#endif',
    )
    patched += _replace_exact(
        eval_c,
        r"void LoadDefaultNN\(\)\s*\{\s*InitLookupIndices\(\);\s*CopyData\(EmbedData\);\s*\}",
        "void LoadDefaultNN() {\n  InitLookupIndices();\n#ifndef JCHESS_BERSERK_NO_EMBED\n  CopyData(EmbedData);\n#endif\n}",
    )
    patched += _replace_exact(
        eval_c,
        r"uint8_t\*\s*data\s*=\s*malloc\(NETWORK_SIZE\);\s*\r?\n\s*if\s*\(fread\(data,\s*sizeof\(uint8_t\),\s*NETWORK_SIZE,\s*fin\)\s*!=\s*NETWORK_SIZE\)\s*\{\s*\r?\n\s*printf\(\"info string Error reading file at %s\\n\",\s*path\);\s*\r?\n\s*return 0;\s*\r?\n\s*\}\s*\r?\n\s*CopyData\(data\);",
        'uint8_t* data = malloc(NETWORK_SIZE);\n'
        '  if (data == NULL) {\n'
        '    fclose(fin);\n'
        '    return 0;\n'
        '  }\n'
        '  if (fread(data, sizeof(uint8_t), NETWORK_SIZE, fin) != NETWORK_SIZE) {\n'
        '    printf("info string Error reading file at %s\\n", path);\n'
        '    free(data);\n'
        '    fclose(fin);\n'
        '    return 0;\n'
        '  }\n'
        '  InitLookupIndices();\n'
        '  CopyData(data);',
    )

    # 5. uci.c: append C11-native bridge entrypoints (keeps <stdatomic.h> inside C TU)
    uci_c = src_dir / "uci.c"
    uci_bridge_c = (
        "\n#include \"attacks.h\"\n"
        "#include \"random.h\"\n"
        "#include \"zobrist.h\"\n"
        "static Board jchess_berserk_board;\n"
        "void jchess_berserk_init_engine(void) {\n"
        "  SeedRandom(0);\n"
        "  InitZobristKeys();\n"
        "  InitPruningAndReductionTables();\n"
        "  InitAttacks();\n"
        "  InitCuckoo();\n"
        "  ThreadsInit();\n"
        "  TTInit(16);\n"
        "}\n"
        "int jchess_berserk_load_network(const char* path) {\n"
        "  char buf[2048];\n"
        "  snprintf(buf, sizeof(buf), \"%s\", path ? path : \"\");\n"
        "  return LoadNetwork(buf);\n"
        "}\n"
        "void jchess_berserk_stop_search(void) {\n"
        "  Threads.stop = 1;\n"
        "  if (Threads.count > 0 && Threads.threads) {\n"
        "    ThreadWaitUntilSleep(Threads.threads[0]);\n"
        "  }\n"
        "}\n"
        "void jchess_berserk_reset_board(void) {\n"
        "  memset(&jchess_berserk_board, 0, sizeof(jchess_berserk_board));\n"
        "  ParseFen(START_FEN, &jchess_berserk_board);\n"
        "}\n"
        "int jchess_berserk_handle_line(char* in) {\n"
        "  if (!strncmp(in, \"quit\", 4)) {\n"
        "    jchess_berserk_stop_search();\n"
        "    return 0;\n"
        "  } else if (!strncmp(in, \"uci\", 3) && (in[3] == '\\0' || in[3] == ' ')) {\n"
        "    PrintUCIOptions();\n"
        "  } else if (!strncmp(in, \"isready\", 7)) {\n"
        "    printf(\"readyok\\n\");\n"
        "  } else if (!strncmp(in, \"stop\", 4)) {\n"
        "    jchess_berserk_stop_search();\n"
        "  } else if (!strncmp(in, \"ucinewgame\", 10)) {\n"
        "    jchess_berserk_stop_search();\n"
        "    TTClear();\n"
        "    SearchClear();\n"
        "    ParseFen(START_FEN, &jchess_berserk_board);\n"
        "  } else if (!strncmp(in, \"position\", 8)) {\n"
        "    jchess_berserk_stop_search();\n"
        "    ParsePosition(in, &jchess_berserk_board);\n"
        "  } else if (!strncmp(in, \"go\", 2) && (in[2] == '\\0' || in[2] == ' ')) {\n"
        "    jchess_berserk_stop_search();\n"
        "    ParseGo(in, &jchess_berserk_board);\n"
        "  } else if (!strncmp(in, \"eval\", 4)) {\n"
        "    EvaluateTrace(&jchess_berserk_board);\n"
        "  } else if (!strncmp(in, \"setoption name Hash value \", 26)) {\n"
        "    jchess_berserk_stop_search();\n"
        "    int mb = Max(8, Min(64, GetOptionIntValue(in)));\n"
        "    TTInit(mb);\n"
        "  } else if (!strncmp(in, \"setoption name Threads value \", 29)) {\n"
        "    jchess_berserk_stop_search();\n"
        "    int n = Max(1, Min(2, GetOptionIntValue(in)));\n"
        "    ThreadsSetNumber(n);\n"
        "  } else if (!strncmp(in, \"setoption name MultiPV value \", 29)) {\n"
        "    jchess_berserk_stop_search();\n"
        "    MULTI_PV = Max(1, Min(5, GetOptionIntValue(in)));\n"
        "  } else if (!strncmp(in, \"setoption name UCI_ShowWDL value \", 33)) {\n"
        "    SHOW_WDL = !strncmp(in + 33, \"true\", 4);\n"
        "  } else if (!strncmp(in, \"setoption name UCI_Chess960 value \", 34)) {\n"
        "    CHESS_960 = !strncmp(in + 34, \"true\", 4);\n"
        "  } else if (!strncmp(in, \"setoption name MoveOverhead value \", 34)) {\n"
        "    MOVE_OVERHEAD = Min(5000, Max(0, GetOptionIntValue(in)));\n"
        "  } else if (!strncmp(in, \"setoption name Contempt value \", 30)) {\n"
        "    CONTEMPT = Min(100, Max(-100, GetOptionIntValue(in)));\n"
        "  }\n"
        "  return 1;\n"
        "}\n"
    )
    uci_c.write_text(uci_c.read_text(encoding="utf-8") + uci_bridge_c, encoding="utf-8")
    patched += 1

    return patched


def verify_berserk_no_exit_calls(src_dir: Path) -> None:
    files = sorted(
        p
        for pat in ("*.h", "*.c", "nn/*.h", "nn/*.c", "pyrrhic/*.h", "pyrrhic/*.c")
        for p in src_dir.glob(pat)
        if p.is_file() and p.name != "berserk.c"
    )
    _scan_no_exit_or_abort(src_dir, files, "Berserk")


def patch_plentychess_sources_for_ios(src_dir: Path) -> int:
    """Patch staged PlentyChess 8 sources for iOS dynamic framework embedding."""
    patched = 0

    # 1. nnue.cpp: guard INCBIN under JCHESS_IOS_NETWORK_FILE & add disk-loading initializer
    nnue_cpp = src_dir / "nnue.cpp"
    patched += _replace_exact(
        nnue_cpp,
        r'#include "incbin/incbin\.h"[^\n]*\n(?://[^\n]*\n)*INCBIN\(NETWORK,\s*EVALFILE\);',
        '#ifndef JCHESS_IOS_NETWORK_FILE\n#include "incbin/incbin.h"\nINCBIN(NETWORK, EVALFILE);\n#endif',
    )
    patched += _replace_exact(
        nnue_cpp,
        r"globalNetworkData\s*=\s*\(NetworkData\*\)gNETWORKData;",
        "#ifndef JCHESS_IOS_NETWORK_FILE\n    globalNetworkData = (NetworkData*)gNETWORKData;\n#endif",
    )
    nnue_raw = nnue_cpp.read_text(encoding="utf-8")
    nnue_loader = (
        "\n#include <cstdio>\n"
        "#include <cstdlib>\n"
        "#include <string>\n"
        "static void* jchess_plenty_net_buf = nullptr;\n"
        "static std::string jchess_plenty_net_loaded_path;\n"
        "bool jchess_plenty_init_network_file(const char* path) {\n"
        "    if (!path || path[0] == '\\0') return false;\n"
        "    // ThreadPool::networkWeights caches globalNetworkData across restarts;\n"
        "    // never free/reallocate while the same immutable weights are already loaded.\n"
        "    if (jchess_plenty_net_buf && globalNetworkData == static_cast<NetworkData*>(jchess_plenty_net_buf)\n"
        "        && jchess_plenty_net_loaded_path == path) {\n"
        "        return true;\n"
        "    }\n"
        "    initNetworkData();\n"
        "    FILE* f = std::fopen(path, \"rb\");\n"
        "    if (!f) return false;\n"
        "    void* buf = nullptr;\n"
        "    if (posix_memalign(&buf, ALIGNMENT, sizeof(NetworkData)) != 0 || !buf) {\n"
        "        std::fclose(f);\n"
        "        return false;\n"
        "    }\n"
        "    size_t got = std::fread(buf, 1, sizeof(NetworkData), f);\n"
        "    std::fclose(f);\n"
        "    if (got != sizeof(NetworkData)) {\n"
        "        std::free(buf);\n"
        "        return false;\n"
        "    }\n"
        "    jchess_plenty_net_buf = buf;\n"
        "    jchess_plenty_net_loaded_path = path;\n"
        "    globalNetworkData = static_cast<NetworkData*>(buf);\n"
        "    return true;\n"
        "}\n"
    )
    nnue_cpp.write_text(nnue_raw + nnue_loader, encoding="utf-8")
    patched += 1

    # 2. Redirect std::cout -> jchess_plenty_ostream() in UCI/search/magic/spsa outputs
    for rel in ("uci.cpp", "search.cpp", "magic.cpp", "spsa.h"):
        p = src_dir / rel
        raw = p.read_text(encoding="utf-8")
        if "std::cout" not in raw:
            continue
        decl = (
            '#include <ostream>\n'
            'extern "C" std::ostream& jchess_plenty_ostream(void);\n'
            'extern "C" void jchess_plenty_record_fault(const char*);\n'
        )
        new_raw = decl + raw.replace("std::cout", "jchess_plenty_ostream()")
        p.write_text(new_raw, encoding="utf-8")
        patched += 1

    # 3. uci.cpp: strip exit(-1) + append bridge dispatch helpers
    patched += _replace_exact(
        src_dir / "uci.cpp",
        r"\bexit\s*\(\s*-1\s*\)\s*;",
        'jchess_plenty_record_fault("plenty_invalid_position"); return;',
    )
    uci_cpp = src_dir / "uci.cpp"
    uci_helpers = (
        "\nnamespace {\n"
        "static Board jchess_plenty_board;\n"
        "static std::vector<Hash> jchess_plenty_history;\n"
        "}\n"
        "void jchess_plenty_prepare_defaults(void) {\n"
        "    UCI::Options.threads.value = 1;\n"
        "    UCI::Options.hash.value = 16;\n"
        "    UCI::Options.multiPV.value = 1;\n"
        "    UCI::Options.moveOverhead.value = 50;\n"
        "    UCI::Options.chess960.value = false;\n"
        "    UCI::Options.minimal.value = false;\n"
        "    threads.resize(1);\n"
        "    TT.resize(16);\n"
        "    UCI::optionsDirty = false;\n"
        "    jchess_plenty_history.clear();\n"
        "    jchess_plenty_board.startpos();\n"
        "    jchess_plenty_history.push_back(jchess_plenty_board.hashes.hash);\n"
        "}\n"
        "bool jchess_plenty_process_line(const std::string& line) {\n"
        '    if (matchesToken(line, "quit")) {\n'
        "        threads.stopSearching();\n"
        "        threads.resize(0);\n"
        "        return false;\n"
        "    }\n"
        '    else if (matchesToken(line, "stop")) {\n'
        "        threads.searchParameters.ponderhit = false;\n"
        "        threads.stopSearching();\n"
        "    }\n"
        '    else if (matchesToken(line, "ponderhit")) {\n'
        "        threads.searchParameters.ponderhit = true;\n"
        "        threads.stopSearching();\n"
        "    }\n"
        '    else if (matchesToken(line, "wait")) { threads.waitForSearchFinished(); }\n'
        '    else if (matchesToken(line, "isready")) {\n'
        "        threads.waitForSearchFinished();\n"
        '        jchess_plenty_ostream() << "readyok" << std::endl;\n'
        "    }\n"
        '    else if (matchesToken(line, "ucinewgame")) {\n'
        "        threads.resize(UCI::Options.threads.value);\n"
        "        TT.resize(UCI::Options.hash.value);\n"
        "        threads.ucinewgame();\n"
        "        UCI::optionsDirty = false;\n"
        "    }\n"
        '    else if (matchesToken(line, "uci")) {\n'
        '        jchess_plenty_ostream() << "id name PlentyChess " << static_cast<std::string>(VERSION) << "\\nid author Yoshie2000\\n" << std::endl;\n'
        "        UCI::Options.forEach(printOptions());\n"
        "        SPSA::printUCI();\n"
        '        jchess_plenty_ostream() << std::endl << "uciok" << std::endl;\n'
        "    }\n"
        '    else if (matchesToken(line, "go")) {\n'
        "        if (UCI::optionsDirty) {\n"
        "            threads.resize(UCI::Options.threads.value);\n"
        "            TT.resize(UCI::Options.hash.value);\n"
        "            UCI::optionsDirty = false;\n"
        "        }\n"
        "        go(line, jchess_plenty_board, jchess_plenty_history);\n"
        "    }\n"
        '    else if (matchesToken(line, "position") && line.size() > 9) {\n'
        "        position(line.substr(9), jchess_plenty_board, jchess_plenty_history);\n"
        "    }\n"
        '    else if (matchesToken(line, "setoption") && line.size() > 10) {\n'
        "        setoption(line.substr(10));\n"
        "    }\n"
        '    else if (matchesToken(line, "eval")) {\n'
        "        UCI::nnue.reset(&jchess_plenty_board);\n"
        "        jchess_plenty_ostream() << UCI::nnue.evaluate(&jchess_plenty_board) << std::endl;\n"
        "    }\n"
        "    return true;\n"
        "}\n"
        "void jchess_plenty_stop_and_exit_threads(void) {\n"
        "    threads.stopSearching();\n"
        "    threads.resize(0);\n"
        "}\n"
    )
    uci_cpp.write_text(uci_cpp.read_text(encoding="utf-8") + uci_helpers, encoding="utf-8")
    patched += 1

    # 4. magic.cpp: strip exit(-1)
    patched += _replace_exact(
        src_dir / "magic.cpp",
        r"\bexit\s*\(\s*-1\s*\)\s*;",
        'jchess_plenty_record_fault("plenty_magic_failed"); return;',
    )

    # 5. thread.h: strip USE_NUMA std::exit(1) calls
    patched += _replace_exact(
        src_dir / "thread.h",
        r"\bstd::exit\s*\(\s*1\s*\)\s*;",
        "return;",
        expected_min=5,
    )

    # 6. fathom/src/tbprobe.c: strip both exit(EXIT_FAILURE) calls
    tb_c = src_dir / "fathom/src/tbprobe.c"
    raw_tb = tb_c.read_text(encoding="utf-8")
    raw_tb, c1 = re.subn(
        r'(fprintf\(stderr,\s*"Could not map %s%s into memory\.\\n",\s*name,\s*suffix\);\s*\r?\n\s*)exit\s*\(\s*EXIT_FAILURE\s*\)\s*;',
        r"\1close_tb(fd); return NULL;",
        raw_tb,
    )
    raw_tb, c2 = re.subn(
        r'(fprintf\(stderr,\s*"Out of memory\.\\n"\);\s*\r?\n\s*)exit\s*\(\s*EXIT_FAILURE\s*\)\s*;',
        r"\1free(pieceEntry); free(pawnEntry); pieceEntry = NULL; pawnEntry = NULL; return false;",
        raw_tb,
    )
    if c1 != 1 or c2 != 1:
        raise RuntimeError(f"PlentyChess fathom/src/tbprobe.c exit patch count mismatch (c1={c1}, c2={c2})")
    tb_c.write_text(raw_tb, encoding="utf-8")
    patched += c1 + c2

    return patched


def verify_plentychess_no_exit_calls(src_dir: Path) -> None:
    files = sorted(
        p
        for pat in ("*.h", "*.cpp", "fathom/src/*.h", "fathom/src/*.c")
        for p in src_dir.glob(pat)
        if p.is_file() and p.name != "engine.cpp"
    )
    _scan_no_exit_or_abort(src_dir, files, "PlentyChess")


def patch_lc0_sources_for_ios(src_root: Path) -> int:
    """Patch staged Lc0 0.32.1 sources for iOS Eigen-only dynamic framework embedding."""
    patched = 0

    # 1. meson.build: add static_library('jchess_lc0_core', files + common_files, ...)
    #    Note: `files` holds src/engine.cc, search/classic/*, and Eigen blas_files (never src/main.cc).
    meson_path = src_root / "meson.build"
    patched += _replace_exact(
        meson_path,
        r"(if get_option\('lc0'\)\s*\r?\n\s*files \+= common_files\s*\r?\n\s*executable\('lc0',[^\)]+\)\s*\r?\nendif)",
        r"\1\n\nstatic_library('jchess_lc0_core', files + common_files, include_directories: includes, dependencies: deps)",
        regex_repl=True,
    )

    # 2. src/neural/backends/blas/blas.h: skip Accelerate include when JCHESS_IOS_NO_ACCELERATE is defined
    patched += _replace_exact(
        src_root / "src/neural/backends/blas/blas.h",
        r"#ifdef __APPLE__",
        "#if defined(__APPLE__) && !defined(JCHESS_IOS_NO_ACCELERATE)",
    )

    # 3. src/search/classic/search.h: declare fault hook at file scope & replace worker abort()
    search_h = src_root / "src/search/classic/search.h"
    search_raw = search_h.read_text(encoding="utf-8")
    search_decl = 'extern "C" void jchess_lc0_record_fault(const char*);\n'
    if search_decl not in search_raw:
        search_h.write_text(search_decl + search_raw, encoding="utf-8")
    patched += _replace_exact(
        search_h,
        r"\babort\s*\(\s*\)\s*;",
        "::jchess_lc0_record_fault(e.what()); return;",
    )

    return patched


def verify_lc0_no_exit_calls(src_root: Path) -> None:
    lc0_src = src_root / "src"
    excluded_segments = (
        "selfplay",
        "tools",
        "trainingdata",
        "_test.cc",
        "cuda",
        "opencl",
        "sycl",
        "dx",
        "onednn",
        "onnx",
        "xla",
        "metal",
        "openblas",
        "ispc",
        "dag_classic",
    )
    files = sorted(
        p
        for pat in ("**/*.h", "**/*.cc")
        for p in lc0_src.glob(pat)
        if p.is_file()
        and p.name not in ("main.cc", "rescorer_main.cc")
        and not any(seg in str(p.relative_to(lc0_src)) for seg in excluded_segments)
    )
    _scan_no_exit_or_abort(src_root, files, "Lc0")


def _extract_single_dir(archive: Path, destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as source:
        source.extractall(destination, filter="data")
    dirs = [d for d in destination.iterdir() if d.is_dir()]
    if len(dirs) != 1:
        raise RuntimeError(f"Expected one source directory in {archive}, found {dirs}")
    return dirs[0]


def build_stockfish_ios_xcframework(out_dir: Path, resources_dir: Path) -> Path:
    """Compile Stockfish 19 (GPL-3.0-or-later) with -DNNUE_EMBEDDING_OFF into dynamic
    JChessStockfish.xcframework and stage verified disk NNUE under EngineResources/stockfish/."""
    if platform.system() != "Darwin":
        raise RuntimeError("build_stockfish_ios_xcframework requires macOS with Xcode command-line tools")

    pins = json.loads((NATIVE_DIR / "stockfish.json").read_text(encoding="utf-8"))
    cache = ROOT / "build/stockfish"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = cache / f"{pins['commit']}.tar.gz"
    fetch_verified(
        f"https://codeload.github.com/official-stockfish/Stockfish/tar.gz/{pins['commit']}",
        tarball,
        pins["source_sha256"],
    )
    net_file = cache / pins["network"]
    fetch_verified(
        f"https://media.githubusercontent.com/media/official-stockfish/networks/master/{pins['network']}",
        net_file,
        pins["network_sha256"],
    )
    sf_res_dir = resources_dir / "stockfish"
    sf_res_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(net_file, sf_res_dir / pins["network"])

    src_root = cache / f"Stockfish-{pins['commit']}"
    if not src_root.exists():
        extract_tar_safe(tarball, cache)

    bridge_cpp = ROOT / "ios/Engines/stockfish_ios_bridge.cpp"
    exports_txt = ROOT / "ios/Engines/stockfish_exports.txt"
    stage = ROOT / "build/ios/stockfish-stage"
    if stage.exists():
        shutil.rmtree(stage)
    patched_src = stage / "src"
    shutil.copytree(src_root / "src", patched_src)
    patched_count = patch_stockfish_sources_for_ios(patched_src)
    verify_stockfish_no_exit_calls(patched_src)
    print(f"OK: patched {patched_count} Stockfish site(s) and verified 0 reachable exit()/abort() calls", flush=True)

    cpp_sources = sorted(
        p
        for pat in ("*.cpp", "nnue/*.cpp", "nnue/features/*.cpp", "syzygy/*.cpp")
        for p in patched_src.glob(pat)
        if p.is_file() and p.name != "main.cpp"
    )

    slice_dylibs: list[tuple[str, Path]] = []
    for sdk, target_triple in (
        ("iphoneos", "arm64-apple-ios16.0"),
        ("iphonesimulator", "arm64-apple-ios16.0-simulator"),
    ):
        sdk_path = subprocess.check_output(["xcrun", "--sdk", sdk, "--show-sdk-path"], text=True).strip()
        cxx = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "clang++"], text=True).strip()
        slice_dir = stage / sdk
        slice_dir.mkdir(parents=True, exist_ok=True)
        objs: list[Path] = []
        common_flags = [
            "-O3",
            "-std=c++17",
            "-DNDEBUG",
            "-fno-exceptions",
            "-fPIC",
            "-fvisibility=hidden",
            "-DIS_64BIT",
            "-DUSE_NEON=8",
            "-DUSE_POPCNT",
            "-DNNUE_EMBEDDING_OFF",
            f"-DGIT_SHA={pins['commit'][:8]}",
            "-DGIT_DATE=20260905",
            "-target",
            target_triple,
            "-isysroot",
            sdk_path,
            "-iquote",
            str(patched_src),
            "-I",
            str(ROOT / "ios/Engines"),
        ]
        print(f"Building dynamic JChessStockfish ({sdk} / {target_triple})...", flush=True)
        for src in [*cpp_sources, bridge_cpp]:
            rel_tag = str(src.relative_to(patched_src)).replace("/", "_") if src.is_relative_to(patched_src) else src.name
            obj = slice_dir / f"{rel_tag}.o"
            subprocess.run([cxx, *common_flags, "-c", str(src), "-o", str(obj)], check=True)
            objs.append(obj)
        dylib = slice_dir / "JChessStockfish"
        subprocess.run(
            [
                cxx,
                "-dynamiclib",
                "-target",
                target_triple,
                "-isysroot",
                sdk_path,
                "-fvisibility=hidden",
                "-Wl,-install_name,@rpath/JChessStockfish.framework/JChessStockfish",
                f"-Wl,-exported_symbols_list,{exports_txt}",
                *[str(o) for o in objs],
                "-lc++",
                "-lpthread",
                "-lm",
                "-o",
                str(dylib),
            ],
            check=True,
        )
        slice_dylibs.append((sdk, dylib))

    return _package_dynamic_xcframework(
        "JChessStockfish",
        "io.github.jingyonglee.jchess.engine.stockfish",
        str(pins["version"]),
        slice_dylibs,
        stage,
        out_dir,
    )


def build_berserk_ios_xcframework(out_dir: Path, resources_dir: Path) -> Path:
    """Compile Berserk 14 (GPL-3.0-or-later) with -DJCHESS_BERSERK_NO_EMBED into dynamic
    JChessBerserk.xcframework and stage verified disk NNUE under EngineResources/berserk/."""
    if platform.system() != "Darwin":
        raise RuntimeError("build_berserk_ios_xcframework requires macOS with Xcode command-line tools")

    pins = json.loads((NATIVE_DIR / "berserk.json").read_text(encoding="utf-8"))
    cache = ROOT / "build/berserk"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = cache / f"berserk-{pins['version']}.tar.gz"
    net_file = cache / pins["network_name"]
    fetch_verified(pins["url"], tarball, pins["sha256"])
    fetch_verified(pins["network_url"], net_file, pins["network_sha256"])

    bk_res_dir = resources_dir / "berserk"
    bk_res_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(net_file, bk_res_dir / pins["network_name"])

    src_root = cache / pins["subdir"]
    if not src_root.exists():
        extract_tar_safe(tarball, cache)

    bridge_cpp = ROOT / "ios/Engines/berserk_ios_bridge.cpp"
    exports_txt = ROOT / "ios/Engines/berserk_exports.txt"
    stage = ROOT / "build/ios/berserk-stage"
    if stage.exists():
        shutil.rmtree(stage)
    patched_src = stage / "src"
    shutil.copytree(src_root / "src", patched_src)
    patched_count = patch_berserk_sources_for_ios(patched_src)
    verify_berserk_no_exit_calls(patched_src)
    print(f"OK: patched {patched_count} Berserk site(s) and verified 0 reachable exit()/abort() calls", flush=True)

    c_sources = [
        "attacks.c",
        "bench.c",
        "bits.c",
        "board.c",
        "eval.c",
        "history.c",
        "move.c",
        "movegen.c",
        "movepick.c",
        "perft.c",
        "random.c",
        "search.c",
        "see.c",
        "tb.c",
        "thread.c",
        "transposition.c",
        "uci.c",
        "util.c",
        "zobrist.c",
        "nn/accumulator.c",
        "nn/evaluate.c",
        "pyrrhic/tbprobe.c",
    ]
    redirect_hdr = patched_src / "berserk_printf_redirect.h"

    slice_dylibs: list[tuple[str, Path]] = []
    for sdk, target_triple in (
        ("iphoneos", "arm64-apple-ios16.0"),
        ("iphonesimulator", "arm64-apple-ios16.0-simulator"),
    ):
        sdk_path = subprocess.check_output(["xcrun", "--sdk", sdk, "--show-sdk-path"], text=True).strip()
        cc = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "clang"], text=True).strip()
        cxx = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "clang++"], text=True).strip()
        slice_dir = stage / sdk
        slice_dir.mkdir(parents=True, exist_ok=True)
        objs: list[Path] = []
        print(f"Building dynamic JChessBerserk ({sdk} / {target_triple})...", flush=True)
        for rel in c_sources:
            obj = slice_dir / f"{rel.replace('/', '_')}.o"
            subprocess.run(
                [
                    cc,
                    "-std=gnu11",
                    "-O3",
                    "-DNDEBUG",
                    "-DJCHESS_BERSERK_NO_EMBED",
                    f'-DVERSION="{pins["version"]}"',
                    f'-DEVALFILE="{pins["network_name"]}"',
                    "-march=armv8-a+simd",
                    "-fPIC",
                    "-fvisibility=hidden",
                    "-target",
                    target_triple,
                    "-isysroot",
                    sdk_path,
                    "-include",
                    str(redirect_hdr),
                    "-I",
                    str(patched_src),
                    "-c",
                    str(patched_src / rel),
                    "-o",
                    str(obj),
                ],
                check=True,
            )
            objs.append(obj)
        bridge_obj = slice_dir / "berserk_ios_bridge.o"
        subprocess.run(
            [
                cxx,
                "-O3",
                "-std=c++17",
                "-DNDEBUG",
                "-DJCHESS_BERSERK_NO_EMBED",
                "-march=armv8-a+simd",
                "-fPIC",
                "-fvisibility=hidden",
                "-target",
                target_triple,
                "-isysroot",
                sdk_path,
                "-I",
                str(patched_src),
                "-I",
                str(ROOT / "ios/Engines"),
                "-c",
                str(bridge_cpp),
                "-o",
                str(bridge_obj),
            ],
            check=True,
        )
        objs.append(bridge_obj)
        dylib = slice_dir / "JChessBerserk"
        subprocess.run(
            [
                cxx,
                "-dynamiclib",
                "-target",
                target_triple,
                "-isysroot",
                sdk_path,
                "-fvisibility=hidden",
                "-Wl,-install_name,@rpath/JChessBerserk.framework/JChessBerserk",
                f"-Wl,-exported_symbols_list,{exports_txt}",
                *[str(o) for o in objs],
                "-lc++",
                "-lpthread",
                "-lm",
                "-o",
                str(dylib),
            ],
            check=True,
        )
        slice_dylibs.append((sdk, dylib))

    return _package_dynamic_xcframework(
        "JChessBerserk",
        "io.github.jingyonglee.jchess.engine.berserk",
        str(pins["version"]),
        slice_dylibs,
        stage,
        out_dir,
    )


def build_plentychess_ios_xcframework(out_dir: Path, resources_dir: Path) -> Path:
    """Compile PlentyChess 8 (GPL-3.0-or-later) with -DARCH_ARM -DJCHESS_IOS_NETWORK_FILE into
    dynamic JChessPlentyChess.xcframework and stage host-processed ARM64 network under EngineResources/plentychess/."""
    if platform.system() != "Darwin":
        raise RuntimeError("build_plentychess_ios_xcframework requires macOS with Xcode command-line tools")

    pins = json.loads((NATIVE_DIR / "plentychess.json").read_text(encoding="utf-8"))
    version = str(pins["version"])
    net_id_pin = str(pins["network_id"])
    cache = ROOT / "build/plentychess"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = fetch_verified(pins["url"], cache / f"plentychess-{version}.tar.gz", pins["sha256"])

    src_root = cache / pins["subdir"]
    if not src_root.exists():
        extract_tar_safe(tarball, cache)

    net_id = (src_root / "network.txt").read_text(encoding="utf-8").strip()
    if net_id != net_id_pin:
        raise RuntimeError(f"Expected PlentyChess network {net_id_pin}, got {net_id}")
    net_file = fetch_verified(pins["network_url"], cache / f"{net_id_pin}.bin", pins["network_sha256"])

    stage = ROOT / "build/ios/plentychess-stage"
    if stage.exists():
        shutil.rmtree(stage)
    patched_src = stage / "src"
    shutil.copytree(src_root / "src", patched_src)
    patched_count = patch_plentychess_sources_for_ios(patched_src)
    verify_plentychess_no_exit_calls(patched_src)
    print(f"OK: patched {patched_count} PlentyChess site(s) and verified 0 reachable exit()/abort() calls", flush=True)

    # Compile host tools/process_net.cpp WITH -DARCH_ARM (matching scripts/build_plentychess.py:66)
    host_cxx = shutil.which("clang++") or "clang++"
    proc_bin = stage / "process_net-arm64"
    pc_res_dir = resources_dir / "plentychess"
    pc_res_dir.mkdir(parents=True, exist_ok=True)
    proc_net = pc_res_dir / "processed-arm64-ios.bin"
    print("Processing PlentyChess network for iOS arm64 (-DARCH_ARM)...", flush=True)
    subprocess.run(
        [host_cxx, "-O3", "-std=c++17", "-DARCH_ARM", str(src_root / "tools/process_net.cpp"), "-o", str(proc_bin)],
        cwd=src_root,
        check=True,
    )
    subprocess.run([str(proc_bin), "false", str(net_file), str(proc_net)], cwd=src_root, check=True)
    if not proc_net.is_file() or proc_net.stat().st_size == 0:
        raise RuntimeError(f"PlentyChess process_net produced empty output: {proc_net}")

    bridge_cpp = ROOT / "ios/Engines/plentychess_ios_bridge.cpp"
    exports_txt = ROOT / "ios/Engines/plentychess_exports.txt"
    cpp_sources = sorted(p for p in patched_src.glob("*.cpp") if p.name != "engine.cpp")

    slice_dylibs: list[tuple[str, Path]] = []
    for sdk, target_triple in (
        ("iphoneos", "arm64-apple-ios16.0"),
        ("iphonesimulator", "arm64-apple-ios16.0-simulator"),
    ):
        sdk_path = subprocess.check_output(["xcrun", "--sdk", sdk, "--show-sdk-path"], text=True).strip()
        cc = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "clang"], text=True).strip()
        cxx = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "clang++"], text=True).strip()
        slice_dir = stage / sdk
        slice_dir.mkdir(parents=True, exist_ok=True)
        objs: list[Path] = []
        print(f"Building dynamic JChessPlentyChess ({sdk} / {target_triple})...", flush=True)
        tb_obj = slice_dir / "tbprobe.o"
        subprocess.run(
            [
                cc,
                "-O3",
                "-DNDEBUG",
                "-DARCH_ARM",
                "-march=armv8-a+simd",
                "-fPIC",
                "-fvisibility=hidden",
                "-target",
                target_triple,
                "-isysroot",
                sdk_path,
                "-c",
                str(patched_src / "fathom/src/tbprobe.c"),
                "-o",
                str(tb_obj),
            ],
            check=True,
        )
        objs.append(tb_obj)
        cxx_flags = [
            "-O3",
            "-std=c++17",
            "-DNDEBUG",
            "-DARCH_ARM",
            "-DJCHESS_IOS_NETWORK_FILE",
            "-march=armv8-a+simd",
            "-fPIC",
            "-fvisibility=hidden",
            "-target",
            target_triple,
            "-isysroot",
            sdk_path,
            "-iquote",
            str(patched_src),
            "-I",
            str(ROOT / "ios/Engines"),
        ]
        for src in [*cpp_sources, bridge_cpp]:
            obj = slice_dir / f"{src.name}.o"
            subprocess.run([cxx, *cxx_flags, "-c", str(src), "-o", str(obj)], check=True)
            objs.append(obj)
        dylib = slice_dir / "JChessPlentyChess"
        subprocess.run(
            [
                cxx,
                "-dynamiclib",
                "-target",
                target_triple,
                "-isysroot",
                sdk_path,
                "-fvisibility=hidden",
                "-Wl,-install_name,@rpath/JChessPlentyChess.framework/JChessPlentyChess",
                f"-Wl,-exported_symbols_list,{exports_txt}",
                *[str(o) for o in objs],
                "-lc++",
                "-lpthread",
                "-lm",
                "-o",
                str(dylib),
            ],
            check=True,
        )
        slice_dylibs.append((sdk, dylib))

    return _package_dynamic_xcframework(
        "JChessPlentyChess",
        "io.github.jingyonglee.jchess.engine.plentychess",
        version,
        slice_dylibs,
        stage,
        out_dir,
    )


def build_lc0_ios_xcframework(out_dir: Path, resources_dir: Path) -> Path:
    """Cross-compile Lc0 0.32.1 (GPL-3.0-or-later, Eigen CPU backend) via Meson into dynamic
    JChessLc0.xcframework (using -Wl,-force_load on libjchess_lc0_core.a) and stage verified
    network under EngineResources/lc0/."""
    if platform.system() != "Darwin":
        raise RuntimeError("build_lc0_ios_xcframework requires macOS with Xcode command-line tools")

    pins = json.loads((NATIVE_DIR / "lc0.json").read_text(encoding="utf-8"))
    cache = ROOT / "build/lc0"
    cache.mkdir(parents=True, exist_ok=True)
    downloads: dict[str, Path] = {}
    for name, pin in pins["downloads"].items():
        target = cache / (pins["network"] if name == "network" else f"{name}.tar")
        fetch_verified(pin["url"], target, pin["sha256"])
        downloads[name] = target

    lc0_res_dir = resources_dir / "lc0"
    lc0_res_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(downloads["network"], lc0_res_dir / pins["network"])

    bridge_cpp = ROOT / "ios/Engines/lc0_ios_bridge.cpp"
    exports_txt = ROOT / "ios/Engines/lc0_exports.txt"
    stage = ROOT / "build/ios/lc0-stage"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["PKG_CONFIG_LIBDIR"] = ""
    env["PKG_CONFIG_PATH"] = ""

    slice_dylibs: list[tuple[str, Path]] = []
    for sdk, target_triple in (
        ("iphoneos", "arm64-apple-ios16.0"),
        ("iphonesimulator", "arm64-apple-ios16.0-simulator"),
    ):
        sdk_path = subprocess.check_output(["xcrun", "--sdk", sdk, "--show-sdk-path"], text=True).strip()
        cc = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "clang"], text=True).strip()
        cxx = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "clang++"], text=True).strip()
        ar = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "ar"], text=True).strip()
        strip_bin = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "strip"], text=True).strip()

        work = stage / sdk
        work.mkdir(parents=True, exist_ok=True)
        source = _extract_single_dir(downloads["source"], work / "source")
        common = _extract_single_dir(downloads["common"], work / "common")
        shutil.rmtree(source / "libs/lczero-common")
        shutil.move(str(common), str(source / "libs/lczero-common"))
        abseil = _extract_single_dir(downloads["abseil"], work / "abseil")
        shutil.copytree(source / "subprojects/packagefiles/abseil-cpp-20240722.0", abseil, dirs_exist_ok=True)
        shutil.move(str(abseil), str(source / "subprojects/abseil-cpp-20240722.0"))
        eigen = _extract_single_dir(downloads["eigen"], work / "eigen")
        (eigen / "meson.build").write_text(
            "project('eigen', 'cpp', version: '3.4.0')\n"
            "eigen_dep = declare_dependency(include_directories: include_directories('.'))\n",
            encoding="utf-8",
        )
        shutil.move(str(eigen), str(source / "subprojects/eigen-3.4.0"))

        patched_count = patch_lc0_sources_for_ios(source)
        verify_lc0_no_exit_calls(source)
        print(f"OK: patched {patched_count} Lc0 site(s) ({sdk}) and verified 0 reachable exit()/abort() calls", flush=True)

        cross_ini = work / "ios.ini"
        base_args = [
            "-target",
            target_triple,
            "-isysroot",
            sdk_path,
            "-fPIC",
            "-fvisibility=hidden",
            "-DNDEBUG",
            "-DJCHESS_IOS_NO_ACCELERATE",
        ]
        cross_ini.write_text(
            "[binaries]\n"
            f"c = '{cc}'\n"
            f"cpp = '{cxx}'\n"
            f"ar = '{ar}'\n"
            f"strip = '{strip_bin}'\n"
            "pkg-config = '/nonexistent'\n"
            "[host_machine]\n"
            "system = 'darwin'\ncpu_family = 'aarch64'\ncpu = 'arm64'\nendian = 'little'\n"
            "[properties]\nneeds_exe_wrapper = true\n"
            "[built-in options]\n"
            f"c_args = {base_args!r}\n"
            f"cpp_args = {base_args!r}\n"
            f"c_link_args = ['-target', '{target_triple}', '-isysroot', '{sdk_path}', '-lz']\n"
            f"cpp_link_args = ['-target', '{target_triple}', '-isysroot', '{sdk_path}', '-lz']\n",
            encoding="utf-8",
        )

        build_dir = work / "build"
        print(f"Configuring & building Lc0 core staticlib ({sdk} / {target_triple})...", flush=True)
        subprocess.run(
            [
                "meson",
                "setup",
                str(build_dir),
                str(source),
                "--cross-file",
                str(cross_ini),
                "--buildtype=release",
                "--wrap-mode=nodownload",
                "-Ddefault_library=static",
                "-Dlc0=false",
                "-Ddag_classic=false",
                "-Dnative_arch=false",
                "-Dblas=true",
                "-Dopenblas=false",
                "-Daccelerate=false",
                "-Dispc=false",
                "-Donnx=false",
                "-Dplain_cuda=false",
                "-Dcudnn=false",
                "-Dmetal=disabled",
                "-Dgtest=false",
                "-Dembed=false",
                "-Dpopcnt=false",
                "-Df16c=false",
                "-Db_lto=false",
            ],
            check=True,
            env=env,
        )
        (build_dir / "build_id.h").write_text(
            f'#pragma once\n#define BUILD_IDENTIFIER "git.{pins["commit"][:8]}"\n',
            encoding="utf-8",
        )
        subprocess.run(
            ["ninja", "-C", str(build_dir), f"-j{min(os.cpu_count() or 2, 4)}"],
            check=True,
            env=env,
        )
        core_lib = build_dir / "libjchess_lc0_core.a"
        if not core_lib.is_file():
            raise RuntimeError(f"Expected Meson target {core_lib} not produced")

        abseil_libs = sorted(build_dir.glob("subprojects/abseil-cpp-*/lib*.a"))
        if not abseil_libs:
            raise RuntimeError(f"Expected Meson Abseil static libraries under {build_dir}/subprojects/abseil-cpp-*/")
        proto_include_dirs: list[str] = []
        for pb_hdr in sorted(build_dir.rglob("proto/net.pb.h")):
            inc_root = str(pb_hdr.parent.parent)
            if inc_root not in proto_include_dirs:
                proto_include_dirs.append(inc_root)
        if not proto_include_dirs:
            raise RuntimeError(f"Expected generated proto/net.pb.h under {build_dir}")
        proto_include_flags: list[str] = []
        for inc_root in proto_include_dirs:
            proto_include_flags.extend(["-I", inc_root])
        bridge_obj = work / "lc0_ios_bridge.o"
        subprocess.run(
            [
                cxx,
                "-O3",
                "-std=c++20",
                "-DNDEBUG",
                "-DJCHESS_IOS_NO_ACCELERATE",
                "-fPIC",
                "-fvisibility=hidden",
                "-target",
                target_triple,
                "-isysroot",
                sdk_path,
                "-I",
                str(source / "src"),
                "-I",
                str(build_dir),
                *proto_include_flags,
                "-I",
                str(source / "subprojects/abseil-cpp-20240722.0"),
                "-I",
                str(source / "subprojects/eigen-3.4.0"),
                "-I",
                str(ROOT / "ios/Engines"),
                "-c",
                str(bridge_cpp),
                "-o",
                str(bridge_obj),
            ],
            check=True,
        )
        dylib = work / "JChessLc0"
        subprocess.run(
            [
                cxx,
                "-dynamiclib",
                "-target",
                target_triple,
                "-isysroot",
                sdk_path,
                "-fvisibility=hidden",
                "-Wl,-install_name,@rpath/JChessLc0.framework/JChessLc0",
                f"-Wl,-exported_symbols_list,{exports_txt}",
                str(bridge_obj),
                f"-Wl,-force_load,{core_lib}",
                *[str(a) for a in abseil_libs],
                "-lz",
                "-lc++",
                "-lpthread",
                "-lm",
                "-o",
                str(dylib),
            ],
            check=True,
        )
        slice_dylibs.append((sdk, dylib))

    return _package_dynamic_xcframework(
        "JChessLc0",
        "io.github.jingyonglee.jchess.engine.lc0",
        str(pins["version"]),
        slice_dylibs,
        stage,
        out_dir,
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Build, fetch & verify embedded iOS xcframeworks")
    parser.add_argument("--flavor", choices=sorted(FLAVOR_ENGINES.keys()), default="appstore_mit")
    parser.add_argument("--check-only", action="store_true", help="Verify manifests & licenses only")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_FW_OUT, help="Directory for output .xcframeworks")
    parser.add_argument(
        "--resources-dir",
        type=Path,
        default=DEFAULT_ENGINE_RESOURCES_OUT,
        help="Directory for SideloadFull disk-staged EngineResources weights",
    )
    parser.add_argument("--verify-ipa", type=Path, default=None, help="Verify flavor license compliance of a built IPA")
    parser.add_argument(
        "--link-map",
        type=Path,
        default=None,
        help="Optional Apple Release ld link map to verify linked engine libraries",
    )
    args = parser.parse_args(argv[1:])

    engines = verify_flavor_licenses(args.flavor)
    if args.verify_ipa is not None:
        verify_ipa_flavor_compliance(args.verify_ipa, args.flavor, link_map=args.link_map)
        print(f"OK: IPA {args.verify_ipa.name} passed {args.flavor} compliance audit")
        return 0
    if args.link_map is not None:
        verify_link_map_compliance(args.link_map, args.flavor)
        print(f"OK: link map {args.link_map.name} passed {args.flavor} compliance audit")
        return 0
    if args.check_only:
        print(
            f"OK: iOS flavor {args.flavor} manifests & license policy checked "
            f"(check-only, no frameworks built; manifests: {', '.join(engines)})"
        )
        return 0

    fetch_onnxruntime_ios_xcframework(args.output_dir)
    build_patricia_ios_xcframework(args.output_dir)
    if args.flavor == "sideload_full":
        args.resources_dir.mkdir(parents=True, exist_ok=True)
        build_stockfish_ios_xcframework(args.output_dir, args.resources_dir)
        build_berserk_ios_xcframework(args.output_dir, args.resources_dir)
        build_plentychess_ios_xcframework(args.output_dir, args.resources_dir)
        build_lc0_ios_xcframework(args.output_dir, args.resources_dir)
        print(
            f"OK: staged SideloadFull iOS xcframeworks & EngineResources "
            f"(onnxruntime + static Patricia + 4 dynamic GPL frameworks in {args.output_dir})"
        )
        return 0

    print(f"OK: staged static MIT iOS xcframeworks for {args.flavor} (onnxruntime + libjchess_patricia.a)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
