"""Guardrail review for agents that business users publish."""

from .gateway import TOOLS


def review(manifest: dict) -> list[dict]:
    """Return findings. Any finding with level "block" stops the agent from being published."""
    found: list[dict] = []

    def add(level: str, rule: str, text: str) -> None:
        found.append({"level": level, "rule": rule, "text": text})

    names = manifest.get("tools", [])
    tools = [TOOLS[n] for n in names if n in TOOLS]
    for n in names:
        if n not in TOOLS:
            add("block", "known-tools", f"{n} is not a connector on this platform.")
    if not tools:
        add("block", "known-tools", "The agent has no tools, so it can't look anything up.")
    if not manifest.get("owner"):
        add("block", "owner", "Name a person who owns this agent and answers for it.")
    if len(manifest.get("purpose", "").split()) < 6:
        add("block", "purpose", "Say in a sentence what the agent is for.")

    private = [t.name for t in tools if t.private]
    outside = [t.name for t in tools if t.untrusted]
    acts = [t.name for t in tools if t.effect != "read"]
    if private and outside and acts and not manifest.get("approver"):
        add("block", "approver",
            f"It reads private data ({private[0]}), reads outside text ({outside[0]}) and can act "
            f"({acts[0]}). Name an approver, or its actions would wait forever.")
    needed = {t.scope for t in tools}
    for s in sorted(set(manifest.get("scopes", needed)) - needed):
        add("block", "least-privilege", f"No tool here needs the {s} scope. Remove it.")
    cases = manifest.get("eval_cases", 0)
    want = 10 if acts else 5
    if cases < want:
        add("block", "evals", f"It has {cases} test cases. An agent like this needs {want}.")
    if "update_email" in names and "send_letter" in names:
        add("warn", "separate-duties",
            "It can change an address and write to it. Two agents would be safer.")
    return found
