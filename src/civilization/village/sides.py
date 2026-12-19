"""Invitations and changing sides (rules version 4).

A harsh public ruling against someone is heard by every group leader. A leader of another
group may invite the punished villager (with a gift of food, or without); the invitee then
chooses whether to join. Changing sides is announced to everyone ("X left A and joined B"):
they learn that it happened, not why.
"""

from typing import TYPE_CHECKING

from civilization.village import groups
from civilization.village.dilemmas import Dilemma, Option
from civilization.village.events import Event
from civilization.village.model import Citizen, Group

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine

FLOOR = 0.02  # every valid option keeps a chance: traits weight choices, never decide them
RECRUIT_DAYS = 2  # a ruling this old is no longer a reason to invite
RECRUITING_RULINGS = {"bar", "expel", "repay"}
HARSHNESS = {"expel": 1.0, "bar": 0.7, "repay": 0.4}
FAIR = 0.6  # fairness at which a former member blames the leader, not the one who left
JOIN_COOLDOWN_DAYS = 3  # a villager who changed sides this recently is not asked to join


def _trust(engine: "VillageEngine", source: str, target: str | None) -> int:
    return engine.relationships.get(source, target).trust if target else 0


def _gift(engine: "VillageEngine") -> int:
    return engine.village.rules.daily_food * 2


def _ruling_event(engine: "VillageEngine", event_id: int | None) -> Event | None:
    return next((e for e in reversed(engine.events) if e.id == event_id), None)


# --- 1. the recruit dilemma ---------------------------------------------------------------


def after_ruling(engine: "VillageEngine", ruling: Event) -> None:
    """Every other group's leader who has just heard of a harsh ruling against someone
    outside their group thinks about inviting that villager."""
    v = engine.village
    suspect = ruling.target
    if ruling.data.get("ruling") not in RECRUITING_RULINGS or suspect not in v.citizens:
        return
    for group in sorted(v.groups.values(), key=lambda g: g.id):
        leader = group.leader
        if group.id == ruling.data.get("group") or suspect in group.members or leader == suspect:
            continue
        if _barred_recruit(engine, group, suspect):
            continue
        if leader in v.citizens and _heard(engine, leader, ruling):
            pose_recruit(engine, group, v.citizens[suspect], ruling)


def after_help_request(engine: "VillageEngine", request: Event) -> None:
    """A villager outside a group's membership who asks that group's leader for help may be
    invited by that leader (one open invitation thought per leader and villager)."""
    v = engine.village
    asker, helper = request.actor, request.target
    if asker not in v.citizens or helper not in v.citizens:
        return
    for group in sorted(v.groups.values(), key=lambda g: g.id):
        if group.leader != helper or asker in group.members:
            continue
        if _barred_recruit(engine, group, asker):
            continue
        if any(
            d.kind == "recruit" and d.citizen == helper and d.subject == asker for d in v.dilemmas
        ):
            continue
        pose_recruit(engine, group, v.citizens[asker], request)


def _barred_recruit(engine: "VillageEngine", group: Group, cid: str) -> bool:
    """No invitation for someone this group just punished or keeps out of its store, nor
    for someone who changed sides too recently to be asked to join."""
    v = engine.village
    if group.barred.get(cid, 0) > v.tick or recently_changed_sides(engine, cid):
        return True
    window = RECRUIT_DAYS * v.rules.ticks_per_day
    for e in reversed(engine.events):
        if v.tick - e.tick > window:
            return False
        if (
            e.type == "ruling_announced"
            and e.target == cid
            and e.data.get("group") == group.id
            and e.data.get("ruling") in RECRUITING_RULINGS
        ):
            return True
    return False


def recently_changed_sides(engine: "VillageEngine", cid: str) -> bool:
    v = engine.village
    window = JOIN_COOLDOWN_DAYS * v.rules.ticks_per_day
    for e in reversed(engine.events):
        if v.tick - e.tick > window:
            return False
        if e.type == "changed_sides" and e.actor == cid:
            return True
    return False


def _heard(engine: "VillageEngine", leader: str, ruling: Event) -> bool:
    window = RECRUIT_DAYS * engine.village.rules.ticks_per_day
    return any(
        m.details.get("event_type") == "ruling_announced"
        and m.source_event_ids[:1] == [ruling.id]
        and engine.village.tick - m.created_tick <= window
        for m in engine.memory.of(leader)
    )


def pose_recruit(engine: "VillageEngine", group: Group, target: Citizen, ruling: Event) -> None:
    leader = engine.village.citizens[group.leader]
    t = leader.traits
    want = t.generosity + t.ambition
    options = []
    if t.generosity > 0.5 and leader.count("food") >= _gift(engine):
        options.append(
            Option(
                id="invite_with_gift",
                text=f"Invite {target.name} to {group.name} with a gift of {_gift(engine)} food",
                weight=max(FLOOR, want),
            )
        )
    options.append(
        Option(id="invite", text=f"Invite {target.name} to {group.name}", weight=max(FLOOR, want))
    )
    options.append(Option(id="ignore", text="Do nothing", weight=max(FLOOR, 1 - t.ambition)))
    context = [
        f"You lead {group.name}. {ruling.message}",
        f"{target.name} is not a member of {group.name}.",
    ]
    engine.pose(
        "recruit",
        leader.id,
        options,
        context,
        subject=target.id,
        group=group.id,
        about_event=ruling.id,
    )


