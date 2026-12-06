# SPDX-License-Identifier: Apache-2.0
"""Aggregate declared evaluator verdicts, never observations or scenario criteria."""

from __future__ import annotations

import re

from .evaluators import Record, Refusal

# The policy the bundle names, and whether it makes every step verdict mandatory. A second policy
# has to say so here before any assessment can be written for it.
POLICY = {"id": "declared-all-required", "version": "1.0.0"}
_MANDATORY = {"declared-all-required": True}
# Bundle 1.1.0 accepts only X.Y.Z as an assessment version. An evaluator declared at a commit
# reports a prerelease, so the bundle gets this placeholder, as the producer's own unreleased
# build does, and the real version goes in the assessment's provenance.
PLACEHOLDER_VERSION = "0.0.0"
_RELEASED_VERSION = re.compile(r"\d+\.\d+\.\d+")

# The evaluator contract names how an evaluator runs ("agentic"); the assessment calls the same
# idea an assessor type ("agent"). A step verdict that is not a robot PASS or FAIL cannot be
# told apart from missing evidence, so it is INSUFFICIENT_EVIDENCE.
_ASSESSOR_TYPE = {"deterministic": "deterministic", "agentic": "agent"}
_STEP_STATUS = {
    "PASS": "PASS",
    "FAIL": "FAIL",
    "INCONCLUSIVE": "INSUFFICIENT_EVIDENCE",
    "NOT_EVALUATED": "INSUFFICIENT_EVIDENCE",
}


def aggregate(
    trials: dict[str, tuple[str, str]], manifest_sha256: str, records: list[Record]
) -> dict:
    """The result contract's step verdicts are the only robot judgments.

    Refusal is operational, not a robot FAIL. Unknown/not-evaluated verdicts cannot
    become PASS. Non-grading declarations are retained but contribute no grade.
    """
    failed = [r.evaluator_id for r in records if r.outcome != "result"]
    if failed:
        raise Refusal("declared evaluators produced no usable result: " + ", ".join(failed))
    graders = [r for r in records if r.grading == "robot"]
    if not graders:
        return {"decisions": [], "evaluators": []}
    if not trials:
        raise Refusal("a declared grader has no recorded trials to assess")
    decisions = {trial: [] for trial in trials}
    assessments = {trial: [] for trial in trials}
    for record in graders:
        seen = set()
        for document in record.documents or ([record.document] if record.document else []):
            payload = document.get("scenario", {})
            trial = payload.get("trial_id")
            if trial in seen:
                raise Refusal("grading result claims a trial twice")
            if trial not in trials:
                raise Refusal("grading result names an unexpected trial")
            inputs = document.get("inputs", [])
            for role, (uri, digest) in (
                ("observation", trials[trial]),
                ("manifest", ("manifest.json", manifest_sha256)),
            ):
                matches = [item for item in inputs if item.get("role") == role]
                if (
                    len(matches) != 1
                    or matches[0].get("sha256") != digest
                    or matches[0].get("uri") != uri
                ):
                    raise Refusal(f"grading result does not bind this {role}")
            steps = payload.get("steps")
            if not isinstance(steps, list) or not steps:
                raise Refusal("grading result has no step verdicts")
            names = [step.get("id") for step in steps]
            if len(set(names)) != len(names):
                raise Refusal("grading result has duplicate step identities")
            verdicts = [step.get("verdict") for step in steps]
            if any(v not in {"PASS", "FAIL", "INCONCLUSIVE", "NOT_EVALUATED"} for v in verdicts):
                raise Refusal("grading result has an unknown verdict")
            decisions[trial].extend(verdicts)
            assessments[trial].extend(_step_assessments(record, document, trial, steps))
            seen.add(trial)
        if seen != set(trials):
            raise Refusal(f"declared grader {record.evaluator_id} omitted expected trials")
    rows = []
    for trial, verdicts in decisions.items():
        status = (
            "FAIL"
            if "FAIL" in verdicts
            else "INSUFFICIENT_EVIDENCE"
            if any(v != "PASS" for v in verdicts)
            else "PASS"
        )
        kinds = {item["kind"] for item in assessments[trial]}
        rows.append(
            {
                "result_id": trial,
                "status": status,
                "assessor_types": sorted(kinds),
                "assessments": assessments[trial],
            }
        )
    statuses = [row["status"] for row in rows]
    grade = (
        "FAIL"
        if "FAIL" in statuses
        else "INSUFFICIENT_EVIDENCE"
        if any(s != "PASS" for s in statuses)
        else "PASS"
    )
    return {"decisions": rows, "grade": grade, "evaluators": [r.evaluator_id for r in graders]}


def _step_assessments(record: Record, document: dict, trial: str, steps: list) -> list[dict]:
    """One assessment per step verdict, in the bundle 1.1.0 shape.

    The evaluator's identity, version and execution come from the result's own ``evaluator``
    object, which the evaluator-result schema requires. Nothing is looked up by name.
    """
    evaluator = document.get("evaluator")
    if not isinstance(evaluator, dict):
        raise Refusal("grading result names no evaluator")
    kind = _ASSESSOR_TYPE.get(evaluator.get("execution"))
    if kind is None or not evaluator.get("id") or not evaluator.get("version"):
        raise Refusal("grading result's evaluator has no usable id, version and execution")
    mandatory = _MANDATORY.get(POLICY["id"])
    if mandatory is None:
        raise Refusal(f"policy {POLICY['id']} does not say whether a step is mandatory")
    version = str(evaluator["version"])
    released = _RELEASED_VERSION.fullmatch(version) is not None
    items = []
    for step in steps:
        if not isinstance(step.get("summary"), str) or not step["summary"]:
            raise Refusal("grading result has a step without a summary")
        status = _STEP_STATUS.get(step["verdict"])
        if status is None:
            raise Refusal(f"grading result has a step verdict {step['verdict']!r} with no status")
        provenance = {
            "step": step["id"],
            "line": record.line,
            "commit": record.commit,
            "descriptor_sha256": record.descriptor_sha256,
        }
        if not released:
            provenance["evaluator_version"] = version
            provenance["note"] = (
                f"Unreleased evaluator {version} at {record.commit}; "
                f"{PLACEHOLDER_VERSION} is a placeholder"
            )
        items.append(
            {
                "id": f"{trial}/{step['id']}",
                "evaluator": evaluator["id"],
                "kind": kind,
                "version": version if released else PLACEHOLDER_VERSION,
                "status": status,
                "rationale": step["summary"],
                "mandatory": mandatory,
                "evidence_ids": [trial],
                "provenance": provenance,
            }
        )
    return items
