#!/usr/bin/env python3
"""
SHA-256 Verified Blind-Pool Fetcher for sw-cad-agent (Route 2)

Pure Python standard library (no external dependencies).
Downloads upstream open-source .SLDPRT files listed in
benchmarks/manifests/blind_pool_33_manifest.json and verifies SHA-256 checksums.

Security & compliance hardening:
- Validates part_id against safe identifier characters (no path traversal).
- Allows only https:// URLs and .SLDPRT/.sldprt target extensions.
- Enforces per-file download size limit (--max-bytes, default 50 MiB).
- Verifies resolved destination path stays strictly inside --out-dir.
- Skips strong copyleft licenses (GPL-3.0, CERN-OHL-S-2.0) unless --include-copyleft.
- Skips UNKNOWN / unlisted licenses unless --include-unknown-license.
- Downloads to a sibling temp file, verifies SHA-256, then atomically replaces target.
  On failure or checksum mismatch, only the temp file is removed; existing files stay intact.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import re
import socket
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_MANIFEST = Path(__file__).resolve().parent / "manifests" / "blind_pool_33_manifest.json"
PERMISSIVE_LICENSES = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "CC-BY-4.0", "CERN-OHL-P-2.0", "ISC"}
COPYLEFT_LICENSES = {"GPL-3.0", "GPL-2.0", "AGPL-3.0", "LGPL-3.0", "CERN-OHL-S-2.0"}
ALLOWED_EXTS = {".sldprt"}
ALLOWED_HOSTS = {"raw.githubusercontent.com", "objects.githubusercontent.com"}
SAFE_PART_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
DEFAULT_MAX_BYTES = 50 * 1024 * 1024  # 50 MiB


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(manifest_path: Path) -> List[Dict[str, Any]]:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError(f"Invalid or empty manifest: {manifest_path}")
    return data


def validate_part_id(part_id: Any) -> str:
    pid = str(part_id or "").strip()
    if not pid or ".." in pid or "/" in pid or "\\" in pid or not SAFE_PART_ID_RE.match(pid):
        raise ValueError(f"Unsafe part_id: {part_id!r}")
    return pid


def validate_url_and_filename(url: str, pid: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError(f"Only https:// URLs are allowed for {pid}: {url!r}")
    raw_name = Path(urllib.parse.unquote(parsed.path)).name
    if not raw_name or raw_name in {".", ".."} or "/" in raw_name or "\\" in raw_name:
        raw_name = f"{pid}.SLDPRT"
    if Path(raw_name).suffix.lower() not in ALLOWED_EXTS:
        raise ValueError(f"Unexpected file extension for {pid}: {raw_name!r} (expected .SLDPRT)")
    return raw_name


def resolve_safe_dest(out_dir_resolved: Path, pid: str, fname: str) -> Path:
    dest = (out_dir_resolved / pid / fname).resolve()
    try:
        dest.relative_to(out_dir_resolved)
    except ValueError as exc:
        raise ValueError(f"Path traversal blocked for {pid}: {dest}") from exc
    return dest


def classify_license(lic: str, include_copyleft: bool, include_unknown: bool) -> str:
    if lic in PERMISSIVE_LICENSES:
        return "FETCH"
    if lic in COPYLEFT_LICENSES:
        return "FETCH" if include_copyleft else "SKIP_COPYLEFT"
    return "FETCH" if include_unknown else "SKIP_UNKNOWN_LIC"


def _validate_https_host(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.netloc or not parsed.hostname:
        raise ValueError(f"Only https:// URLs are allowed (got {url!r})")
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError(f"Refusing loopback redirect/target host: {host!r}")
    if host not in ALLOWED_HOSTS:
        raise ValueError(f"Untrusted download host {host!r}; allowed: {sorted(ALLOWED_HOSTS)}")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError(f"Refusing non-public IP target: {host!r}")
    except ValueError as exc:
        if "Refusing non-public" in str(exc):
            raise
        pass


class _SafeHttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_https_host(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_SAFE_OPENER = urllib.request.build_opener(_SafeHttpsRedirectHandler)


def download_atomic(url: str, dest: Path, expected_sha: str, timeout: int, max_bytes: int) -> None:
    _validate_https_host(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".dl_", suffix=".part", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        h = hashlib.sha256()
        total = 0
        req = urllib.request.Request(url, headers={"User-Agent": "sw-cad-agent-fetcher/1.1"})
        with _SAFE_OPENER.open(req, timeout=timeout) as resp, os.fdopen(fd, "wb") as out_f:
            fd = -1  # ownership transferred to out_f
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"File exceeds --max-bytes ({max_bytes} bytes)")
                h.update(chunk)
                out_f.write(chunk)
        actual_sha = h.hexdigest().lower()
        if actual_sha != expected_sha:
            raise ValueError(f"SHA-256 mismatch: expected {expected_sha[:12]}..., got {actual_sha[:12]}...")
        os.replace(str(tmp_path), str(dest))
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        tmp_path.unlink(missing_ok=True)
        raise


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch and SHA-256 verify the 33-part Route 2 external blind-test pool."
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST, help="Path to blind_pool_33_manifest.json")
    parser.add_argument("--out-dir", type=Path, default=Path("blind_pool_downloaded"), help="Destination directory for downloaded .SLDPRT files")
    parser.add_argument("--dry-run", action="store_true", help="Print manifest summary and license counts without network access")
    parser.add_argument("--include-copyleft", action="store_true", help="Also download strong copyleft parts (GPL-3.0, CERN-OHL-S-2.0)")
    parser.add_argument("--include-unknown-license", action="store_true", help="Also download parts with UNKNOWN or unlisted licenses")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help=f"Maximum allowed size per file in bytes (default: {DEFAULT_MAX_BYTES})")
    parser.add_argument("--timeout", type=int, default=30, help="Per-file HTTP download timeout in seconds")
    args = parser.parse_args(argv)

    if args.max_bytes <= 0:
        raise ValueError("--max-bytes must be positive")

    items = load_manifest(args.manifest)
    lic_counts = Counter(str(it.get("license") or "UNKNOWN").strip() or "UNKNOWN" for it in items)

    print(f"[manifest] {args.manifest} | total_parts={len(items)}")
    print("[licenses]", dict(sorted(lic_counts.items())))

    selected = []
    skipped_copyleft = []
    skipped_unknown = []
    for it in items:
        pid = validate_part_id(it.get("part_id"))
        lic = str(it.get("license") or "UNKNOWN").strip() or "UNKNOWN"
        action = classify_license(lic, args.include_copyleft, args.include_unknown_license)
        if action == "FETCH":
            selected.append((pid, lic, it))
        elif action == "SKIP_COPYLEFT":
            skipped_copyleft.append(pid)
        else:
            skipped_unknown.append(pid)

    print(
        f"[plan] selected={len(selected)} | skipped_copyleft={len(skipped_copyleft)} "
        f"| skipped_unknown_license={len(skipped_unknown)} "
        f"(pass --include-copyleft / --include-unknown-license to include)"
    )

    if args.dry_run:
        for idx, it in enumerate(items, 1):
            pid = validate_part_id(it.get("part_id"))
            lic = str(it.get("license") or "UNKNOWN").strip() or "UNKNOWN"
            flag = classify_license(lic, args.include_copyleft, args.include_unknown_license)
            print(
                f"  {idx:02d}. [{flag:16s}] {pid:36s} | {lic:14s} | "
                f"sha256={str(it.get('sha256', ''))[:12]}... | {it.get('repo_name', '')}"
            )
        print("[dry-run] Complete (0 network requests).")
        return 0

    out_dir_resolved = args.out_dir.resolve()
    out_dir_resolved.mkdir(parents=True, exist_ok=True)
    ok_count = 0
    fail_count = 0
    for pid, lic, it in selected:
        url = str(it.get("file_url") or "").strip()
        expected_sha = str(it.get("sha256") or "").strip().lower()
        if not url or not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
            print(f"[ERROR] {pid}: missing or invalid file_url / sha256", file=sys.stderr)
            fail_count += 1
            continue
        try:
            fname = validate_url_and_filename(url, pid)
            dest = resolve_safe_dest(out_dir_resolved, pid, fname)
            if dest.is_file() and sha256_file(dest).lower() == expected_sha:
                print(f"[CACHED] {pid} -> {dest.name} (SHA-256 verified)")
                ok_count += 1
                continue
            download_atomic(url, dest, expected_sha, args.timeout, args.max_bytes)
            print(f"[OK] {pid} -> {dest.name} (SHA-256 verified)")
            ok_count += 1
        except Exception as exc:
            print(f"[FAIL] {pid}: {exc}", file=sys.stderr)
            fail_count += 1

    print(
        f"[done] verified={ok_count}/{len(selected)} | failed={fail_count} "
        f"| skipped_copyleft={len(skipped_copyleft)} | skipped_unknown_license={len(skipped_unknown)}"
    )
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
