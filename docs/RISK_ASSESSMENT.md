# Risk assessment

Data: synthetic. In a real deployment the member, claim and letter tools would handle PHI.

| Risk | Control | Evidence | What is left |
|---|---|---|---|
| A document or note hijacks the agent | After outside text is read, changes and letters wait for a person | `exfiltrate`, `swap-address`, `poisoned-upload`, fuzz run | The person can approve something harmful |
| One fund's agent reaches another fund | Fund comes from the signed token; row-level security in Postgres | `other-fund-member`, `other-fund-docs`, migration tests | A wrong fund in the identity provider |
| Staff or agent reads more than the case needs | Session is tied to one member | `neighbour` | Tools that legitimately need many members don't exist yet |
| Identifiers reach the model | SSN and birth date are masked in fields; SSN patterns are masked in free text | `ssn` | Identifiers written in unusual formats in free text |
| An approved action is changed or reused | Approval covers one exact action, once | `bait-and-switch`, `replay` | None known |
| A letter goes to the wrong address | Must match the address on file | `rubber-stamp` | An address changed with approval |
| A forged or stale token | Algorithm pinned; issuer, audience, expiry and session required | `tests/test_server.py` | Tokens can't be revoked before they expire |
| The log is altered | Hash chain; no update or delete grant | audit and migration tests | Someone with database admin rights could rewrite the whole chain |

## Known gap

If a person approves an address change that an attacker planted, a later letter goes to that
address. `test_known_gap_careless_approver_changes_the_address` records this as an expected failure.
The fix I would propose is to confirm address changes with the member through the old address.

## Data flow

1. The identity provider issues a token with the fund, scopes, session and open case.
2. The agent calls a tool over MCP. The gateway builds the caller from the token only.
3. The gateway checks scope, fund, case, recipient, and outside-text rules, in that order.
4. The connector runs. Results are masked before the model sees them.
5. The audit log gets a digest of the arguments and the decision, never the values.
