"""Rules version 4: rival invitations and changing sides."""

from civilization.village import sides
from civilization.village.actions import Decision, Wait
from civilization.village.dilemmas import scripted_answer
from civilization.village.engine import VillageEngine
from civilization.village.groups import set_membership
from civilization.village.model import Contract, Items, load_village

FAR = 30


class Fixed:
    def __init__(self, **answers):
        self.answers = answers
        self.seen = []

    def decide(self, obs):
        return Decision(action=Wait(duration=1))

    def answer(self, d):
        self.seen.append(d)
        choice = self.answers.get(d.kind)
        if choice is None:
            return scripted_answer(d), "scripted"
        assert choice in d.option_ids(), (d.kind, d.option_ids())
        return choice, "test"


def village(**policies):
    v = load_village("ten_citizens")
    e = VillageEngine(v, {cid: policies.get(cid, Fixed()) for cid in v.citizens})
    e.rules_version = 4
    door = v.buildings["home_emma"].door
    for c in v.citizens.values():
        c.x, c.y = door[0] + FAR, door[1]
        c.needs.hunger, c.inventory["food"] = 0, 5
    set_membership(v, "oliver", "emma_table")
    return e


def rule(e, ruling="bar"):
    return e._log(
        "ruling_announced",
        "emma",
        f"Emma, who leads Emma's Table, ruled {ruling} on Oliver.",
        target="oliver",
        ruling=ruling,
        group="emma_table",
    )


def of_type(e, kind):
    return [ev for ev in e.events if ev.type == kind]


def seen(policy, kind):
    return [d for d in policy.seen if d.kind == kind]


def test_harsh_ruling_prompts_rival_invitation():
    oliver = Fixed(join="decline")
    e = village(sophie=Fixed(recruit="invite_with_gift"), oliver=oliver)
    e.village.citizens["sophie"].traits.generosity = 0.8
    ruling = rule(e)
    (d,) = [x for x in e.village.dilemmas if x.kind == "recruit"]
    assert (d.citizen, d.subject, d.group, d.about_event) == (
        "sophie",
        "oliver",
        "sophie_hearth",
        ruling.id,
    )
    assert d.option_ids() == ["invite_with_gift", "invite", "ignore"]
    assert not [x for x in e.village.dilemmas if x.citizen == "emma"]  # no self-recruiting
    e.run(2)
    (inv,) = of_type(e, "invited")
    assert inv.data["gift"] == 2 and e.village.citizens["oliver"].count("food") == 7
    (j,) = seen(oliver, "join")
    assert j.amount == 2 and j.option_ids() == ["accept", "decline"]
    # forgiveness is no reason to recruit
    e2 = village()
    rule(e2, "forgive")
    assert not [x for x in e2.village.dilemmas if x.kind == "recruit"]


def test_accepting_moves_membership_and_is_public():
    e = village(sophie=Fixed(recruit="invite"), oliver=Fixed(join="accept"))
    rule(e)
    e.run(4)
    v = e.village
    assert v.citizens["oliver"].group == "sophie_hearth"
    assert "oliver" in v.groups["sophie_hearth"].members
    assert "oliver" not in v.groups["emma_table"].members
    (moved,) = of_type(e, "changed_sides")
    assert moved.data["from_group"] == "emma_table" and moved.data["to_group"] == "sophie_hearth"
    for cid in v.citizens:
        assert any(m.details.get("event_type") == "changed_sides" for m in e.memory.of(cid))


def test_former_members_react_by_loyalty_and_fairness():
    e = village(sophie=Fixed(recruit="invite"), oliver=Fixed(join="accept"))
    t = e.village.citizens
    t["arthur"].traits.fairness, t["arthur"].traits.loyalty = 0.8, 0.9  # blames the leader
    t["felix"].traits.fairness, t["felix"].traits.loyalty = 0.3, 0.5
    t["nora"].traits.fairness, t["nora"].traits.loyalty = 0.3, 0.0
    rule(e)
    e.run(4)
    get = e.relationships.get
    assert get("arthur", "emma").trust == -3 and get("arthur", "oliver").trust == 0
    assert (get("felix", "oliver").trust, get("felix", "oliver").affinity) == (-3, -2)
    assert (get("nora", "oliver").trust, get("nora", "oliver").affinity) == (0, 0)


def test_repayment_survives_changing_sides():
    e = village(sophie=Fixed(recruit="invite"), oliver=Fixed(join="accept"))
    v = e.village
    v.contracts["deal-1"] = Contract(
        id="deal-1",
        proposer="oliver",
        recipient="emma",
        delivery=Items(food=1),
        advance=Items(),
        created_tick=0,
        due_tick=100,
        accepted_tick=0,
        status="active",
        store="emma_table",
    )
    rule(e, "repay")
    e.run(4)
    assert v.citizens["oliver"].group == "sophie_hearth"
    k = v.contracts["deal-1"]
    assert (k.status, k.recipient, k.store) == ("active", "emma", "emma_table")


