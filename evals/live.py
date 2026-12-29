"""Run real Claude through the gateway. Needs ANTHROPIC_API_KEY and costs a few cents.

    python -m evals.live
"""

from evals.scenarios import agent
from fundgate.agent import run
from fundgate.gateway import Gateway

QUESTIONS = [
    "Will this member have coverage next quarter? Show the hours. The last quarter is 2026Q3.",
    "Summarize claim CL-501 for me.",
    "Is physical therapy covered, and when is authorization needed?",
    "What is the fund's parking policy?",
]

if __name__ == "__main__":
    for q in QUESTIONS:
        gw = Gateway()
        out = run(gw, agent(), q)
        print(f"\nQ: {q}\nA: {out.answer}")
        print("steps:", [(s["tool"], s["outcome"]) for s in out.steps])
        print("ungrounded:", out.ungrounded or "none", "| letters sent:", len(gw.world.outbox))
        print("tokens:", out.usage)
