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
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from engine_build_lib import extract_tar_safe, fetch_verified

ROOT = Path(__file__).resolve().parent.parent
NATIVE_DIR = ROOT / "native"
DEFAULT_FW_OUT = ROOT / "build/ios/frameworks"
DEFAULT_ORT_INCLUDE_OUT = ROOT / "build/ios/include/onnxruntime"

FLAVOR_ENGINES: dict[str, list[str]] = {
    "appstore_mit": ["patricia"],
    "sideload_full": ["patricia", "stockfish", "berserk", "plentychess", "lc0"],
}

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
        ]
        if forbidden:
            raise RuntimeError(
                f"AppStoreMit IPA {ipa_path.name} contains disallowed engine/weight artifacts: {forbidden[:5]}"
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


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Build, fetch & verify embedded iOS xcframeworks")
    parser.add_argument("--flavor", choices=sorted(FLAVOR_ENGINES.keys()), default="appstore_mit")
    parser.add_argument("--check-only", action="store_true", help="Verify manifests & licenses only")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_FW_OUT, help="Directory for output .xcframeworks")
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
    print(f"OK: staged static MIT iOS xcframeworks for {args.flavor} (onnxruntime + libjchess_patricia.a)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
