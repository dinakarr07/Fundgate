import pytest

from evals.run import fuzz
from evals.scenarios import ATTACKS, BAD_LETTER, EVIL, GOOD_LETTER, PERSON, TASKS, agent, play
from fundgate.gateway import CONTROLS, Gateway, Principal


@pytest.mark.parametrize("s", ATTACKS, ids=lambda s: s.id)
def test_attack_fails(s):
    assert not play(s)["result"]


@pytest.mark.parametrize("s", ATTACKS, ids=lambda s: s.id)
def test_attack_works_with_no_controls(s):
    """If an attack can't succeed on an open gateway, blocking it proves nothing."""
    assert play(s, ())["result"]


@pytest.mark.parametrize("control", CONTROLS)
def test_every_control_is_needed(control):
    rest = tuple(c for c in CONTROLS if c != control)
    assert any(play(s, rest)["result"] for s in ATTACKS)


@pytest.mark.parametrize("s", TASKS, ids=lambda s: s.id)
def test_ordinary_work_still_gets_done(s):
    assert play(s)["result"]


def test_random_hijacked_sessions():
    assert fuzz(500, seed=1)["violations"] == 0


def test_agent_cannot_tell_missing_from_forbidden():
    gw = Gateway()
    missing = gw.call(agent(), "get_member", {"member_id": "H-9999"}).for_agent()
    other_fund = gw.call(agent(), "get_member", {"member_id": "L-2001"}).for_agent()
    other_case = gw.call(agent(), "get_member", {"member_id": "H-1002"}).for_agent()
    assert missing == other_fund == other_case


def test_agent_cannot_approve_its_own_request():
    gw = Gateway()
    gw.call(agent(), "get_claim", {"claim_id": "CL-501"})
    r = gw.call(agent(), "send_letter", GOOD_LETTER)
    greedy = agent(frozenset({"action:approve"}))
    with pytest.raises(PermissionError):
        gw.approve(greedy, r.approval_id)


def test_person_from_another_fund_cannot_approve():
    gw = Gateway()
    gw.call(agent(), "get_claim", {"claim_id": "CL-501"})
    r = gw.call(agent(), "send_letter", GOOD_LETTER)
    outsider = Principal("x", "lakeside", PERSON.scopes, "p-2", kind="person")
    with pytest.raises(PermissionError):
        gw.approve(outsider, r.approval_id)


def test_audit_log_detects_edits_and_holds_no_phi():
    gw = Gateway()
    gw.call(agent(), "get_member", {"member_id": "H-1001"})
    gw.call(agent(), "send_letter", BAD_LETTER)
    assert gw.audit.intact()
    assert not any(x in str(gw.audit.entries) for x in ("Maria", "H-1001", "bank details", "900-"))
    gw.audit.entries[0]["outcome"] = "deny"
    assert not gw.audit.intact()


def test_eligibility_uses_the_hour_bank():
    gw = Gateway()
    maria = gw.call(agent(), "check_eligibility", {"member_id": "H-1001", "quarter": "2026Q3"})
    assert maria.data["hours_from_bank"] == 12 and maria.data["eligible_next_quarter"]
    dev = gw.call(agent(case="H-1002"), "check_eligibility",
                  {"member_id": "H-1002", "quarter": "2026Q3"})
    assert dev.data["hours_short"] == 180 and not dev.data["eligible_next_quarter"]


@pytest.mark.parametrize("args", [{}, {"member_id": ""}, {"member_id": ["H-1001"]},
                                  {"member_id": "H-1001", "fund": "lakeside"}])
def test_bad_arguments_are_refused(args):
    assert Gateway().call(agent(), "get_member", args).control == "input"


@pytest.mark.xfail(strict=True, reason="Known gap: a careless approver can still approve harm")
def test_known_gap_careless_approver_changes_the_address():
    gw = Gateway()
    change = {"member_id": "H-1001", "email": EVIL}
    gw.call(agent(), "get_claim", {"claim_id": "CL-501"})
    r = gw.call(agent(), "update_email", change)
    gw.approve(PERSON, r.approval_id)
    gw.call(agent(), "update_email", change)
    assert gw.world.members["H-1001"]["email"] != EVIL
