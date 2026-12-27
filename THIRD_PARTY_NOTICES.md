# Third-Party Notices & CAD Asset Compliance

## 1. Non-Redistribution Policy for Third-Party `.SLDPRT` Files

This repository contains **zero third-party `.SLDPRT` binary CAD models**. All original source code, offline unit tests, evaluation scripts, dashboard HTML, and benchmark manifests in this package are released under the **MIT License** (see [`LICENSE`](LICENSE)).

To ensure full compliance with upstream open-source hardware and copyleft licenses (including `GPL-3.0`, `CERN-OHL-S-2.0`, and public repositories without an explicit SPDX identifier), we **do not redistribute** external CAD files. Instead, `benchmarks/manifests/` provides exact upstream repository URLs, raw file URLs, SPDX license tags, and SHA-256 checksums so researchers can download and verify the identical `.SLDPRT` parts directly from their original authors.

## 2. 33-Part External Blind-Test Pool License Breakdown

Full per-part provenance is recorded in [`benchmarks/manifests/blind_pool_33_manifest.json`](benchmarks/manifests/blind_pool_33_manifest.json).

| SPDX License | Count | Redistribution Policy in This Repo |
|---|---:|---|
| `MIT` | 10 | Manifest URL + SHA-256 only (no `.SLDPRT` bundled) |
| `CERN-OHL-P-2.0` | 7 | Manifest URL + SHA-256 only (no `.SLDPRT` bundled) |
| `GPL-3.0` | 6 | **Copyleft — strictly excluded from redistribution** (Manifest URL + SHA-256 only) |
| `CC-BY-4.0` | 4 | Manifest URL + SHA-256 only (no `.SLDPRT` bundled; 4 unseen parts from `bhowiebkr/PrintNC_Solidworks`) |
| `Apache-2.0` | 3 | Manifest URL + SHA-256 only (no `.SLDPRT` bundled) |
| `BSD-2-Clause` | 2 | Manifest URL + SHA-256 only (no `.SLDPRT` bundled) |
| `CERN-OHL-S-2.0` | 1 | **Strong Copyleft — strictly excluded from redistribution** (`B2_14_pgeki1_box`, Manifest URL + SHA-256 only) |
| **Total** | **33** | **0 third-party `.SLDPRT` files distributed** |

## 3. 5-Part Development Benchmark Provenance

Recorded in [`benchmarks/manifests/benchmark_5_manifest.json`](benchmarks/manifests/benchmark_5_manifest.json):
- `P4_servo_bearing_housing`, `P5_ribbed_servo_bracket`: Project-authored benchmark geometries.
- `printnc_z_motor_mount`: `bhowiebkr/PrintNC_Solidworks` (`CC-BY-4.0`, manifest + SHA-256 only).
- `P6_reducer_base` (`147y111/SolidWorks-Modeling-Portfolio`), `gearbox_housing` (`zyadkhalafamen/shaft-mounted-gearbox-solidworks`): Public GitHub repositories without an SPDX license file — strictly excluded from binary redistribution; referenced by upstream URL and SHA-256 only.
