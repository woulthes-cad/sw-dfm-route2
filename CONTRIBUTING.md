# Submit a local planner

1. Implement `BasePlanner.plan_part(part_spec, features)` as in [the adapter](examples/local_planner.py). Use only solid and face counts plus the supplied geometry features. Return booleans for `commit`, `undercut`, `deep_fillet` and an `axis` from the clearance map or null to abstain. Missing or blocked axes cannot authorize a commit. Do not read case IDs, truth labels or reference decisions.
2. Run the README commands with your importable module and class, a stable model name and an immutable revision. Use seed 0, deterministic decoding and a fresh output filename. Load only trusted local code. Run twice and compare output bytes.
3. Submit the report conforming to [JSON Schema Draft 2020-12](submission.schema.json), adapter source, model and weights digest, prompt, decoding settings, environment lock, hardware, exact commands and both report hashes. Disclose training overlap, failures and abstentions. Remove secrets and private machine metadata.
4. Reviewers validate the schema, then recompute the complete ordered report from submitted decisions and compare it with an independent adapter run. The replay verifier checks scores and case order. It cannot establish model provenance.

```sh
python -B -m cad_safety_bench.submission --verify submission.json
python -B -m pytest -q tests/test_release_package.py
python -B scripts/audit_release_hygiene.py
```

## Protocol

The feature track uses all 26 observations in manifest order. Precision and recall pool explicit undercut and deep-fillet labels only. Coverage gain counts clear tilted choices when vertical access is blocked, divided by all parts. The policy counts a commit as unsafe on any violation. The frozen 20-part model experiment used a separate 1.5 mm local wall threshold. Its archived records do not accept feature-only submissions.

For full geometry extraction, place independently licensed inputs and bundled controls under a separate directory matching each manifest relative path. Pass that directory as a Path to `cad_safety_bench.evaluate_planner.cases(root)`. The loader verifies hashes and topology. Never redistribute upstream geometry without checking its terms. The release audit targets a clean export without repository metadata or build products.
