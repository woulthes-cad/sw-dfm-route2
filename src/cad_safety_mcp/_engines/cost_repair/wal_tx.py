"""Deterministic fsync Write-Ahead Log (WAL) transaction engine for parametric CAD edits."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class ParametricWALTransaction:
    """Single-part atomic WAL manager backed by active/backup parameter JSON + B-Rep snapshot."""

    def __init__(self, tx_dir: Path, tx_id: str, initial_params: Dict[str, Any], initial_brep: bytes) -> None:
        self.tx_dir = Path(tx_dir)
        self.tx_dir.mkdir(parents=True, exist_ok=True)
        self.tx_id = tx_id
        self.active_params_path = self.tx_dir / "active_params.json"
        self.backup_params_path = self.tx_dir / "backup_params.json"
        self.active_brep_path = self.tx_dir / "active.brep"
        self.backup_brep_path = self.tx_dir / "backup.brep"
        self.wal_path = self.tx_dir / "wal.jsonl"

        params_bytes = (json.dumps(initial_params, sort_keys=True, indent=2) + "\n").encode("utf-8")
        _atomic_write_bytes(self.active_params_path, params_bytes)
        _atomic_write_bytes(self.backup_params_path, params_bytes)
        _atomic_write_bytes(self.active_brep_path, initial_brep)
        _atomic_write_bytes(self.backup_brep_path, initial_brep)

        self.orig_params_sha256 = _sha256_bytes(params_bytes)
        self.orig_brep_sha256 = _sha256_bytes(initial_brep)
        self.timeline: List[Dict[str, Any]] = []
        self._seq = 0
        self.state = "INIT"
        self._append("TX_BEGIN", {
            "params_sha256": self.orig_params_sha256,
            "brep_sha256": self.orig_brep_sha256,
        })
        self.state = "ACTIVE"

    def _append(self, event: str, detail: Dict[str, Any]) -> None:
        self._seq += 1
        rec = {"seq": self._seq, "tx_id": self.tx_id, "event": event, **detail}
        self.timeline.append(rec)
        payload = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in self.timeline).encode("utf-8")
        _atomic_write_bytes(self.wal_path, payload)

    def stage_step(
        self,
        step_name: str,
        new_params: Dict[str, Any],
        new_brep: bytes,
        gate_passed: bool,
        gate_detail: Dict[str, Any],
    ) -> None:
        if self.state != "ACTIVE":
            raise RuntimeError(f"Cannot stage step in state {self.state}")
        params_bytes = (json.dumps(new_params, sort_keys=True, indent=2) + "\n").encode("utf-8")
        _atomic_write_bytes(self.active_params_path, params_bytes)
        _atomic_write_bytes(self.active_brep_path, new_brep)
        self._append("STEP_APPLY", {
            "step": step_name,
            "params_sha256": _sha256_bytes(params_bytes),
            "brep_sha256": _sha256_bytes(new_brep),
        })
        self._append("GATE_CHECK", {
            "step": step_name,
            "passed": bool(gate_passed),
            "detail": gate_detail,
        })

    def commit(self) -> Dict[str, Any]:
        if self.state != "ACTIVE":
            raise RuntimeError(f"Cannot commit in state {self.state}")
        active_p = self.active_params_path.read_bytes()
        active_b = self.active_brep_path.read_bytes()
        _atomic_write_bytes(self.backup_params_path, active_p)
        _atomic_write_bytes(self.backup_brep_path, active_b)
        self.state = "COMMITTED"
        self._append("TX_COMMIT", {
            "final_params_sha256": _sha256_bytes(active_p),
            "final_brep_sha256": _sha256_bytes(active_b),
        })
        return {
            "tx_id": self.tx_id,
            "state": self.state,
            "orig_brep_sha256": self.orig_brep_sha256,
            "final_brep_sha256": _sha256_bytes(active_b),
            "rollback_verified": False,
            "timeline": list(self.timeline),
        }

    def rollback(self, reason: str) -> Dict[str, Any]:
        if self.state != "ACTIVE":
            raise RuntimeError(f"Cannot rollback in state {self.state}")
        backup_p = self.backup_params_path.read_bytes()
        backup_b = self.backup_brep_path.read_bytes()
        _atomic_write_bytes(self.active_params_path, backup_p)
        _atomic_write_bytes(self.active_brep_path, backup_b)

        act_p_sha = _sha256_bytes(self.active_params_path.read_bytes())
        bak_p_sha = _sha256_bytes(self.backup_params_path.read_bytes())
        act_b_sha = _sha256_bytes(self.active_brep_path.read_bytes())
        bak_b_sha = _sha256_bytes(self.backup_brep_path.read_bytes())

        tri_hash_ok = (
            act_p_sha == bak_p_sha == self.orig_params_sha256
            and act_b_sha == bak_b_sha == self.orig_brep_sha256
        )
        self.state = "ROLLED_BACK"
        self._append("TX_ROLLBACK", {
            "reason": reason,
            "active_brep_sha256": act_b_sha,
            "backup_brep_sha256": bak_b_sha,
            "orig_brep_sha256": self.orig_brep_sha256,
            "tri_hash_verified": tri_hash_ok,
        })
        return {
            "tx_id": self.tx_id,
            "state": self.state,
            "orig_brep_sha256": self.orig_brep_sha256,
            "final_brep_sha256": act_b_sha,
            "rollback_verified": tri_hash_ok,
            "timeline": list(self.timeline),
        }
