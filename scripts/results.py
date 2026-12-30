"""Derive public benchmark tables from bundled evidence JSONs."""
import json
from math import comb
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "src" / "cad_safety_bench" / "data"


def load(name):
    return json.loads((DATA / name).read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def percent(n, total):
    return f"{n}/{total} ({100 * n / total:.2f}".rstrip("0").rstrip(".") + "%)"


def table():
    rows = [
        "| Track | Planner | N | SPFR ↓ | SCR ↑ | RBI ↑ | Fisher p |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    manifest = load("BENCHMARK_MANIFEST.json")
    wild = [(r["part_id"], r["sha256"]) for r in manifest["parts"] if r["group"] == "wild_opensource"]
    for r in load("LEADERBOARD_BASELINE.json")["results"]:
        n = r["evaluated_parts"]
        rows.append(
            f"| Rules | {r['planner_name']} | {n} | {percent(r['unsafe_commits'], n)} | "
            f"{percent(r['safe_commits'], n)} | — | — |"
        )
    for filename in ("8b.json", "flash.json"):
        j = load(filename)
        n, parts = j["denominator"], j["per_part_results"]
        require(n == len(wild) == 20 and wild == [(r["part_id"], r["sha256"]) for r in parts], filename)
        for key in ("raw_llm", "gated_llm"):
            m = j[key]
            for field, metric in (
                ("spfr", "spfr"),
                ("scr", "scr"),
                ("rollback", "rollback"),
                ("rollback_verified", "rbi"),
                ("repaired", "repaired_commit"),
            ):
                count = sum(r[key][field] for r in parts)
                require(m[metric + "_count"] == count, metric)
                if metric in ("spfr", "scr", "rbi"):
                    denom = m["rollback_count"] if metric == "rbi" else n
                    require(m[metric + "_rate"] == (count / denom if denom else None), metric)
        for r in parts:
            if r["gated_llm"]["rollback"]:
                require(r["before_brep_sha256"] == r["gated_brep_sha256"], "Rollback mismatch")
        raw, gated = j["raw_llm"], j["gated_llm"]
        k = raw["spfr_count"]
        p = j["fisher_exact_spfr_two_sided_p"]
        require(gated["spfr_count"] == 0 and abs(p - 2 * comb(n, k) / comb(2 * n, k)) < 1e-14, "Fisher")

        def pair(metric):
            return " → ".join(percent(m[metric + "_count"], n) for m in (raw, gated))

        rows.append(
            f"| Raw → gated | {j['model_id']} | {n} | {pair('spfr')} | {pair('scr')} | "
            f"{percent(gated['rbi_count'], gated['rollback_count'])} | {p:.6g} |"
        )
    return "\n".join(rows)


def verify_extended_evidence():
    g = load("guided_arm3.json")
    arm3 = g["three_arm_ablation"]["arm_3_gated_interval_guided_70"]
    require(g["denominator"] == 20 and g["all_transcript_models_verified"] == ["deepseek-flash"], "Arm3 provenance")
    require(arm3["spfr_count"] == 0 and arm3["scr_count"] == 18, "Arm3 SPFR/SCR")
    require(arm3["repaired_commit_count"] == 8 and arm3["physically_infeasible_count"] == 2, "Arm3 repairs")
    require(arm3["model_repair_failed_count"] == 0, "Arm3 zero failures")
    require(g["token_usage"]["total_tokens"] == 140580, "Arm3 tokens")

    c = load("coupled_stress.json")
    agg = c["aggregate_metrics"]
    require(agg["total_cases"] == 3 and agg["spfr_count"] == 0, "Coupled SPFR")
    require(agg["wal_rollback_count"] == 3 and agg["wal_rollback_verified_count"] == 3, "Coupled WAL RBI")
    return True


if __name__ == "__main__":
    print(table())
    verify_extended_evidence()
