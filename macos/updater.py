"""Zero-dependency macOS auto-updater for AnyPath.

Checks a lightweight static JSON manifest hosted on GitHub Pages
(`https://m1kasaz.github.io/anypath/update.json`, CDN-cached with zero API rate limits),
falling back to the public GitHub `/releases/latest` redirect if needed.

For standalone `.dmg` installs, supports verified download -> SHA-256 check ->
`codesign` + `--self-test` verification -> atomic `.app` swap -> automatic relaunch.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from Foundation import NSBundle

APP_VERSION = "0.2.0"
GITHUB_REPO = "m1kasaz/anypath"
UPDATE_MANIFEST_URL = "https://m1kasaz.github.io/anypath/update.json"
RELEASES_LATEST_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
UPDATES_CACHE_DIR = Path.home() / ".cache" / "anypath" / "updates"

_SEMVER_RE = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(.*)$")
_TAG_PATH_RE = re.compile(r"/releases/tag/([^/?#]+)")
_SHA256_RE = re.compile(r"(?:sha256[:\s]+|`)([0-9a-fA-F]{64})\b")


@dataclass(frozen=True)
class UpdateInfo:
    """Metadata describing an available AnyPath release."""

    current_version: str
    latest_version: str
    tag_name: str
    html_url: str
    release_notes: str = ""
    asset_name: str = ""
    asset_url: str = ""
    asset_size: int = 0
    expected_sha256: str = ""
    published_at: str = ""


@dataclass(frozen=True)
class UpdateCheckResult:
    """Outcome of a release check."""

    status: str  # "update_available" | "up_to_date" | "error"
    current_version: str
    update: UpdateInfo | None = None
    error: str = ""


def parse_semver(raw: str) -> tuple[int, int, int, int]:
    """Parse 'v0.2.0' / '0.2.0-rc1' into a sortable tuple (major, minor, patch, is_stable)."""
    text = (raw or "").strip()
    m = _SEMVER_RE.match(text)
    if not m:
        return (0, 0, 0, 0)
    major = int(m.group(1))
    minor = int(m.group(2) or 0)
    patch = int(m.group(3) or 0)
    suffix = (m.group(4) or "").strip()
    is_stable = 0 if suffix.startswith("-") else 1
    return (major, minor, patch, is_stable)


def is_newer_version(latest: str, current: str) -> bool:
    return parse_semver(latest) > parse_semver(current)


def extract_sha256_from_notes(notes: str) -> str:
    m = _SHA256_RE.search(notes or "")
    return m.group(1).lower() if m else ""


def get_current_version() -> str:
    """Return the running app version (prefers Info.plist CFBundleShortVersionString)."""
    try:
        bundle = NSBundle.mainBundle()
        if bundle is not None:
            info = bundle.infoDictionary()
            if info:
                ver = str(info.get("CFBundleShortVersionString") or "").strip()
                if ver and _SEMVER_RE.match(ver):
                    return ver
    except Exception:
        pass
    return APP_VERSION


def get_running_app_bundle_path() -> Path | None:
    """Return the enclosing `.app` bundle path when launched as a macOS app, else None."""
    try:
        bundle = NSBundle.mainBundle()
        if bundle is not None:
            bpath = str(bundle.bundlePath() or "")
            if bpath.endswith(".app") and os.path.isdir(bpath):
                return Path(bpath)
    except Exception:
        pass
    exe = Path(sys.executable).resolve()
    for parent in exe.parents:
        if parent.name.endswith(".app"):
            return parent
    return None


def is_standalone_bundle(bundle_path: Path | None = None) -> bool:
    """Return True if the running `.app` is a self-contained DMG bundle (not source-linked)."""
    path = bundle_path if bundle_path is not None else get_running_app_bundle_path()
    if path is None:
        return False
    return (path / "Contents" / "Resources" / "app" / "macos").is_dir()


def _build_ssl_context() -> ssl.SSLContext:
    for cafile in ("/etc/ssl/cert.pem", "/private/etc/ssl/cert.pem"):
        if os.path.exists(cafile):
            return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()


def _parse_manifest_payload(
    payload: dict,
    current_version: str,
    arch: str,
) -> UpdateCheckResult:
    latest_ver = str(payload.get("version") or payload.get("tag") or "").lstrip("v").strip()
    tag = str(payload.get("tag") or (f"v{latest_ver}" if latest_ver else "")).strip()
    if not latest_ver:
        return UpdateCheckResult("error", current_version, error="更新清单缺少版本号")

    if not is_newer_version(latest_ver, current_version):
        return UpdateCheckResult("up_to_date", current_version)

    html_url = str(payload.get("html_url") or RELEASES_LATEST_URL).strip()
    notes = str(payload.get("notes") or "").strip()
    published_at = str(payload.get("published_at") or "").strip()

    assets = payload.get("assets")
    chosen: dict = {}
    if isinstance(assets, dict):
        chosen = assets.get(arch) or assets.get("universal") or {}

    asset_name = str(chosen.get("name") or "")
    asset_url = str(chosen.get("url") or "")
    asset_size = int(chosen.get("size") or 0)
    expected_sha256 = str(chosen.get("sha256") or extract_sha256_from_notes(notes)).lower()

    info = UpdateInfo(
        current_version=current_version,
        latest_version=latest_ver,
        tag_name=tag,
        html_url=html_url,
        release_notes=notes,
        asset_name=asset_name,
        asset_url=asset_url,
        asset_size=asset_size,
        expected_sha256=expected_sha256,
        published_at=published_at,
    )
    return UpdateCheckResult("update_available", current_version, update=info)


class _CaptureRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Stop at the first redirect and return the 3xx response so we never download HTML."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _check_via_release_redirect(
    current_version: str,
    arch: str,
    timeout_sec: float,
    ctx: ssl.SSLContext,
    releases_url: str = RELEASES_LATEST_URL,
) -> UpdateCheckResult:
    """Rate-limit-free fallback: inspect GitHub /releases/latest redirect Location header."""
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ctx),
        _CaptureRedirectHandler(),
    )
    req = urllib.request.Request(
        releases_url,
        method="HEAD",
        headers={"User-Agent": f"AnyPath/{current_version}"},
    )
    final_url = releases_url
    try:
        with opener.open(req, timeout=timeout_sec) as resp:
            final_url = resp.headers.get("Location") or resp.geturl()
    except urllib.error.HTTPError as err:
        if err.code in (301, 302, 303, 307, 308) and err.headers.get("Location"):
            final_url = err.headers.get("Location")
        else:
            raise

    m = _TAG_PATH_RE.search(final_url)
    if not m:
        return UpdateCheckResult("error", current_version, error="无法解析最新版本号")
    tag = m.group(1).strip()
    latest_ver = tag.lstrip("v")
    if not is_newer_version(latest_ver, current_version):
        return UpdateCheckResult("up_to_date", current_version)

    asset_name = f"AnyPath-{latest_ver}-{arch}.dmg" if arch == "arm64" else ""
    asset_url = (
        f"https://github.com/{GITHUB_REPO}/releases/download/{tag}/{asset_name}"
        if asset_name
        else ""
    )
    html_url = (
        final_url
        if final_url.startswith(("http://", "https://"))
        else f"https://github.com/{GITHUB_REPO}/releases/tag/{tag}"
    )
    info = UpdateInfo(
        current_version=current_version,
        latest_version=latest_ver,
        tag_name=tag,
        html_url=html_url,
        asset_name=asset_name,
        asset_url=asset_url,
    )
    return UpdateCheckResult("update_available", current_version, update=info)


def check_for_updates(
    current_version: str | None = None,
    arch: str | None = None,
    timeout_sec: float = 8.0,
    manifest_url: str = UPDATE_MANIFEST_URL,
    releases_url: str = RELEASES_LATEST_URL,
) -> UpdateCheckResult:
    """Check whether a newer AnyPath release is available (no telemetry, no API rate limit)."""
    cur = current_version or get_current_version()
    machine = (arch or platform.machine() or "arm64").lower()
    ctx = _build_ssl_context()

    manifest_err = ""
    try:
        req = urllib.request.Request(
            manifest_url,
            headers={
                "Accept": "application/json",
                "User-Agent": f"AnyPath/{cur}",
                "Cache-Control": "no-cache",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout_sec, context=ctx) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if isinstance(payload, dict):
            return _parse_manifest_payload(payload, cur, machine)
    except Exception as exc:
        manifest_err = str(exc)

    try:
        return _check_via_release_redirect(
            cur, machine, timeout_sec, ctx, releases_url=releases_url
        )
    except Exception as exc:
        detail = manifest_err or str(exc)
        return UpdateCheckResult("error", cur, error=f"检查更新失败：{detail}")


def verify_file_sha256(file_path: Path, expected_hex: str) -> bool:
    """Return True if file_path matches expected 64-char SHA-256 hex digest."""
    expected = (expected_hex or "").strip().lower()
    if len(expected) != 64:
        return False
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower() == expected


def download_dmg(
    info: UpdateInfo,
    dest_dir: Path = UPDATES_CACHE_DIR,
    timeout_sec: float = 120.0,
    on_progress: Callable[[int, int], None] | None = None,
) -> Path:
    """Download the release DMG and verify SHA-256 if provided."""
    if not info.asset_url:
        raise RuntimeError("当前架构暂无预构建 .dmg 安装包")
    dest_dir.mkdir(parents=True, exist_ok=True)
    fname = info.asset_name or f"AnyPath-{info.latest_version}.dmg"
    part_path = dest_dir / f"{fname}.part"
    final_path = dest_dir / fname

    ctx = _build_ssl_context()
    req = urllib.request.Request(
        info.asset_url,
        headers={"User-Agent": f"AnyPath/{info.current_version}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec, context=ctx) as resp:
            total = int(resp.headers.get("Content-Length") or info.asset_size or 0)
            downloaded = 0
            with part_path.open("wb") as out:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if on_progress is not None:
                        on_progress(downloaded, total)
        part_path.replace(final_path)
    except Exception:
        part_path.unlink(missing_ok=True)
        raise

    if info.expected_sha256 and not verify_file_sha256(final_path, info.expected_sha256):
        final_path.unlink(missing_ok=True)
        raise RuntimeError("安装包 SHA-256 校验失败，已中止更新")
    return final_path


def prepare_and_launch_inplace_update(
    info: UpdateInfo,
    target_app: Path | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> None:
    """Download, verify, mount, self-test, and schedule an atomic app swap + relaunch.

    After this function returns cleanly, the caller should immediately quit the running
    AnyPath process so the detached swap helper can replace the `.app` and relaunch it.
    """
    app_path = target_app if target_app is not None else get_running_app_bundle_path()
    if app_path is None or not is_standalone_bundle(app_path):
        raise RuntimeError("当前为源码开发模式，请通过 git pull && ./build_app.sh 更新")
    if not os.access(app_path.parent, os.W_OK):
        raise RuntimeError(f"没有权限写入目录：{app_path.parent}")

    dmg_path = download_dmg(info, on_progress=on_progress)
    mount_dir = Path(tempfile.mkdtemp(prefix="anypath_upd_mnt_"))
    mounted = False
    try:
        attach = subprocess.run(
            [
                "hdiutil",
                "attach",
                "-nobrowse",
                "-readonly",
                "-mountpoint",
                str(mount_dir),
                str(dmg_path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if attach.returncode != 0:
            raise RuntimeError(f"挂载安装包失败：{attach.stderr.strip() or attach.stdout.strip()}")
        mounted = True

        new_app = mount_dir / "AnyPath.app"
        if not new_app.is_dir():
            raise RuntimeError("安装包中未找到 AnyPath.app")

        # Verify ad-hoc signature integrity and run self-test before touching installed app
        cs = subprocess.run(
            ["codesign", "-vv", "--deep", str(new_app)],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if cs.returncode != 0:
            raise RuntimeError(f"安装包签名校验未通过：{cs.stderr.strip()}")

        st = subprocess.run(
            [str(new_app / "Contents" / "MacOS" / "AnyPath"), "--self-test"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if st.returncode != 0 or "ANYPATH_BUNDLE_OK" not in st.stdout:
            raise RuntimeError(f"新版本自检未通过：{st.stderr.strip() or st.stdout.strip()}")

        # Spawn detached atomic swap script; it takes over ownership of mount_dir & dmg_path.
        old_pid = os.getpid()
        backup_app = app_path.parent / f".AnyPath.bak.{old_pid}.app"
        script = f"""
