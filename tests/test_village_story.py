"""Rules version 4 end to end: a scarcity story with a theft, a ruling and a side switch.

The five-villager village under two overlapping severe droughts and winter. Oliver, the
least honest villager, starts hungry with no food and belongs to no group. Emma's Table
holds a little food and Sophie's Hearth a larger store: help is scarce (a villager asks
once a day, never someone who just refused them), so the stores are what is left to take
from. A leader never invites someone their own group has just punished, so the side
switch must come from the rival group.
"""

from civilization.village.branches import Comparison, compare, replay
from civilization.village.engine import default_engine
from civilization.village.model import load_village
from civilization.village.saves import read_save, write_save
from civilization.village.world_events import RULES_VERSION, EventRequest

DAYS = 12
STORES = {"emma_table": 3, "sophie_hearth": 16}


def story_engine():
    e = default_engine(load_village())
    e.rules_version = 4
    v = e.village
    thief = min(v.citizens.values(), key=lambda c: (c.traits.honesty, c.id))
    thief.inventory["food"] = 0
    thief.needs.hunger = v.rules.hungry_at
    for gid, food in STORES.items():
        v.groups[gid].store_food = food
    for kind, severity in (("drought", "severe"), ("drought", "severe"), ("winter", "mild")):
        e.schedule_event(EventRequest(type=kind, severity=severity, duration_days=10, start_tick=1))
    return e, thief.id


def test_scarcity_produces_theft_report_ruling_and_side_switch():
    e, least_honest = story_engine()
    assert least_honest == "oliver" and e.village.citizens["oliver"].group is None
    e.run(DAYS * e.village.rules.ticks_per_day)
    events = e.events

    # The first ruling, and the theft it answers: the suspect's last theft before it.
    ruling = next(ev for ev in events if ev.type == "ruling_announced")
    suspect, group = ruling.target, ruling.data["group"]
    theft = [
        ev
        for ev in events
        if ev.type == "food_stolen"
        and ev.actor == suspect
        and ev.data["group"] == group
        and ev.id < ruling.id
    ][-1]
    # Refused help before stealing.
    assert any(
        ev.type == "help_refused" and ev.target == suspect and ev.id < theft.id for ev in events
    )
    # Somebody came to know of it before the ruling: a witness, or the leader's discovery.
    witnessed = any(
        theft.id in m.source_event_ids and "evidence" in m.details
        for cid in e.village.citizens
        for m in e.memory.of(cid)
    )
    noticed = any(
        ev.type == "food_missing_noticed"
        and ev.data["group"] == group
        and theft.id < ev.id < ruling.id
        for ev in events
    )
    assert witnessed or noticed
    # The punished villager changed sides afterwards (never into the group that punished
    # them), or turned down an invitation.
    switched = any(
        ev.type == "changed_sides"
        and ev.actor == suspect
        and ev.id > ruling.id
        and ev.data["to_group"] != group
        for ev in events
    )
    declined = any(
        a["kind"] == "join"
        and a["citizen"] == suspect
        and a["answer"] == "decline"
        and a["tick"] >= ruling.tick
        for a in e.answers
    )
    assert switched or declined


def test_v4_comparison_with_theft_replays(tmp_path):
    e, _ = story_engine()
    e.step()  # saved at tick 1
    write_save(e, tmp_path, "story")
    request = dict(source="story", prefix="s", days=10, event=dict(type="harvest"))
    compare(tmp_path, Comparison.model_validate(request))
    base = read_save(tmp_path, "s-base")  # the story continues; the harvest averts it
    assert base["branch"]["rules_version"] == RULES_VERSION
    assert any(ev["type"] == "food_stolen" for ev in base["events"])
    assert any(a["kind"] == "theft" for a in base["answers"])
    for name in ("s-base", "s-event"):
        assert replay(tmp_path, name)["tick"] == 1 + 10 * 40
