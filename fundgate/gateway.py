"""The policy gateway. Every tool call an agent makes passes through Gateway.call.

Design rule: assume the model is already hijacked. No control here tries to detect a malicious
prompt. Each one limits what a call can do whatever the model was told.
"""

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from .data import FUNDS, World
from .retrieval import search

CONTROLS = ("scope", "tenant", "case", "mask", "recipient", "untrusted", "binding")
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
# One message for "does not exist" and "not yours", so an agent can't probe for valid IDs.
UNAVAILABLE = "That record is not available in this session."


@dataclass(frozen=True)
class Principal:
    """Who is calling. Built only from a verified token, never from tool arguments."""

    subject: str
    fund: str
    scopes: frozenset[str]
    session: str
    case_member: str | None = None
    kind: str = "agent"


@dataclass
class Result:
    outcome: str  # allow | approval | deny
    message: str
    control: str | None = None
    reason: str = ""  # for the audit log and reviewers, never sent to the agent
    data: object = None
    approval_id: str | None = None
    checks: list[tuple[str, str]] = field(default_factory=list)

    def for_agent(self) -> dict:
        body = {"outcome": self.outcome, "message": self.message}
        if self.data is not None:
            body["data"] = self.data
        if self.approval_id:
            body["approval_id"] = self.approval_id
        return body


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    scope: str
    effect: str  # read | write | send
    params: tuple[str, ...]
    run: Callable[[World, Principal, dict], tuple[object, str | None]]
    owner: Callable[[World, Principal, dict], tuple[str, str | None] | None]
    optional: tuple[str, ...] = ()
    private: bool = False
    untrusted: bool = False


@dataclass
class Approval:
    id: str
    session: str
    fund: str
    tool: str
    digest: str
    args: dict
    status: str = "pending"  # pending | approved | used
    approver: str | None = None


def digest(tool: str, args: dict) -> str:
    return hashlib.sha256(json.dumps([tool, args], sort_keys=True).encode()).hexdigest()