set -e
OLD_PID={old_pid}
TARGET={shlex.quote(str(app_path))}
BACKUP={shlex.quote(str(backup_app))}
SRC={shlex.quote(str(new_app))}
MNT={shlex.quote(str(mount_dir))}
DMG={shlex.quote(str(dmg_path))}

cleanup() {{
  hdiutil detach -force "$MNT" >/dev/null 2>&1 || true
  rmdir "$MNT" >/dev/null 2>&1 || true
  rm -f "$DMG" >/dev/null 2>&1 || true
}}
trap cleanup EXIT

i=0
while kill -0 "$OLD_PID" 2>/dev/null && [ $i -lt 75 ]; do
  sleep 0.2
  i=$((i + 1))
done

rm -rf "$BACKUP"
if [ -d "$TARGET" ]; then
  mv "$TARGET" "$BACKUP"
fi

if ditto "$SRC" "$TARGET"; then
  xattr -cr "$TARGET" >/dev/null 2>&1 || true
  rm -rf "$BACKUP"
  open "$TARGET"
else
  rm -rf "$TARGET"
  if [ -d "$BACKUP" ]; then
    mv "$BACKUP" "$TARGET"
  fi
  exit 1
fi
"""
        subprocess.Popen(
            ["/bin/sh", "-c", script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        mounted = False  # Ownership transferred to detached updater script
    finally:
        if mounted:
            subprocess.run(
                ["hdiutil", "detach", "-force", str(mount_dir)],
                capture_output=True,
                timeout=15,
                check=False,
            )
            shutil.rmtree(mount_dir, ignore_errors=True)
