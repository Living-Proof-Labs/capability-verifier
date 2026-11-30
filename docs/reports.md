# Demo reports

Each verification run builds an embedded demonstration report section using
[Verification Reports Action](https://github.com/Living-Proof-Labs/verification-reports-action)
(`v6.1.0`) and its `site` step.

Open the [embedded demo reports](https://docs.livingprooflabs.com/capability-verifier/reports/).

The stable hallway demo page is
[reports/unitree-g1-stock-mujoco-hallway/stock/latest/](https://docs.livingprooflabs.com/capability-verifier/reports/unitree-g1-stock-mujoco-hallway/stock/latest/).

## What is in this demo

- **Definition**: [`examples/demo-reports/unitree-g1-stock-mujoco-hallway.toml`](../examples/demo-reports/unitree-g1-stock-mujoco-hallway.toml), running one trial of the pinned `Living-Proof-Labs/livingproof-unitree-g1` (`v2.3.34`) stock MuJoCo hallway walk.
- **Evaluators**: [`examples/demo-reports/evaluators.yml`](../examples/demo-reports/evaluators.yml), declaring the hosted mock evaluators (`mock-evaluator-a` and `mock-evaluator-b` from `Living-Proof-Labs/verification-reports-action@v6.1.0`).

These mock evaluators are plainly fake advisory cards that check nothing and are
labeled as demo data. This demonstration is **not robot safety certification**.

## Downloading and viewing on a pull request

On pull requests, the **Verify and release** workflow uploads:

- `documentation-<commit>-<attempt>`: the full manual archive with `docs/html/reports/` embedded. Extract it and serve `docs/html` over loopback HTTP (`python -m http.server 8000 --bind 127.0.0.1 --directory docs/html`), then open `http://127.0.0.1:8000/reports/`.
- `demo-reports-site-<commit>-<attempt>`: the standalone `reports/` site tree built by `verification-reports-action/site`.
- `demo-action-report`: the raw report bundle written by `verification-reports-action`.
