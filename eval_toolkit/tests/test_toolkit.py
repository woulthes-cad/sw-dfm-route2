#!/usr/bin/env python3
"""
Pytest verification suite for route2_eval_toolkit.
Checks:
  1. 6+1 metrics calculation & multi-source merging (triage + summary + e2e + ablation)
  2. All 4 figures (300 DPI PNG + vector PDF) non-empty, valid headers, 300 DPI metadata, zero font/glyph warnings
  3. Markdown & LaTeX booktabs tables: zero -0.00% / -0.0 artifacts, graceful missing-field degradation
"""

from __future__ import annotations

import re
import struct
import sys
import warnings
from pathlib import Path

import pytest

TOOLKIT_DIR = Path(__file__).resolve().parent.parent
if str(TOOLKIT_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLKIT_DIR))

from eval_metrics import evaluate_directory, normalize_part, summarize_parts
from export_tables import export_all_tables, fmt_latex_val, fmt_val, render_latex, render_markdown
from plot_figures import generate_all_figures

MOCK_DIR = TOOLKIT_DIR / "mock_eval_data"


def read_png_dpi(png_path: Path) -> tuple[float, float]:
    """Parse PNG pHYs chunk to verify 300 DPI metadata without external libraries."""
    data = png_path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"Invalid PNG header: {png_path}"
    pos = 8
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"pHYs" and len(chunk) == 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", chunk)
            if unit == 1:  # meters
                return ppu_x * 0.0254, ppu_y * 0.0254
    return 0.0, 0.0


def test_eval_metrics_full_mock_merge() -> None:
    report = evaluate_directory(input_dir=MOCK_DIR)
    assert report["MOCK_ONLY"] is True

    counts = report["summary"]["counts"]
    assert counts["total"] == 15
    assert counts["in_scope"] == 14
    assert counts["pass"] == 11
    assert counts["rollback"] == 3
    assert counts["out_of_scope"] == 1

    m = report["summary"]["metrics"]
    # 1. KR-ZW: 13/14 (R2M-015 has warning=1)
    assert m["m1_kr_zw"]["pass_count"] == 13
    assert m["m1_kr_zw"]["denominator"] == 14
    assert m["m1_kr_zw"]["rate_pct"] == pytest.approx(92.857143, rel=1e-3)

    # 3. SFR & UDP: R2M-005 has protected face drift -> 13/14 UDP zero drift
    assert m["m3_sfr_udp"]["udp_zero_drift_count"] == 13
    assert m["m3_sfr_udp"]["udp_denominator"] == 14
    assert m["m3_sfr_udp"]["silent_failure_count"] == 1

    # 5. ΔDFM: EDM & Setups & Cost (Mean + Median both present)
    assert m["m5_delta_dfm"]["edm_initial_count"] == 9
    assert m["m5_delta_dfm"]["edm_eliminated_count"] == 7
    assert m["m5_delta_dfm"]["setups_cut_total"] > 0
    assert m["m5_delta_dfm"]["cost_reduction_in_scope_mean_pct"] > 0
    assert m["m5_delta_dfm"]["cost_reduction_in_scope_median_pct"] > 0

    # 7. Efficiency & API cost
    assert m["m7_efficiency_cost"]["api_cost_usd_total"] > 0
    assert m["m7_efficiency_cost"]["total_tokens_sum"] > 0

    # Funnel & Ablations loaded
    assert len(report["funnel"]["stages"]) >= 5
    assert len(report["ablations"]) == 3


def test_plot_figures_300dpi_no_font_warnings(tmp_path: Path) -> None:
    report = evaluate_directory(input_dir=MOCK_DIR)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        outputs = generate_all_figures(report, tmp_path)

    font_warnings = [
        str(w.message) for w in caught
        if "glyph" in str(w.message).lower() or "font" in str(w.message).lower()
    ]
    assert not font_warnings, f"Unexpected font/glyph warnings: {font_warnings}"

    expected_stems = [
        "fig1_blind_funnel",
        "fig2_cost_setup_reduction",
        "fig3_ablation_matrix",
        "fig4_complexity_vs_outcome",
    ]
    assert len(outputs) == 8
    for stem in expected_stems:
        png = tmp_path / f"{stem}.png"
        pdf = tmp_path / f"{stem}.pdf"
        assert png.exists() and png.stat().st_size > 15_000, f"PNG missing or too small: {png}"
        assert pdf.exists() and pdf.stat().st_size > 5_000, f"PDF missing or too small: {pdf}"
        assert pdf.read_bytes()[:5] == b"%PDF-", f"Invalid PDF header: {pdf}"
        dpi_x, dpi_y = read_png_dpi(png)
        assert dpi_x == pytest.approx(300.0, abs=1.5), f"{png.name} DPI x={dpi_x} != 300"
        assert dpi_y == pytest.approx(300.0, abs=1.5), f"{png.name} DPI y={dpi_y} != 300"


