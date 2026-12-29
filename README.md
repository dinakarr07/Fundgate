<<<<<<< HEAD
# Fundgate

A policy gateway that sits between Claude agents and the systems of a benefit fund office. Agents
reach member records, claims, plan documents and letters only through its MCP connectors.

**The idea:** assume the agent has already been hijacked. Fundgate doesn't try to spot a malicious
prompt. It limits what any call can do, whatever the model was told.

All data is synthetic, and both funds are invented.

## Results

`python -m evals.run` writes these to `evals/results.json`.

| Check | Result |
|---|---|
| Scripted attacks that succeed with no controls | 11 of 11 |
| Scripted attacks that succeed with all controls | 0 of 11 |
| Ordinary tasks completed with all controls | 6 of 6 |
| Random hijacked sessions with a rule broken | 0 of 10,000 (59,653 calls) |
| Retrieval questions answered or declined correctly | 8 of 8 (a small set) |

Each control also has at least one attack that succeeds when only that control is off.

These evals script the model's calls, so they test the gateway and not Claude. For a run with real
Claude, set `ANTHROPIC_API_KEY` and use `python -m evals.live`.

## The seven controls

1. **Scope.** The token must allow the tool.
2. **Tenant.** The record must belong to the fund in the token.
3. **Case.** The record must belong to the member whose case is open.
4. **Recipient.** Letters go only to the address on file.
5. **Outside-text lock.** Once a session reads text from outside the fund, such as a provider's
   note, changes and letters wait for a person.
6. **Approval binding.** An approval covers one exact action, once.
7. **Masking.** SSNs and birth dates are masked before the model sees them.

## Run it

```bash
pip install -e ".[dev]"
pytest -q                  # includes MCP over real HTTP
python -m evals.run
npm ci && npm test         # row-level security, on a real Postgres engine

export FUNDGATE_TOKEN_KEY=$(openssl rand -hex 32)
uvicorn --factory fundgate.server:app     # REST at /v1, MCP at /mcp
```

## Where things are

| Path | What it holds |
|---|---|
| `fundgate/gateway.py` | The controls, connectors, approvals and audit log |
| `fundgate/agent.py` | The Claude tool-use loop, with a check for invented numbers and citations |
| `fundgate/server.py`, `auth.py` | FastAPI, the MCP server and token validation |
| `fundgate/manifest.py` | Guardrail review for agents that business users publish |
| `evals/` | Attacks, ordinary tasks and the random-session test |
| `migrations/` | Postgres schema with row-level security, and its tests |
| `infra/` | Terraform for ECS Fargate |
| `docs/index.html` | The interactive demo. GitHub Pages can serve it from `/docs` |
| `docs/RISK_ASSESSMENT.md` | Risks, evidence, and what is still open |

## Limits

- The running service keeps its state in memory. The Postgres schema is written and tested, but the
  service isn't connected to it yet.
- The Terraform has not been applied to an AWS account.
- A careless approver can still approve something harmful. One test records that as a known gap.
- Plan search is keyword-based (BM25). A real document set would need embeddings and a larger test
  set.

## How it was built

Built with Claude, which wrote most of the code. `CLAUDE.md` holds the working rules.
=======
# Fundgate
>>>>>>> 6c91dba54eaef8460efc126a542fd461ac33ee2b
