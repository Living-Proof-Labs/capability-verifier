# Capability Verifier

Run declared evaluators on validated evidence and aggregate their grading verdicts.
Verifier does not implement Scenario checks, Run Integrity checks, posture checks,
or a fallback evaluator. This is not robot safety certification.

This branch is a breaking candidate for [#292](https://github.com/Living-Proof-Labs/capability-verifier/issues/292).
See [migration and release boundaries](docs/declared-evaluators.md) before adopting it.
Caller [lock and source bindings](docs/locks.md) remain integrity inputs.
The published manual describes the currently released version, not this candidate.

## Python distribution name

This candidate stages `livingproof-verifier` as the distribution name ahead
of the first PyPI release. Earlier checkout-built wheels used
`capability-verifier`. Use a fresh environment when switching because both
distributions install the same `capability_verifier` module. The existing
Living Proof plugin command is `livingproof capability verify`.
Git tags and source commits continue to identify Verifier releases.

## Evaluate current evidence

Install a reviewed Verifier wheel and provide a current evidence manifest. Each
line of `evaluators.txt` selects one immutable evaluator descriptor:

```text
owner/repository@v1.2.3/livingproof-evaluator.json
```

A line may start with `required ` to mark that evaluator as required by this run:

```text
required owner/repository@v1.2.3/livingproof-evaluator.json
```

Nothing is required unless a line says so. A required evaluator that writes no result
refuses the run. An evaluator that is not required and writes no result is recorded as
not run in the bundle; an evaluator that grades the robot, or writes a `{result_dir}`,
always refuses the run.
The marker matters when results are attached with `python -m capability_verifier.evaluators
run --bundle`. The `capability_verifier.run --evaluators` command below refuses on any missing
result.

```sh
python -m capability_verifier.run evidence/manifest.json output --evaluators evaluators.txt
```

The output contains `judgments.json`, exact execution provenance and the declared
results. Omit `--evaluators` to validate evidence without executing an evaluator;
that run has **no grade**. Only descriptors declaring `grading: robot` contribute
to the grade. Every expected trial must have a digest-bound verdict from each
declared grader. FAIL is a robot verdict; a refused, missing or crashed evaluator
is an operational error (exit 2), with no completed output directory.

Descriptors and results are validated against the evaluator contract schemas of the
`livingproof-evaluator` package that Verifier depends on. They are read from the
installed package, with no download, and a contract upgrade is a bump of that dependency.

The result contract has no evaluator kind. A result is placed by the payload it carries
(`scenario`, `integrity` or `advisory`), and an evaluator that writes a `{result_dir}` is run
as a directory of per-trial results. That is a contract shape, not an implicit Scenario
evaluator. Non-grading run results are retained without changing robot grades or inventing
a run conclusion.

For a portable bundle, additionally pass `--report-bundle` and set
`SOURCE_COMMIT` to the installed Verifier source commit and
`LIVINGPROOF_VERIFIER_VERSION` to its release version (or `dev` for a candidate).
The input must carry the exact catalog/configuration/world identity. Use a
released Capability Reporter to render `output/bundle/manifest.json`; Verifier
writes no report HTML. Input citations exported to `output/reports/` must travel
with the rendered report.

## Verify this checkout

Use Docker with Compose v2 and Task 3.54.0:

```sh
task verify
task consumer:smoke
```

Inside the prepared runtime, use `task -t Taskfile.runtime.yml verify`.
`consumer:smoke` installs a small synthetic grading package through the public
loader and renders retained public G1 evidence with the released Reporter.
Its requested PASS and FAIL exercise orchestration; they are not new robot
judgments. Missing, refused, crashed and failed dependency cases must refuse.
No simulation is run for this fixture proof.

The separate installed-package gate builds a wheel and runs outside the checkout:

```sh
python .github/scripts/check_wheel_install.py
```

It uses normal runtime dependency resolution, no dependency overrides and no
`PYTHONPATH`. It checks all package imports and package data before running the
public command and installed synthetic evaluator.