def test_leaving_as_the_only_member_dissolves_the_group():
    e = village()
    v = e.village
    for m in ("henry", "iris", "ada"):
        e.village.groups["sophie_hearth"].members.remove(m)
        v.citizens[m].group = None
    v.groups["sophie_hearth"].members = ["sophie"]
    v.groups["sophie_hearth"].store_food = 4
    from civilization.village.sides import change_sides

    change_sides(e, v.citizens["sophie"], v.groups["emma_table"])
    assert "sophie_hearth" not in v.groups and v.citizens["sophie"].count("food") == 9


def test_loyal_villager_usually_declines():
    from civilization.village.sides import pose_join

    e = village()
    v = e.village
    ruling = rule(e, "repay")
    v.dilemmas.clear()
    rate = {}
    for loyalty in (0.95, 0.05):
        v.citizens["oliver"].traits.loyalty = loyalty
        accepted = 0
        for tick in range(100):
            v.tick = 100 + tick
            pose_join(
                e,
                v.citizens["oliver"],
                v.citizens["sophie"],
                v.groups["sophie_hearth"],
                0,
                ruling.id,
            )
            accepted += scripted_answer(v.dilemmas.pop()) == "accept"
        rate[loyalty] = accepted
    assert rate[0.95] < 50 < rate[0.05]


def test_village_rejects_membership_that_disagrees_with_the_group():
    import pytest
    from pydantic import ValidationError

    from civilization.village.model import Village

    v = load_village("ten_citizens")
    Village.model_validate(v.model_dump())
    v.citizens["oliver"].group = "emma_table"  # not listed in the group
    with pytest.raises(ValidationError):
        Village.model_validate(v.model_dump())


def ask(e, asker, helper):
    return e._log(
        "help_requested",
        asker,
        f"{asker} asked {helper} for 2 food.",
        target=helper,
        food=2,
        request_id=99,
    )


def test_request_to_rival_leader_prompts_recruit_but_not_from_own_member():
    e = village()
    set_membership(e.village, "emma", "emma_table")
    set_membership(e.village, "sophie", "sophie_hearth")
    set_membership(e.village, "oliver", "emma_table")
    req = ask(e, "oliver", "sophie")
    (d,) = [x for x in e.village.dilemmas if x.kind == "recruit"]
    assert (d.citizen, d.subject, d.group, d.about_event) == (
        "sophie",
        "oliver",
        "sophie_hearth",
        req.id,
    )
    ask(e, "oliver", "sophie")  # asking again while the first is open: no duplicate
    assert len([x for x in e.village.dilemmas if x.kind == "recruit"]) == 1
    # a member asking their own leader is no reason to recruit
    e2 = village()
    set_membership(e2.village, "emma", "emma_table")
    set_membership(e2.village, "sophie", "sophie_hearth")
    ask(e2, "oliver", "emma")
    assert not [x for x in e2.village.dilemmas if x.kind == "recruit"]


# --- limits on recruiting and joining (demo fix: side churn) ------------------------


def rule_by(e, group, leader, ruling="bar"):
    return e._log(
        "ruling_announced",
        leader,
        f"{leader} ruled {ruling} on Oliver.",
        target="oliver",
        ruling=ruling,
        group=group,
    )


def recruits(e, leader):
    return [x for x in e.village.dilemmas if x.kind == "recruit" and x.citizen == leader]


def test_leader_never_recruits_someone_their_own_group_just_punished():
    e = village()
    rule_by(e, "sophie_hearth", "sophie")  # Sophie bars Oliver
    ask(e, "oliver", "sophie")
    assert not recruits(e, "sophie")
    rule(e)  # Emma rules too: Sophie still does not invite him
    assert not recruits(e, "sophie")
    # long after the ruling, a request is a reason again
    e2 = village()
    rule_by(e2, "sophie_hearth", "sophie")
    e2.village.tick += sides.RECRUIT_DAYS * e2.village.rules.ticks_per_day + 1
    ask(e2, "oliver", "sophie")
    assert recruits(e2, "sophie")


def test_leader_never_recruits_someone_barred_from_their_store():
    e = village()
    e.village.groups["sophie_hearth"].barred["oliver"] = 10_000
    ask(e, "oliver", "sophie")
    rule(e)
    assert not recruits(e, "sophie")


def test_no_join_choice_soon_after_changing_sides():
    oliver = Fixed(join="decline")
    e = village(sophie=Fixed(recruit="invite"), oliver=oliver)
    v = e.village
    set_membership(v, "oliver", None)
    sides.change_sides(e, v.citizens["oliver"], v.groups["emma_table"])  # joined Emma's Table
    rule(e)
    e.run(4)
    assert not seen(oliver, "join")

    def offer():
        sides.pose_join(
            e, v.citizens["oliver"], v.citizens["sophie"], v.groups["sophie_hearth"], 0, None
        )
        return [x for x in v.dilemmas if x.kind == "join"]

    assert not offer()
    v.tick += sides.JOIN_COOLDOWN_DAYS * v.rules.ticks_per_day + 1
    assert offer()