def recruit_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    v = engine.village
    group = v.groups.get(d.group or "")
    if group is None or group.leader != d.citizen:
        return "you no longer lead the group"
    if d.subject not in v.citizens or d.subject in group.members:
        return "there is nobody left to invite"
    if _barred_recruit(engine, group, d.subject):
        return f"{v.citizens[d.subject].name} cannot be invited now"
    return None


def recruit_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    if option == "ignore":
        return
    v = engine.village
    group = v.groups[d.group or ""]
    leader, invitee = v.citizens[d.citizen], v.citizens[d.subject or ""]
    gift = _gift(engine) if option == "invite_with_gift" else 0
    if gift and leader.count("food") < gift:
        engine.expire(d, f"{leader.name} can no longer give {gift} food.")
        return
    if gift:
        leader.inventory["food"] = leader.count("food") - gift
        invitee.inventory["food"] = invitee.count("food") + gift
    engine._log(
        "invited",
        leader.id,
        f"{leader.name} invited {invitee.name} to join {group.name}"
        + (f" and gave them {gift} food." if gift else "."),
        target=invitee.id,
        group=group.id,
        gift=gift,
    )
    pose_join(engine, invitee, leader, group, gift, d.about_event)


# --- 2. the join dilemma --------------------------------------------------------------------


def pose_join(
    engine: "VillageEngine",
    invitee: Citizen,
    inviter: Citizen,
    group: Group,
    gift: int,
    ruling_id: int | None,
) -> None:
    v = engine.village
    if recently_changed_sides(engine, invitee.id):
        return
    ruling = _ruling_event(engine, ruling_id)
    kind = str(ruling.data.get("ruling")) if ruling is not None else "none"
    own = v.groups.get(invitee.group or "")
    own_trust = max(0, _trust(engine, invitee.id, own.leader if own else None))
    accept = (
        invitee.needs.hunger / 100
        + HARSHNESS.get(kind, 0.0)
        + _trust(engine, invitee.id, inviter.id) / 50
        + (0.5 if gift else 0.0)
    )
    decline = invitee.traits.loyalty + own_trust / 50
    options = [
        Option(id="accept", text=f"Join {group.name}", weight=max(FLOOR, accept)),
        Option(
            id="decline",
            text="Stay where you are" if own else f"Decline to join {group.name}",
            weight=max(FLOOR, decline),
        ),
    ]
    context = [
        f"{inviter.name}, who leads {group.name}, invited you to join it"
        + (f" and gave you {gift} food." if gift else "."),
        f"Your trust in {inviter.name}: {_trust(engine, invitee.id, inviter.id)}.",
    ]
    context.append(f"You belong to {own.name}." if own else "You belong to no group.")
    if ruling is not None:
        context.append(ruling.message)
    engine.pose(
        "join",
        invitee.id,
        options,
        context,
        subject=inviter.id,
        group=group.id,
        amount=gift,
        about_event=ruling_id,
    )


def join_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    v = engine.village
    group = v.groups.get(d.group or "")
    if group is None:
        return "the group no longer exists"
    if d.citizen in group.members:
        return "you already belong to the group"
    return None


def join_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    v = engine.village
    new = v.groups[d.group or ""]
    me = v.citizens[d.citizen]
    if option == "decline":
        engine._log(
            "invitation_declined",
            me.id,
            f"{me.name} turned down {new.name}'s invitation.",
            target=d.subject,
            group=new.id,
        )
        return
    change_sides(engine, me, new)


def change_sides(engine: "VillageEngine", me: Citizen, new: Group) -> Event:
    """Leave the current group (if any) and join `new`. An open repayment contract is
    left alone: it stays owed to the original leader."""
    v = engine.village
    old = v.groups.get(me.group or "")
    former: list[str] = []
    fair: list[str] = []
    old_leader = ""
    if old is not None:
        old_leader = old.leader
        former = [m for m in old.members if m != me.id]
        fair = [m for m in former if _blames_leader(engine, m, me.id) and m != old_leader]
        if not former:  # the last member leaves: the group ends, the store goes with them
            me.inventory["food"] = me.count("food") + old.store_food
            del v.groups[old.id]
        elif old.leader == me.id:
            old.leader = former[0]
    groups.set_membership(v, me.id, new.id)
    old_name = old.name if old is not None else "no group"
    return engine._log(
        "changed_sides",
        me.id,
        f"{me.name} left {old_name} and joined {new.name}.",
        from_group=old.id if old is not None else "",
        to_group=new.id,
        former=",".join(former),
        fair=",".join(fair),
        old_leader=old_leader,
    )


def _blames_leader(engine: "VillageEngine", member: str, leaver: str) -> bool:
    """A fair-minded member who remembers the ruling blames the leader, not the leaver."""
    if engine.village.citizens[member].traits.fairness < FAIR:
        return False
    return any(
        m.details.get("event_type") == "ruling_announced" and m.details.get("suspect") == leaver
        for m in engine.memory.of(member)
    )
