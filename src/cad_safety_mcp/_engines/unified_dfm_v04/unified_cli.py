"""Offline STEP screening. All face indices follow OCCT traversal, starting at zero."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from .geometry import measure
from .mrr_estimator import MATERIALS, estimate_mrr
from .planning import plan, VISE, FIXTURE
from .pocket_fillet_detector import analyze_pocket_fillets
from .tool_library import LIBRARIES, load_library
from .undercut_detector import analyze_undercuts

# Only public example names may be copied into portable reports.
PUBLIC_NAMES = {
    "totemstep__Beam_10.STEP",
    "roba_v3_lp_cnc_case__left_case_two_stands_v07_NOT_FOR_MANUFACTURE_Lower_L_LOCAL.step",
    "voron_2__MIC6_Bed_V2_250.step",
}


def inspect_part_v04(step_path, tool_lib_path, material="AL6061_T6"):
    path = Path(step_path)
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    lib = load_library(tool_lib_path)
    rel_path = path.name if path.name in PUBLIC_NAMES else f"part_{digest[:16]}.step"
    # Preserve known catalog IDs. Never echo free text from custom libraries.
    if lib["library_name"] not in LIBRARIES or lib != load_library(lib["library_name"]):
        lib["library_name"] = "custom"
        for i, tool in enumerate(lib["tools"], 1):
            tool["tool_id"] = f"T{i:02d}"
    shape, dims, volume, solids, meshes, probes, planes = measure(data)
    under = analyze_undercuts(shape)
    pocket = analyze_pocket_fillets(shape)
    access, pair, ops = plan(meshes, probes, planes, lib, solids)
    blocked = access["3plus2"]["unreachable_face_indices"]
    jaws = pair["face_indices"] if pair else []
    tags = ["NORMAL"] * len(probes)
    risks = []

    def record(category, indices, severity, summary, recommendation):
        for i in indices:
            if tags[i] == "NORMAL":
                tags[i] = category
        if indices or category == "FIXTURE_REQUIRED":
            risks.append(dict(category=category, face_indices=indices, severity=severity,
                              summary=summary, recommendation=recommendation))

    record("UNDERCUT", under["undercut_face_indices"], "HIGH",
           "Occluded samples along +Z.", under["recommendation"])
    record("DEEP_FILLET", pocket["deep_fillet_face_indices"], "HIGH",
           "Deep internal radii limit cutter stiffness.",
           "Increase internal radii or review EDM for tight corners.")
    record("HOLDER_COLLISION", blocked, "HIGH",
           "No sampled tool assembly approach cleared these faces.",
           "Check a slimmer holder, longer reach or another orientation.")
    if jaws:
        record("VISE_CLAMP", jaws, "INFO", "Opposed jaw contact candidates.",
               "Check clamping force, jaw clearance and distortion.")
    if not pair or any(op["clamping_method"] != "VISE" for op in ops):
        record("FIXTURE_REQUIRED", [], "MEDIUM", "Some setups need separate workholding.",
               "Plan soft jaws or a dedicated fixture.")
    tilted = sum(op["is_tilted"] for op in ops)
    quote = estimate_mrr(dims, volume, under["total_area_mm2"], len(ops),
                         under["undercut_face_count"], pocket["deep_fillet_count"], tilted, material)
    return dict(rel_path=rel_path, sha256=digest, total_faces=len(tags), bbox_mm=dims,
                solid_count=solids, tool_library=lib["library_name"], accessibility=access,
                colliding_face_indices=blocked, vise_clamp_face_indices=jaws,
                clamp_status=VISE if pair else FIXTURE, operations=ops,
                setup_count=len(ops), tilted_setup_count=tilted,
                undercut=under, pocket_fillet=pocket, face_tags=tags, risks=risks, mrr_quote=quote,
                scope="Sampled tool clearance and candidate setups only. No fixture or toolpath proof.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", required=True, type=Path)
    parser.add_argument("--tool-library", required=True)
    parser.add_argument("--material", choices=MATERIALS, default=MATERIALS[0])
    parser.add_argument("--out-json", required=True, type=Path)
    args = parser.parse_args()
    if args.out_json.resolve() in (args.step.resolve(), Path(args.tool_library).resolve()):
        parser.error("output must differ from input")
    report = inspect_part_v04(args.step, args.tool_library, args.material)
    payload = json.dumps(report, sort_keys=True, indent=2, allow_nan=False)
    args.out_json.write_bytes((payload + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
