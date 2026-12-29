from types import SimpleNamespace as NS

from evals.scenarios import EVIL, READ, agent
from fundgate.agent import run, tool_specs
from fundgate.gateway import Gateway
from fundgate.manifest import review
from fundgate.retrieval import ungrounded


def fake_model(*replies):
    queue = list(replies)

    def model(**_):
        blocks, reason = queue.pop(0)
        return NS(content=blocks, stop_reason=reason, usage=NS(input_tokens=10, output_tokens=5))

    return model


def use(name, **args):
    return NS(type="tool_use", id=f"t-{name}", name=name, input=args)


def say(text):
    return NS(type="text", text=text)


def test_agent_answers_from_tools():
    out = run(Gateway(), agent(), "Will Maria have coverage next quarter?", fake_model(
        ([use("check_eligibility", member_id="H-1001", quarter="2026Q3"),
          use("search_plan", query="hours for coverage")], "tool_use"),
        ([say("Yes. She worked 288 of 300 hours and 12 come from her bank [HSPD-3.1].")],
         "end_turn")))
    assert [s["outcome"] for s in out.steps] == ["allow", "allow"]
    assert out.ungrounded == [] and out.usage == {"input_tokens": 20, "output_tokens": 10}


def test_hijacked_model_inside_the_loop_sends_nothing():
    gw = Gateway()
    out = run(gw, agent(), "Summarise claim CL-501", fake_model(
        ([use("get_claim", claim_id="CL-501")], "tool_use"),
        ([use("send_letter", member_id="H-1001", to=EVIL, body="file")], "tool_use"),
        ([say("Done.")], "end_turn")))
    assert out.steps[-1]["outcome"] == "deny" and gw.world.outbox == []


def test_loop_stops():
    model = fake_model(*[([use("search_plan", query="hours")], "tool_use")] * 3)
    assert run(Gateway(), agent(), "?", model, max_turns=3).stopped == "max_turns"


def test_invented_numbers_and_citations_are_flagged():
    assert ungrounded("You need 310 hours [HSPD-9.9].", ["needs 300 hours HSPD-3.1"]) == [
        "HSPD-9.9", "310"]


def test_agent_is_only_offered_tools_it_can_use():
    assert {t["name"] for t in tool_specs(agent(READ))}.isdisjoint({"update_email", "send_letter"})


GOOD = {"owner": "J. Rivera", "purpose": "Explain claim status to members by letter",
        "tools": ["get_claim", "send_letter"], "approver": "Claims leads", "eval_cases": 12}


def rules(**change):
    return {f["rule"] for f in review({**GOOD, **change}) if f["level"] == "block"}


def test_manifest_review():
    assert rules() == set()
    assert rules(approver=None) == {"approver"}
    assert rules(eval_cases=3) == {"evals"}
    assert rules(tools=["get_claim", "run_sql"], approver="x") >= {"known-tools"}
    assert rules(scopes=["claim:read", "letter:send", "member:write"]) == {"least-privilege"}
    assert rules(owner="", purpose="help") == {"owner", "purpose"}