def test_export_tables_booktabs_no_negative_zero(tmp_path: Path) -> None:
    # Explicit negative-zero edge cases
    assert fmt_val(-0.0, 2, "%") == "0.00%"
    assert fmt_val(-0.0001, 2, "%") == "0.00%"
    assert fmt_latex_val(-0.00001, 2, "%") == r"0.00\%"
    assert fmt_val(None, 2, "%") == "—"
    assert fmt_latex_val(float("nan"), 2, "%") == "---"

    report = evaluate_directory(input_dir=MOCK_DIR)
    md_path, tex_path = export_all_tables(report, tmp_path)

    md_text = md_path.read_text(encoding="utf-8")
    tex_text = tex_path.read_text(encoding="utf-8")

    # Zero negative-zero artifacts anywhere
    neg_zero_re = re.compile(r"-0\.0+(?:%|\\\%)?")
    assert not neg_zero_re.search(md_text), f"Negative zero found in Markdown:\n{md_text}"
    assert not neg_zero_re.search(tex_text), f"Negative zero found in LaTeX:\n{tex_text}"

    # Verify LaTeX booktabs structure
    assert r"\toprule" in tex_text
    assert r"\midrule" in tex_text
    assert r"\bottomrule" in tex_text
    assert tex_text.count(r"\begin{table}") == 3
    assert tex_text.count(r"\end{table}") == 3


def test_sparse_missing_fields_degradation(tmp_path: Path) -> None:
    sparse_parts = [
        normalize_part({"part_id": "sparse_01"}, "sparse_01"),
        normalize_part({"part_id": "sparse_02", "status": "PASS", "cost_reduction_pct": -0.00004}, "sparse_02"),
        normalize_part({}, "empty_03"),
    ]
    summary = summarize_parts(sparse_parts, label="Sparse Test")
    report = {
        "MOCK_ONLY": True,
        "summary": summary,
        "funnel": {"stages": [], "rejection_reasons": {}},
        "parts": sparse_parts,
        "ablations": [],
    }
    md_text = render_markdown(report)
    tex_text = render_latex(report)
    assert "—" in md_text
    assert "---" in tex_text
    assert "-0.00" not in md_text
    assert "-0.00" not in tex_text

    # Plotting sparse/empty fields must not crash
    outputs = generate_all_figures(report, tmp_path / "sparse_figs")
    assert len(outputs) == 8


def test_turning_scope_and_engineering_success(tmp_path):
    import json
    src = tmp_path / "combined_33_summary_v1_1.json"
    src.write_text(json.dumps(dict(total_pooled_parts=3,
        triage_funnel=dict(OUT_OF_SCOPE_LATHE=1, ELIGIBLE_CLEAN=1, ELIGIBLE_WITH_ALERTS=1),
        rows=[dict(part_id="stock", scope="OUT_OF_SCOPE_LATHE"),
              dict(part_id="plate", engineering_status="SUCCESS", render_warnings=["thin"])])))
    report = evaluate_directory(summary_paths=[src])
    assert report["summary"]["counts"]["pass"] == 1
    assert report["summary"]["counts"]["total"] == 1
    assert report["funnel"]["stages"][1]["count"] == 2
    assert report["summary"]["failure_attribution"]["Out-of-Scope Lathe"] == 1
    for render in (render_latex, render_markdown):
        assert "Excluded turning parts" in render(report)



def test_v1_1_real_report_non_empty_hard_assertions(tmp_path: Path) -> None:
    from plot_figures import validate_report_non_empty
    from export_tables import validate_exported_tables

    hub = TOOLKIT_DIR.parent
    v11_summary = hub / "benchmarks" / "results" / "v1_1_b5992cf.json"
    ablation_summary = hub / "benchmarks" / "results" / "ablation_summary.json"
    if not (v11_summary.is_file() and ablation_summary.is_file()):
        pytest.skip("Real v1.1 summary files not present")

    report = evaluate_directory(summary_paths=[v11_summary], ablation_paths=[ablation_summary])
    assert report["MOCK_ONLY"] is False
    validate_report_non_empty(report, strict_v1_1=True)

    stages = report["funnel"]["stages"]
    assert stages[0]["count"] == 33
    assert stages[1]["count"] == 30
    assert stages[2]["count"] == 23
    assert stages[3]["count"] == 23
    assert stages[4]["count"] == 7

    assert len(report["summary"]["by_family"]) == 4
    assert len(report["parts"]) == 23
    assert len(report["ablations"]) == 3
    nogates = [a for a in report["ablations"] if "no gate" in a["group_name"].lower()][0]
    assert nogates["metrics"]["m3_sfr_udp"]["sfr_pct"] == pytest.approx(20.0, abs=1e-6)

    outputs = generate_all_figures(report, tmp_path / "v1_1_figs")
    assert len(outputs) == 8
    md_path, tex_path = export_all_tables(report, tmp_path / "v1_1_figs")
    validate_exported_tables(
        report,
        md_path.read_text(encoding="utf-8"),
        tex_path.read_text(encoding="utf-8"),
        strict_v1_1=True,
    )
