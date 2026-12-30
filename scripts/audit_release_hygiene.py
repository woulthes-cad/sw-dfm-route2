"""Audit an exported release tree without modifying it."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from results import require, table, verify_extended_evidence

BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".pdf"}

PATTERNS = {
    "win_path": r"(?<!\w)[a-z]:\\",
    "unc_path": r"\\\\[a-z0-9_.-]+\\",
    "identity": r"le[n]ovo|local_v[2]_lab|route[2]_hub|[\w.+-]+@[\w.-]+\.[a-z]{2,}",
    "credential": r"\bs[k]-[\w-]{10,}|bearer\s+[\w.-]{8,}|api[_-]?key[\x22']?\s*[:=]\s*[\x22'][^\x22']{6,}",
    "external": r"\bcdn[.]|cdnjs[.]|jsde[l]ivr|unp[k]g[.]|fonts[.]googleapis|img\.shields\.io|(?:src|href)=['\x22]//",
    "retired": "v2_verified" + "_rl_dataset|" + r"\b3," + r"147\b|" + r"\b31" + r"47\b|" + r"\b0\.1" + r"36\b",
}


def scan(value):
    return [name for name, pattern in PATTERNS.items() if re.search(pattern, value, re.I | re.M)]


def forbidden(name):
    return (
        name.casefold() in {".git", "__pycache__", ".pytest_cache"}
        or name.casefold().endswith((".sldprt", ".pyc", ".pyo"))
    )


def inventory():
    files = {}
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT).as_posix()
        require(not path.is_symlink() and path.resolve().is_relative_to(ROOT), f"External link: {rel}")
        require(not forbidden(path.name) and not scan(rel), f"Disallowed path: {rel}")
        if path.is_file():
            data = path.read_bytes()
            if path.suffix.lower() not in BINARY_SUFFIXES:
                content = data.decode("utf-8-sig")
                issues = scan(content)
                require(not issues and "\0" not in content, f"{rel} {issues}")
            if rel != "release-lock.json":
                files[rel] = hashlib.sha256(data).hexdigest()
    return files


def check_docs():
    table()
    verify_extended_evidence()
    md_tokens = [
        "21/26",
        "80.77%",
        "6/26",
        "23.08%",
        "9/20",
        "12/20",
        "0.0012285",
        "10/20",
        "17/20",
        "18/20",
        "90%",
        "140,580",
        "27.2%",
        "0.00043592",
        "COUPLED_MOTOR_ENDCAP",
        "COUPLED_HYDRAULIC_MANIFOLD",
        "COUPLED_RIBBED_THINWALL_HOUSING",
    ]
    for name in ("README.md", "README_ZH.md", "LEADERBOARD.md"):
        content = (ROOT / name).read_text(encoding="utf-8")
        for tok in md_tokens:
            require(tok in content, f"{name} missing required token: {tok}")
        if name != "LEADERBOARD.md":
            require("10.5281/zenodo.25676940" in content, f"{name} missing Zenodo DOI")

    html_tokens = [
        "10.5281/zenodo.25676940",
        "18/20",
        "140,580",
        "27.2%",
        "3.71 mm",
        "3.80 mm",
        "4.00 mm",
        "WAL RBI 3/3 (100%)",
    ]
    for name in ("docs/index.html", "docs/index_zh.html"):
        content = (ROOT / name).read_text(encoding="utf-8")
        for tok in html_tokens:
            require(tok in content, f"{name} missing required token: {tok}")


def main():
    check_docs()
    locked = json.loads((ROOT / "release-lock.json").read_bytes())
    require(inventory() == locked, "Release inventory or digest mismatch")
    subprocess.run(
        [sys.executable, "-B", "examples/reproduce_offline_smoke.py"],
        cwd=ROOT,
        timeout=60,
        check=True,
    )
    require(inventory() == locked, "Smoke modified the package")
    print(f"PASS | {len(locked) + 1} files | hygiene, evidence, tables and smoke")


if __name__ == "__main__":
    main()
