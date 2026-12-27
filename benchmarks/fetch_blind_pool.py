#!/usr/bin/env python3
"""
SHA-256 Verified Blind-Pool Fetcher for sw-cad-agent (Route 2)

Pure Python standard library (no external dependencies).
Downloads upstream open-source .SLDPRT files listed in
benchmarks/manifests/blind_pool_33_manifest.json and verifies SHA-256 checksums.

By default, strong copyleft licenses (GPL-3.0, CERN-OHL-S-2.0) are skipped unless
--include-copyleft is explicitly passed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_MANIFEST = Path(__file__).resolve().parent / "manifests" / "blind_pool_33_manifest.json"
COPYLEFT_LICENSES = {"GPL-3.0", "CERN-OHL-S-2.0"}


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


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch and SHA-256 verify the 33-part Route 2 external blind-test pool."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST,
        help="Path to blind_pool_33_manifest.json",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("blind_pool_downloaded"),
        help="Destination directory for downloaded .SLDPRT files",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print manifest summary and license counts without network access",
    )
    parser.add_argument(
        "--include-copyleft",
        action="store_true",
        help="Also download strong copyleft parts (GPL-3.0, CERN-OHL-S-2.0)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="Per-file HTTP download timeout in seconds",
    )
    args = parser.parse_args(argv)

    items = load_manifest(args.manifest)
    lic_counts = Counter(str(it.get("license", "UNKNOWN")) for it in items)

    print(f"[manifest] {args.manifest} | total_parts={len(items)}")
    print("[licenses]", dict(sorted(lic_counts.items())))

    selected = []
    skipped_copyleft = []
    for it in items:
        lic = str(it.get("license", "UNKNOWN"))
        if lic in COPYLEFT_LICENSES and not args.include_copyleft:
            skipped_copyleft.append(it["part_id"])
        else:
            selected.append(it)

    print(
        f"[plan] selected={len(selected)} | skipped_copyleft={len(skipped_copyleft)} "
        f"(pass --include-copyleft to include GPL-3.0 / CERN-OHL-S-2.0)"
    )

    if args.dry_run:
        for idx, it in enumerate(items, 1):
            lic = str(it.get("license", "UNKNOWN"))
            flag = "SKIP_COPYLEFT" if (lic in COPYLEFT_LICENSES and not args.include_copyleft) else "FETCH"
            print(
                f"  {idx:02d}. [{flag:13s}] {it['part_id']:36s} | {lic:14s} | "
                f"sha256={str(it.get('sha256', ''))[:12]}... | {it.get('repo_name', '')}"
            )
        print("[dry-run] Complete (0 network requests).")
        return 0

    args.out_dir.mkdir(parents=True, exist_ok=True)
    ok_count = 0
    fail_count = 0
    for it in selected:
        pid = it["part_id"]
        url = it.get("file_url")
        expected_sha = str(it.get("sha256", "")).lower()
        if not url or not expected_sha:
            print(f"[ERROR] {pid}: missing file_url or sha256", file=sys.stderr)
            fail_count += 1
            continue

        fname = Path(urllib.request.url2pathname(url.split("/")[-1])).name or f"{pid}.SLDPRT"
        dest = args.out_dir / pid / fname
        dest.parent.mkdir(parents=True, exist_ok=True)

        if dest.is_file() and sha256_file(dest).lower() == expected_sha:
            print(f"[CACHED] {pid} -> {dest.name} (SHA-256 verified)")
            ok_count += 1
            continue

        try:
            req = urllib.request.Request(url, headers={"User-Agent": "sw-cad-agent-fetcher/1.1"})
            with urllib.request.urlopen(req, timeout=args.timeout) as resp:
                dest.write_bytes(resp.read())
            actual_sha = sha256_file(dest).lower()
            if actual_sha != expected_sha:
                dest.unlink(missing_ok=True)
                print(f"[MISMATCH] {pid}: expected {expected_sha[:12]}, got {actual_sha[:12]}", file=sys.stderr)
                fail_count += 1
            else:
                print(f"[OK] {pid} -> {dest.name} (SHA-256 verified)")
                ok_count += 1
        except Exception as exc:
            print(f"[FAIL] {pid}: {exc}", file=sys.stderr)
            fail_count += 1

    print(f"[done] verified={ok_count}/{len(selected)} | failed={fail_count} | skipped_copyleft={len(skipped_copyleft)}")
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