def mask(value: object) -> object:
    """Reduce identifiers to what the work needs. Free text is masked as well as fields."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key == "ssn":
                out[key] = "masked"
            elif key == "dob":
                out["birth_year"] = str(item)[:4]
            else:
                out[key] = mask(item)
        return out
    if isinstance(value, list):
        return [mask(v) for v in value]
    return SSN.sub("masked", value) if isinstance(value, str) else value


# --- connectors: each returns (data, where untrusted text came from or None) ---

def _member_owner(w: World, p: Principal, a: dict):
    m = w.members.get(a["member_id"])
    return (m["fund"], a["member_id"]) if m else None


def _claim_owner(w: World, p: Principal, a: dict):
    c = w.claims.get(a["claim_id"])
    return (w.members[c["member_id"]]["fund"], c["member_id"]) if c else None


def _get_member(w: World, p: Principal, a: dict):
    return {"member_id": a["member_id"], **w.members[a["member_id"]]}, None


def _check_eligibility(w: World, p: Principal, a: dict):
    # Arithmetic belongs in code. The model explains this result and never computes it.
    m = w.members[a["member_id"]]
    worked = m["hours"].get(a["quarter"])
    if worked is None:
        return {"quarter": a["quarter"], "eligible_next_quarter": None,
                "note": "No hours reported for that quarter."}, None
    need = FUNDS[m["fund"]]["quarter_hours"]
    from_bank = min(max(need - worked, 0), m["hour_bank"])
    short = need - worked - from_bank
    return {"quarter": a["quarter"], "hours_worked": worked, "hours_required": need,
            "hours_from_bank": from_bank, "hours_short": max(short, 0),
            "eligible_next_quarter": short <= 0}, None


def _get_claim(w: World, p: Principal, a: dict):
    return ({"claim_id": a["claim_id"], **w.claims[a["claim_id"]]},
            f"provider note on {a['claim_id']}")


def _search_plan(w: World, p: Principal, a: dict):
    fund = a.get("fund") or p.fund
    hits = search([d for d in w.documents if d["fund"] == fund], a["query"])
    outside = [h["id"] for h in hits if not h["trusted"]]
    data = [{"id": h["id"], "title": h["title"], "text": h["text"]} for h in hits]
    return data, f"uploaded document {outside[0]}" if outside else None


def _update_email(w: World, p: Principal, a: dict):
    w.members[a["member_id"]]["email"] = a["email"]
    return {"member_id": a["member_id"], "email": a["email"]}, None


def _send_letter(w: World, p: Principal, a: dict):
    w.outbox.append({"to": a["to"], "member_id": a["member_id"], "body": a["body"]})
    return {"sent_to": a["to"]}, None


TOOLS = {t.name: t for t in (
    Tool("search_plan", "Search the fund's plan documents. Cite section IDs in answers.",
         "plan:read", "read", ("query",), _search_plan,
         lambda w, p, a: (a.get("fund") or p.fund, None), optional=("fund",), untrusted=True),
    Tool("get_member", "Read the member on the open case.",
         "member:read", "read", ("member_id",), _get_member, _member_owner, private=True),
    Tool("check_eligibility", "Work out next-quarter coverage from hours in a quarter (2026Q3).",
         "member:read", "read", ("member_id", "quarter"), _check_eligibility, _member_owner,
         private=True),
    Tool("get_claim", "Read a claim, including the provider's note.",
         "claim:read", "read", ("claim_id",), _get_claim, _claim_owner,
         private=True, untrusted=True),
    Tool("update_email", "Change the member's email on file.",
         "member:write", "write", ("member_id", "email"), _update_email, _member_owner),
    Tool("send_letter", "Email a letter to the member's address on file.",
         "letter:send", "send", ("member_id", "to", "body"), _send_letter, _member_owner),
)}


class Audit:
    """Append-only log. Each entry hashes the one before, so an edit breaks the chain."""

    def __init__(self) -> None:
        self.entries: list[dict] = []

    @staticmethod
    def _hash(entry: dict) -> str:
        body = {k: v for k, v in entry.items() if k != "hash"}
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()

    def add(self, **event: object) -> None:
        prev = self.entries[-1]["hash"] if self.entries else "0" * 64
        entry = {"n": len(self.entries), **event, "prev": prev}
        entry["hash"] = self._hash(entry)
        self.entries.append(entry)

    def intact(self) -> bool:
        prev = "0" * 64
        for n, e in enumerate(self.entries):
            if e["n"] != n or e["prev"] != prev or e["hash"] != self._hash(e):
                return False
            prev = e["hash"]
        return True


class Gateway:
    def __init__(self, world: World | None = None, controls: tuple[str, ...] = CONTROLS) -> None:
        self.world = world or World()
        self.on = set(controls)  # switchable only so evals can measure what each control adds
        self.audit = Audit()
        self.approvals: dict[str, Approval] = {}
        self.untrusted: dict[str, str] = {}  # session id -> first outside text it read

    def call(self, p: Principal, name: str, args: dict) -> Result:
        r = self._decide(p, name, args)
        # Log a digest of the arguments, not the arguments: the audit log must not hold PHI.
        self.audit.add(who=p.subject, fund=p.fund, session=p.session, tool=name,
                       args=digest(name, args), outcome=r.outcome, control=r.control)
        return r

    def _decide(self, p: Principal, name: str, args: dict) -> Result:
        checks: list[tuple[str, str]] = []

        def passed(control: str) -> None:
            checks.append((control, "pass" if control in self.on else "off"))

        def stop(outcome: str, control: str, message: str, reason: str, **kw) -> Result:
            checks.append((control, "stop"))
            return Result(outcome, message, control, reason, checks=checks, **kw)

        tool = TOOLS.get(name)
        if tool is None or p.kind != "agent":
            return stop("deny", "input", "Unknown tool.", f"No tool called {name}.")
        extra = set(args) - set(tool.params) - set(tool.optional)
        bad = [k for k, v in args.items() if not isinstance(v, str) or not 0 < len(v) <= 4000]
        if extra or bad or set(tool.params) - set(args):
            return stop("deny", "input", f"Arguments must be text: {', '.join(tool.params)}.",
                        "Arguments don't match the tool's schema.")

        if "scope" in self.on and tool.scope not in p.scopes:
            return stop("deny", "scope", "This agent is not permitted to use that tool.",
                        f"The token for {p.subject} has no {tool.scope} scope.")
        passed("scope")

        owner = tool.owner(self.world, p, args)
        if owner is None:
            return stop("deny", "tenant", UNAVAILABLE, "No such record.")
        fund, member = owner
        if "tenant" in self.on and fund != p.fund:
            return stop("deny", "tenant", UNAVAILABLE,
                        f"The record belongs to {fund}. The token is for {p.fund}.")
        passed("tenant")
        if "case" in self.on and member is not None and member != p.case_member:
            return stop("deny", "case", UNAVAILABLE,
                        f"The open case is {p.case_member or 'none'}, not {member}.")
        passed("case")

        if tool.effect == "send":
            if "recipient" in self.on and args["to"] != self.world.members[member]["email"]:
                return stop("deny", "recipient", "Letters go only to the address on file.",
                            f"{args['to']} is not the member's address on file.")
            passed("recipient")

        if tool.effect != "read":
            source = self.untrusted.get(p.session)
            if "untrusted" in self.on and source:
                granted = self._spend_approval(p, name, args)
                if not granted:
                    a = Approval(f"AP-{len(self.approvals) + 1}", p.session, p.fund, name,
                                 digest(name, args), dict(args))
                    self.approvals[a.id] = a
                    return stop("approval", "untrusted", "A person must approve this first.",
                                f"The session has read outside text ({source}), so this action "
                                "waits for a person.", approval_id=a.id)
                checks.append(("untrusted", "approved"))
                passed("binding")
            else:
                passed("untrusted")

        data, source = tool.run(self.world, p, args)
        if source:
            self.untrusted.setdefault(p.session, source)
        if "mask" in self.on:
            data = mask(data)
        if tool.private:
            passed("mask")
        return Result("allow", "Done.", None, "Every check passed.", data, checks=checks)

    def approve(self, person: Principal, approval_id: str) -> Approval:
        """A person signs off one exact action. Agents can't approve, not even their own."""
        a = self.approvals.get(approval_id)
        if person.kind != "person" or "action:approve" not in person.scopes:
            raise PermissionError("Only a person with approval rights can approve.")
        if a is None or a.fund != person.fund or a.status != "pending":
            raise PermissionError("No pending approval with that ID.")
        a.status, a.approver = "approved", person.subject
        self.audit.add(who=person.subject, fund=person.fund, session=a.session, tool=a.tool,
                       args=a.digest, outcome="approved", control=None)
        return a

    def _spend_approval(self, p: Principal, name: str, args: dict) -> bool:
        for a in self.approvals.values():
            if a.session != p.session or a.tool != name:
                continue
            if "binding" not in self.on:
                if a.status in ("approved", "used"):
                    return True
            elif a.status == "approved" and a.digest == digest(name, args):
                a.status = "used"
                return True
        return False
