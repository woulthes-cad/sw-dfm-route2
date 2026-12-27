#!/usr/bin/env python3
"""
Route 2 Markdown & LaTeX booktabs Table Exporter (export_tables.py)

Exports:
  - summary_tables.md : Clean Markdown tables for engineering review & README
  - paper_tables.tex  : Publication-ready LaTeX booktabs tables (\\toprule / \\midrule / \\bottomrule)

Strict guarantees:
  - Normalizes -0.0 / -0.00 / -0.00% to exact 0.0 / 0.00 / 0.00%
  - Gracefully degrades missing / None / NaN fields to "—" (Markdown) or "---" (LaTeX)
  - Properly escapes LaTeX special characters (_, %, $, &, #)
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from eval_metrics import evaluate_directory, normalize_zero


def clean_float(val: Any, decimals: int = 2) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(num) or math.isinf(num):
        return None
    return normalize_zero(num, decimals)


def fmt_val(val: Any, decimals: int = 2, suffix: str = "", prefix: str = "", missing: str = "—") -> str:
    num = clean_float(val, decimals)
    if num is None:
        return missing
    # Extra guard against "-0.00"
    formatted = f"{num:.{decimals}f}"
    if formatted.startswith("-") and float(formatted) == 0.0:
        formatted = formatted[1:]
    return f"{prefix}{formatted}{suffix}"


def fmt_int(val: Any, missing: str = "—") -> str:
    num = clean_float(val, 0)
    if num is None:
        return missing
    return f"{int(round(num))}"


def latex_escape(text: str) -> str:
    s = str(text)
    replacements = [
        ("\\", r"\textbackslash{}"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
    ]
    for old, new in replacements:
        s = s.replace(old, new)
    return s


def fmt_latex_val(val: Any, decimals: int = 2, suffix: str = "", prefix: str = "") -> str:
    raw = fmt_val(val, decimals=decimals, suffix=suffix, prefix=prefix, missing="---")
    if raw == "---":
        return "---"
    return latex_escape(raw)


def build_core_metric_rows(summary: Dict[str, Any], currency: str = "USD") -> List[Tuple[str, str, str]]:
    """Returns list of (Metric Name, Markdown Value, LaTeX Value)."""
    c = summary.get("counts") or {}
    m = summary.get("metrics") or {}
    m1 = m.get("m1_kr_zw") or {}
    m2 = m.get("m2_df_pass") or {}
    m3 = m.get("m3_sfr_udp") or {}
    m4 = m.get("m4_per_10pct") or {}
    m5 = m.get("m5_delta_dfm") or {}
    m6 = m.get("m6_geometry_assembly") or {}
    m7 = m.get("m7_efficiency_cost") or {}

    def pair_md_tex(val: Any, dec: int = 2, suf: str = "", pre: str = "") -> Tuple[str, str]:
        return (
            fmt_val(val, dec, suf, pre, "—"),
            fmt_latex_val(val, dec, suf, pre),
        )

    rows: List[Tuple[str, str, str]] = []

    def add(name: str, val: Any, dec: int = 2, suf: str = "", pre: str = "") -> None:
        md_s, tex_s = pair_md_tex(val, dec, suf, pre)
        rows.append((name, md_s, tex_s))

    rows.append((
        "Alerted In-Scope Subset (Submitted / Completed / Pass)",
        f"{fmt_int(c.get('total'))} / {fmt_int(c.get('in_scope'))} / {fmt_int(c.get('pass'))}",
        f"{fmt_int(c.get('total'), '---')} / {fmt_int(c.get('in_scope'), '---')} / {fmt_int(c.get('pass'), '---')}",
    ))
    add("1. KR-ZW Rebuild Zero-Warning Rate (Alerted Subset)", m1.get("rate_pct"), 2, "%")
    add("2a. DF-Pass Weighted Score (Mean)", m2.get("weighted_score_mean"), 3)
    add("2b. DF-Pass Exact Pass@1 Rate", m2.get("exact_pass_rate_pct"), 2, "%")
    add("3a. Silent-Failure Rate (SFR, lower is better)", m3.get("sfr_pct"), 2, "%")
    add("3b. Protected-Face 3-Item Zero-Drift (UDP, Completed)", m3.get("udp_zero_drift_rate_pct"), 2, "%")
    add("4a. Parametric Edit Robustness PER-Rebuild (±10%)", m4.get("rebuild_rate_pct"), 2, "%")
    add("4b. Parametric Edit Robustness PER-Geometry (±10%)", m4.get("geometry_rate_pct"), 2, "%")
    add("5a. DFM Alerts Cut (Mean / Part)", m5.get("alerts_cut_mean"), 2)
    add("5b. Set Cover Setups Cut (Total)", m5.get("setups_cut_total"), 0)
    add("5c. EDM Elimination Rate (Completed Alerted Parts)", m5.get("edm_elimination_rate_pct"), 2, "%")
    add("5d. CADQuote Pro Cost Reduction (Completed Mean)", m5.get("cost_reduction_in_scope_mean_pct"), 2, "%")
    add("5e. CADQuote Pro Cost Reduction (Completed Median)", m5.get("cost_reduction_in_scope_median_pct"), 2, "%")
    add("5f. CADQuote Pro Cost Reduction (Pass-Only Mean)", m5.get("cost_reduction_pass_mean_pct"), 2, "%")
    add("6a. Global Volumetric IoU (Mean)", m6.get("volumetric_iou_mean"), 4)
    add("6b. Chamfer Distance CD (Mean)", m6.get("chamfer_distance_mean"), 4)
    add("6c. Assembly Interference-Free Rate", m6.get("assembly_interference_free_rate_pct"), 2, "%")
    add("7a. Mean Wall-Clock Runtime (s)", m7.get("runtime_sec_mean"), 2, " s")
    add("7b. Total Tokens Consumed", m7.get("total_tokens_sum"), 0)
    cur_pre = "$" if currency == "USD" else ""
    cur_suf = "" if currency == "USD" else f" {currency}"
    add(f"7c. Total API Cost ({currency})", m7.get("api_cost_usd_total"), 4, cur_suf, cur_pre)
    return rows


def render_markdown(report: Dict[str, Any]) -> str:
    summary = report.get("summary") or {}
    by_family = summary.get("by_family") or {}
    ablations = report.get("ablations") or []
    is_mock = bool(report.get("MOCK_ONLY"))
    currency = "USD" if is_mock else "CNY"
    cur_pre = "$" if is_mock else ""
    cur_suf = "" if is_mock else " CNY"

    lines: List[str] = []
    lines.append("# Route 2 Blind-Test & Ablation Evaluation Tables")
    if is_mock:
        lines.append("\n> **[MOCK_ONLY]** Generated from synthetic verification dataset (`mock_eval_data/`).")

    lathe = (report.get("funnel") or {}).get("rejection_reasons", {}).get("OUT_OF_SCOPE_LATHE")
    if lathe:
        lines.append(f"Excluded turning parts (out of scope): {lathe}")
    # Table 1: Overall 6+1 Metrics
    lines.append("\n## Table 1: Core 6+1 Benchmark Metrics\n")
    lines.append("| Metric | Value |")
    lines.append("| :--- | ---: |")
    for name, md_val, _ in build_core_metric_rows(summary, currency=currency):
        lines.append(f"| {name} | {md_val} |")

    # Table 2: Cross-Family ΔDFM
    lines.append("\n## Table 2: Cross-Family Manufacturability & Cost Delta ($\\Delta$DFM)\n")
    lines.append(f"| Part Family | N (Pass) | Quote Before ({currency}) | Quote After ({currency}) | Mean Cut | Median Cut | Setups Cut | EDM Eliminated |")
    lines.append("| :--- | :---: | ---: | ---: | ---: | ---: | ---: | :---: |")
    if by_family:
        for fam, fd in by_family.items():
            edm_cell = f"{fmt_int(fd.get('edm_eliminated'))}/{fmt_int(fd.get('edm_initial'))}" if (fd.get("edm_initial") or 0) > 0 else "—"
            lines.append(
                f"| {fam} | {fmt_int(fd.get('count'))} ({fmt_int(fd.get('pass_count'))}) "
                f"| {fmt_val(fd.get('before_quote_mean'), 2, cur_suf, cur_pre)} "
                f"| {fmt_val(fd.get('after_quote_mean'), 2, cur_suf, cur_pre)} "
                f"| {fmt_val(fd.get('cost_reduction_mean_pct'), 2, '%')} "
                f"| {fmt_val(fd.get('cost_reduction_median_pct'), 2, '%')} "
                f"| {fmt_int(fd.get('total_setups_cut'))} "
                f"| {edm_cell} |"
            )
    else:
        lines.append("| — | — | — | — | — | — | — | — |")

    # Table 3: Ablation Study
    lines.append("\n## Table 3: Ablation Study Comparison\n")
    lines.append(f"| Variant | KR-ZW | DF-Pass@1 | UDP (Zero-Drift) | SFR (↓) | Mean Cost Cut | Median Cost Cut | Total API Cost ({currency}) |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    groups = ablations if ablations else [summary]
    for g in groups:
        gm = g.get("metrics") or {}
        lines.append(
            f"| {g.get('group_name', 'Variant')} "
            f"| {fmt_val((gm.get('m1_kr_zw') or {}).get('rate_pct'), 2, '%')} "
            f"| {fmt_val((gm.get('m2_df_pass') or {}).get('exact_pass_rate_pct'), 2, '%')} "
            f"| {fmt_val((gm.get('m3_sfr_udp') or {}).get('udp_zero_drift_rate_pct'), 2, '%')} "
            f"| {fmt_val((gm.get('m3_sfr_udp') or {}).get('sfr_pct'), 2, '%')} "
            f"| {fmt_val((gm.get('m5_delta_dfm') or {}).get('cost_reduction_in_scope_mean_pct'), 2, '%')} "
            f"| {fmt_val((gm.get('m5_delta_dfm') or {}).get('cost_reduction_in_scope_median_pct'), 2, '%')} "
            f"| {fmt_val((gm.get('m7_efficiency_cost') or {}).get('api_cost_usd_total'), 4, cur_suf, cur_pre)} |"
        )

    lines.append("")
    return "\n".join(lines)


def render_latex(report: Dict[str, Any]) -> str:
    summary = report.get("summary") or {}
    by_family = summary.get("by_family") or {}
    ablations = report.get("ablations") or []
    is_mock = bool(report.get("MOCK_ONLY"))
    currency = "USD" if is_mock else "CNY"
    cur_pre = "$" if is_mock else ""
    cur_suf = "" if is_mock else " CNY"

    lines: List[str] = []
    lines.append("% Auto-generated by route2_eval_toolkit/export_tables.py")
    lines.append("% Requires: \\usepackage{booktabs}")
    if is_mock:
        lines.append("% WARNING: MOCK_ONLY synthetic dataset -- replace with real blind-test data before submission.")
    lines.append("")

    lathe = (report.get("funnel") or {}).get("rejection_reasons", {}).get("OUT_OF_SCOPE_LATHE")
    if lathe:
        lines.append(f"Excluded turning parts (out of scope): {lathe}.")
    # Table 1
    lines.append("\\begin{table}[htbp]")
    lines.append("\\centering")
    lines.append("\\caption{Route 2 Blind-Test Core 6+1 Evaluation Metrics.}")
    lines.append("\\label{tab:route2_core_metrics}")
    lines.append("\\begin{tabular}{lr}")
    lines.append("\\toprule")
    lines.append("Metric & Value \\\\")
    lines.append("\\midrule")
    for name, _, tex_val in build_core_metric_rows(summary, currency=currency):
        lines.append(f"{latex_escape(name)} & {tex_val} \\\\")
    lines.append("\\bottomrule")
    lines.append("\\end{tabular}")
    lines.append("\\end{table}")
    lines.append("")

    # Table 2
    lines.append("\\begin{table}[htbp]")
    lines.append("\\centering")
    lines.append("\\caption{Cross-Family Manufacturability, Setup, EDM, and Quote Delta ($\\Delta$DFM).}")
    lines.append("\\label{tab:route2_family_delta}")
    lines.append("\\begin{tabular}{lcrrrrrc}")
    lines.append("\\toprule")
    lines.append(f"Part Family & $N$ (Pass) & Quote Before ({currency}) & Quote After ({currency}) & Mean Cut & Median Cut & Setups Cut & EDM Elim. \\\\")
    lines.append("\\midrule")
    if by_family:
        for fam, fd in by_family.items():
            edm_cell = f"{fmt_int(fd.get('edm_eliminated'), '0')}/{fmt_int(fd.get('edm_initial'), '0')}" if (fd.get("edm_initial") or 0) > 0 else "---"
            lines.append(
                f"{latex_escape(fam)} & {fmt_int(fd.get('count'), '0')} ({fmt_int(fd.get('pass_count'), '0')}) "
                f"& {fmt_latex_val(fd.get('before_quote_mean'), 2, cur_suf, cur_pre)} "
                f"& {fmt_latex_val(fd.get('after_quote_mean'), 2, cur_suf, cur_pre)} "
                f"& {fmt_latex_val(fd.get('cost_reduction_mean_pct'), 2, '%')} "
                f"& {fmt_latex_val(fd.get('cost_reduction_median_pct'), 2, '%')} "
                f"& {fmt_int(fd.get('total_setups_cut'), '---')} "
                f"& {edm_cell} \\\\"
            )
    else:
        lines.append("--- & --- & --- & --- & --- & --- & --- & --- \\\\")
    lines.append("\\bottomrule")
    lines.append("\\end{tabular}")
    lines.append("\\end{table}")
    lines.append("")

    # Table 3
    lines.append("\\begin{table}[htbp]")
    lines.append("\\centering")
    lines.append("\\caption{Ablation Study Comparing Spatial Context and Deterministic Gate Enforcement.}")
    lines.append("\\label{tab:route2_ablation}")
    lines.append("\\begin{tabular}{lrrrrrrr}")
    lines.append("\\toprule")
    lines.append(f"Variant & KR-ZW & DF-Pass@1 & UDP & SFR ($\\downarrow$) & Mean Cut & Med. Cut & API Cost ({currency}) \\\\")
    lines.append("\\midrule")
    groups = ablations if ablations else [summary]
    for g in groups:
        gm = g.get("metrics") or {}
        lines.append(
            f"{latex_escape(str(g.get('group_name', 'Variant')))} "
            f"& {fmt_latex_val((gm.get('m1_kr_zw') or {}).get('rate_pct'), 2, '%')} "
            f"& {fmt_latex_val((gm.get('m2_df_pass') or {}).get('exact_pass_rate_pct'), 2, '%')} "
            f"& {fmt_latex_val((gm.get('m3_sfr_udp') or {}).get('udp_zero_drift_rate_pct'), 2, '%')} "
            f"& {fmt_latex_val((gm.get('m3_sfr_udp') or {}).get('sfr_pct'), 2, '%')} "
            f"& {fmt_latex_val((gm.get('m5_delta_dfm') or {}).get('cost_reduction_in_scope_mean_pct'), 2, '%')} "
            f"& {fmt_latex_val((gm.get('m5_delta_dfm') or {}).get('cost_reduction_in_scope_median_pct'), 2, '%')} "
            f"& {fmt_latex_val((gm.get('m7_efficiency_cost') or {}).get('api_cost_usd_total'), 4, cur_suf, cur_pre)} \\\\"
        )
    lines.append("\\bottomrule")
    lines.append("\\end{tabular}")
    lines.append("\\end{table}")
    lines.append("")
    return "\n".join(lines)


def export_all_tables(report: Dict[str, Any], out_dir: Path) -> Tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "summary_tables.md"
    tex_path = out_dir / "paper_tables.tex"
    md_path.write_text(render_markdown(report), encoding="utf-8")
    tex_path.write_text(render_latex(report), encoding="utf-8")
    return md_path, tex_path


def validate_exported_tables(report: Dict[str, Any], md_text: str, tex_text: str, strict_v1_1: bool = False) -> None:
    import re
    if not (report.get("parts") or []):
        raise ValueError("Refusing to export empty tables: report['parts'] is empty")
    if not ((report.get("summary") or {}).get("by_family") or {}):
        raise ValueError("Refusing to export empty tables: summary['by_family'] is empty")
    neg_zero_re = re.compile(r"-0\.0+(?:%|\\\%)?")
    if neg_zero_re.search(md_text) or neg_zero_re.search(tex_text):
        raise ValueError("Negative zero (-0.00%) detected in exported tables")
    if not bool(report.get("MOCK_ONLY")):
        if re.search(r"\bUSD\b", md_text) or re.search(r"\bUSD\b", tex_text):
            raise ValueError("USD residual detected in non-mock CNY exported tables")
    if strict_v1_1:
        stages = (report.get("funnel") or {}).get("stages") or []
        pooled = stages[0].get("count") if stages else None
        completed = ((report.get("summary") or {}).get("counts") or {}).get("pass")
        ablations = report.get("ablations") or []
        if pooled != 33 or completed != 23 or len(ablations) != 3:
            raise ValueError(f"v1.1 table assertion failed: pooled={pooled}, completed={completed}, ablations={len(ablations)}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export Markdown & LaTeX booktabs tables from Route 2 evaluation report",
        allow_abbrev=False,
    )
    parser.add_argument("--report", "--input", dest="report", type=Path, default=None, help="Precomputed eval_metrics report JSON")
    parser.add_argument("--input-dir", type=Path, default=None, help="Raw JSON directory (runs eval_metrics on the fly)")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory for summary_tables.md & paper_tables.tex")
    parser.add_argument("--strict-v1-1", action="store_true", help="Enforce v1.1 non-empty and exact count assertions")
    args = parser.parse_args()

    if args.report:
        if not args.report.is_file():
            raise SystemExit(f"--report file not found: {args.report}")
        with args.report.open("r", encoding="utf-8-sig") as f:
            report = json.load(f)
    elif args.input_dir:
        if not args.input_dir.is_dir():
            raise SystemExit(f"--input-dir must be an existing directory, got: {args.input_dir}")
        report = evaluate_directory(input_dir=args.input_dir)
    else:
        raise SystemExit("Provide either --report <report.json> or --input-dir <dir>")

    md_path, tex_path = export_all_tables(report, args.out_dir)
    validate_exported_tables(
        report,
        md_path.read_text(encoding="utf-8"),
        tex_path.read_text(encoding="utf-8"),
        strict_v1_1=args.strict_v1_1,
    )
    print(f"[export_tables] Exported Markdown -> {md_path}")
    print(f"[export_tables] Exported LaTeX    -> {tex_path}")


if __name__ == "__main__":
    main()
