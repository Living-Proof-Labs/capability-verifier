# SPDX-License-Identifier: Apache-2.0
"""Aggregate declared evaluator verdicts, never observations or scenario criteria."""

from __future__ import annotations

from .evaluators import Record, Refusal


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
        rows.append({"result_id": trial, "status": status})
    statuses = [row["status"] for row in rows]
    grade = (
        "FAIL"
        if "FAIL" in statuses
        else "INSUFFICIENT_EVIDENCE"
        if any(s != "PASS" for s in statuses)
        else "PASS"
    )
    return {"decisions": rows, "grade": grade, "evaluators": [r.evaluator_id for r in graders]}
