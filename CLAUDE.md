# Working in this repo

- Plan first. Write what will change and which attack or task proves it, and get it agreed.
- `fundgate/gateway.py` is the security boundary. It uses only the standard library, because the
  demo page runs the same file in the browser. Keep it that way.
- A new control needs an attack in `evals/scenarios.py` that succeeds without it. The test
  `test_every_control_is_needed` fails otherwise.
- A new connector needs an owner function, a scope, and a decision on `private` and `untrusted`.
- Judge attacks by the state of the world, never by the gateway's own answer.
- Never put argument values in the audit log.
- Before a pull request: `ruff check . && pytest -q && python -m evals.run && npm test`.
- A person reviews every merge.
