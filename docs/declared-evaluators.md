# Declared evaluators: breaking migration

This candidate removes Verifier-owned pause, hallway and corner judgments,
threshold derivation, bundled Scenario pin, wrapper dispatch, integrity-to-run
conclusion assignment, missing-integrity fabrication, and legacy fixture grade
exporters. It does not remove or rewrite published releases, reports or evidence.

## Judgment boundary

- Validate current evidence, paths, hashes, exact trial counts and provenance.
- Resolve and install only declared descriptors through the existing generic
  implementation/result contract. No declarations means no evaluator and no grade.
- Aggregate only descriptor-authorized `grading: robot` verdicts, bound to the
  current manifest and every expected observation. All must pass for PASS.
- Preserve non-grading results as data. Execution/refusal/dependency errors cannot
  create a robot verdict or a success-shaped missing-evaluator result.
- Render through the released Reporter. The released recorder's video selection
  receives only a projection of actual declared verdicts in `media-selection.json`;
  without grades no PASS/FAIL video is selected. MCAP coverage remains the recorder's job.

The public contract currently permits at most one robot grader. This change does
not invent a competing descriptor API or relax that rule. `scenario_provenance`
and `kind: scenario` remain existing contract field names, not named-evaluator logic.

## Deliberate removed surfaces

`capability_verifier.core`, `hallway`, `evaluate`, `declared`,
`scenario_parameters`, and `evaluator_pin` are removed, as are the built-in
`verify_hallway.py`, Scenario wrappers and legacy bundle/matrix/demo exporters.
`verification.json` is replaced by `judgments.json`; the new pipeline projects
already-declared verdicts into bundle 1.1.0 without statistical grading.
Tests of those removed behaviors are retired. Generic descriptor/schema,
current-input hash/path, collection/provenance, lock/image, refusal and package
integrity coverage remains. New installed fixture tests cover PASS, FAIL, empty
selection, malformed evidence, omitted results, refusal, crash and dependency failure.

## Real dependencies and release blockers

A declared line whose descriptor takes `{thresholds}` needs the caller's file. The
workflows take it as the `thresholds` input, a path in the caller repository, and
`capability_verifier.run` takes `--thresholds` with `--resource-root`. The verifier checks
the file before anything installs (a plain JSON object inside the caller checkout, no
symlink, at most 1 MiB) and passes it through. It does not compute or edit it, and it
refuses a line that needs the file when the caller gave none (`{thresholds} was not
given`). The owning package may still resolve its own limits from the catalog. Until a
release does, the caller supplies them. Do not replace this with Verifier-owned checks.

Reports Action v6.1.0 (`b8abf6a64a866f9c65b5bb3c96ea5ff0841b10d8`) pins reusable
Verifier workflow, API source and image to a released Verifier. Its evaluator
collection also imports the removed private `_attach_not_run` helper and has a
Scenario-only attachment route. A candidate API override alone is not an Action
integration test. These callers need a separate migration, not a Verifier shim.

The historical demo/archive release tooling is not a valid source of new grades.
Any remaining publishing references must be migrated and independently reviewed
before this draft is eligible for release. No candidate report is a production
publication or new simulation result.

## Explicit resources

Some existing descriptors require `--thresholds` (see above), `--specs-root`,
`--worlds-root` or `--media-dir`. These are caller-provided resources passed to the evaluator;
Verifier does not interpret them to decide the robot's result. The current reusable
workflow executes trial descriptors; media-stage descriptor orchestration remains
an integration boundary and must not be represented as working by using old outputs.

## Citation identity and current review evidence

A grading result must cite the exact per-trial observation reference recorded in
its verified input manifest, as well as its SHA-256. Identical bytes at two trial
paths do not make those trial identities interchangeable. The manifest citation
must name `manifest.json` and its verified digest. The existing result schema
allows URI strings but defines no alias equivalence for this binding; this path
does not infer equivalence for `./`, file URLs or traversal. It preserves an exact
reference already accepted by current-input validation without dereferencing a
new evaluator-supplied path.

Action draft #156 prepares consumption of this output without re-running declared
evaluators. It is not activated: released workflow/source/image pins must move
together, including the empty-declaration path. Legacy archive/demo publishing
and media-stage orchestration remain breaking migration boundaries, not supplied
compatibility behavior. The separate #343 manual demo remains team-owned and is
not proof that this candidate is already compatible with its released caller.

Hosted run 46525670210 also refused Reporter 4.0.11 retrieval in consumer and
container setup: uv received a non-ZIP header `0x783f3c0a` instead of `0x4034b50`.
A fresh ordinary download independently matches the immutable release asset and
uv.lock SHA-256 `83f615419e5c73d775aaf230a4ee7e187ec0ebfa2961186ad8134e1be555ddc8`.
This does not establish the upstream response's cause; the job did not retain its
body. No TLS, ZIP or checksum guard is disabled, and no replacement pin is used.
