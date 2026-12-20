"""Engine rules for group food stores: daily rations and deposits (rules version 4)."""

from typing import TYPE_CHECKING

from civilization.village import provisions
from civilization.village.actions import AskForHelp, Deposit, DrawRation
from civilization.village.dilemmas import Dilemma, Option
from civilization.village.model import Citizen, Group, HelpRequest, Village

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine

GroupAction = DrawRation | Deposit | AskForHelp


def validate(engine: "VillageEngine", c: Citizen, a: GroupAction) -> str | None:
    v = engine.village
    if isinstance(a, AskForHelp):
        return validate_ask(engine, c, a)
    group = v.group_of(c.id)
    if group is None or c.id not in group.members:
        return "you belong to no group"
    here = v.building_at(c.tile)
    if here is None or here.id != group.store_door:
        return "stand at your group's store door"
    if isinstance(a, Deposit):
        if c.count("food") < a.food:
            return "you do not hold that much food"
        return None
    if group.barred.get(c.id, 0) > v.tick:
        return "you are barred from the store"
    if c.drawn_today >= group.ration_per_day:
        return "already drew today"
    if v.rules.survival is not None and (blocked := provisions.ration_block(v, c, group)):
        return blocked
    if group.store_food < 1:
        return "the store is empty"
    return None


def apply(engine: "VillageEngine", c: Citizen, a: GroupAction, why: str) -> None:
    if isinstance(a, AskForHelp):
        ask_for_help(engine, c, a, why)
        return
    group = engine.village.group_of(c.id)
    assert group is not None  # validate() has checked
    if isinstance(a, Deposit):
        c.inventory["food"] -= a.food
        group.store_food += a.food
        engine._log(
            "food_deposited",
            c.id,
            f"{c.name} put {a.food} food into the {group.name} store.",
            summary=why,
            group=group.id,
            food=a.food,
        )
    else:
        group.store_food -= 1
        c.inventory["food"] = c.count("food") + 1
        c.drawn_today += 1
        if engine.village.rules.survival is not None:
            provisions.note_draw(engine.village, c)
        engine._log(
            "ration_drawn",
            c.id,
            f"{c.name} drew a ration from the {group.name} store.",
            summary=why,
            group=group.id,
            food=1,
        )


def set_membership(v: Village, cid: str, group_id: str | None) -> None:
    """Move a villager into a group (or out of every group). The only way membership
    changes, so `Citizen.group` and `Group.members` always agree."""
    if group_id is not None and group_id not in v.groups:
        raise ValueError(f"there is no group {group_id!r}")
    for group in v.groups.values():
        if cid in group.members:
            group.members.remove(cid)
    v.citizens[cid].group = group_id
    if group_id is not None:
        v.groups[group_id].members.append(cid)


# --- asking for help ----------------------------------------------------------------

HELP_REQUESTS_PER_DAY = 1
REFUSED_DAYS = 2  # someone who refused me this recently is not asked again


def validate_ask(engine: "VillageEngine", c: Citizen, a: AskForHelp) -> str | None:
    v = engine.village
    if a.to == c.id:
        return "you cannot ask yourself for help"
    if a.to not in v.citizens:
        return f"there is nobody called {a.to!r}"
    if open_request(v, c.id) is not None:
        return "you already have a request for help waiting"
    if asked_today(v, c.id):
        return "you already asked for help today"
    if a.to in recent_refusers(engine, c.id):
        return f"{v.citizens[a.to].name} refused you recently"
    return None


def asked_today(v: Village, asker: str) -> bool:
    """Whether the asker has used up today's requests (today's are never pruned yet)."""
    tpd = v.rules.ticks_per_day
    today = [r for r in v.help_requests if r.asker == asker and r.tick // tpd == v.day]
    return len(today) >= HELP_REQUESTS_PER_DAY


def recent_refusers(engine: "VillageEngine", asker: str) -> set[str]:
    """Who refused the asker's requests within the last REFUSED_DAYS days (refusals the
    asker took part in, so they know of them)."""
    v = engine.village
    window = REFUSED_DAYS * v.rules.ticks_per_day
    found: set[str] = set()
    for event in reversed(engine.events):
        if v.tick - event.tick > window:
            break
        if event.type == "help_refused" and event.target == asker and event.actor:
            found.add(event.actor)
    return found


def open_request(v: Village, asker: str) -> HelpRequest | None:
    return next((r for r in v.help_requests if r.asker == asker and not r.answered), None)


def _request_for(v: Village, d: Dilemma) -> HelpRequest | None:
    return next(
        (
            r
            for r in v.help_requests
            if r.asker == d.subject and r.helper == d.citizen and not r.answered
        ),
        None,
    )


def _store_group(v: Village, helper: str, food: int) -> Group | None:
    """The group the helper leads, if its store can cover `food`."""
    group = next((g for g in v.groups.values() if g.leader == helper), None)
    return group if group is not None and group.store_food >= food else None


def _own_food_ok(v: Village, helper: str, food: int) -> bool:
    return v.citizens[helper].count("food") >= food + v.rules.daily_food


def ask_for_help(engine: "VillageEngine", c: Citizen, a: AskForHelp, why: str) -> None:
    v = engine.village
    req = HelpRequest(id=v.next_help_id, asker=c.id, helper=a.to, food=a.food, tick=v.tick)
    v.next_help_id += 1
    v.help_requests.append(req)
    helper = v.citizens[a.to]
    engine._log(
        "help_requested",
        c.id,
        f"{c.name} asked {helper.name} for {a.food} food.",
        summary=why,
        target=a.to,
        food=a.food,
        request_id=req.id,
    )
    options = help_options(engine, req)
    if len(options) < 2:  # nothing to give: the only answer is no
        close_request(engine, req)
        engine._log(
            "help_refused",
            helper.id,
            f"{helper.name} had nothing to spare for {c.name}.",
            target=c.id,
            food=req.food,
            request_id=req.id,
        )
        return
    group = _store_group(v, helper.id, req.food)
    engine.pose(
        "help",
        helper.id,
        options,
        help_context(engine, req),
        subject=c.id,
        group=group.id if group else None,
        amount=req.food,
    )


def help_options(engine: "VillageEngine", req: HelpRequest) -> list[Option]:
    """The valid ways to answer, weighted by the helper's traits (never zero)."""
    v = engine.village
    helper, asker = v.citizens[req.helper], v.citizens[req.asker]
    t = helper.traits
    floor = 0.05
    affinity = engine.relationships.get(helper.id, asker.id).affinity
    options = []
    if (group := _store_group(v, helper.id, req.food)) is not None:
        weight = max(floor, t.generosity + t.fairness)
        if asker.id in group.members:
            weight *= 1.5
        options.append(
            Option(
                id="from_store",
                text=f"Give {req.food} food from the {group.name} store",
                weight=weight,
            )
        )
    if _own_food_ok(v, helper.id, req.food):
        spare = helper.count("food") - req.food - v.rules.daily_food
        reserve = 0.25 + 0.75 * min(1.0, spare / 5)
        weight = max(floor, t.generosity) * reserve * max(0.1, 1 + affinity / 50)
        options.append(
            Option(id="own_food", text=f"Give {req.food} of your own food", weight=weight)
        )
    options.append(
        Option(
            id="refuse",
            text=f"Refuse to help {asker.name}",
            weight=max(floor, (1 - t.generosity) + t.greed),
        )
    )
    return options


def help_context(engine: "VillageEngine", req: HelpRequest) -> list[str]:
    v = engine.village
    helper, asker = v.citizens[req.helper], v.citizens[req.asker]
    lines = [
        f"{asker.name} asks you for {req.food} food.",
        f"You hold {helper.count('food')} food; a day's meal is {v.rules.daily_food}.",
    ]
    if (group := v.group_of(helper.id)) is not None and group.leader == helper.id:
        lines.append(f"You lead {group.name}; its store holds {group.store_food} food.")
    rel = engine.relationships.get(helper.id, asker.id)
    lines.append(f"Your view of {asker.name}: trust {rel.trust}, affinity {rel.affinity}.")
    return lines


def close_request(engine: "VillageEngine", req: HelpRequest) -> None:
    req.answered = True


def help_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    if _request_for(engine.village, d) is None:
        return "the request for help is no longer open"
    return None


def help_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    v = engine.village
    req = _request_for(v, d)
    assert req is not None  # help_valid() has checked
    helper, asker = v.citizens[req.helper], v.citizens[req.asker]
    if option == "refuse":
        close_request(engine, req)
        engine._log(
            "help_refused",
            helper.id,
            f"{helper.name} refused to help {asker.name}.",
            target=asker.id,
            food=req.food,
            request_id=req.id,
        )
        return
    source = "store" if option == "from_store" else "own"
    group = _store_group(v, helper.id, req.food) if source == "store" else None
    if (source == "store" and group is None) or (
        source == "own" and not _own_food_ok(v, helper.id, req.food)
    ):
        # The means vanished after the question was asked; the request stays open and
        # will count as refused if nothing else changes.
        engine.expire(d, f"{helper.name} can no longer give that food.")
        return
    if group is not None:
        group.store_food -= req.food
    else:
        helper.inventory["food"] -= req.food
    asker.inventory["food"] = asker.count("food") + req.food
    close_request(engine, req)
    engine._log(
        "help_given",
        helper.id,
        f"{helper.name} gave {asker.name} {req.food} food.",
        target=asker.id,
        source=source,
        food=req.food,
        request_id=req.id,
    )


def expire_requests(engine: "VillageEngine") -> None:
    """At a day boundary: a request not answered by the end of the next day is refused,
    and answered requests more than two days old are dropped."""
    v = engine.village
    tpd = v.rules.ticks_per_day
    # Answered requests older than two days are no longer needed.
    v.help_requests[:] = [
        r for r in v.help_requests if not (r.answered and v.tick - r.tick > 2 * tpd)
    ]
    for req in v.help_requests:
        if req.answered or v.tick < (req.tick // tpd + 2) * tpd:
            continue
        close_request(engine, req)
        v.dilemmas[:] = [
            x
            for x in v.dilemmas
            if not (x.kind == "help" and x.citizen == req.helper and x.subject == req.asker)
        ]
        helper, asker = v.citizens[req.helper], v.citizens[req.asker]
        engine._log(
            "help_refused",
            helper.id,
            f"{helper.name} never answered {asker.name}'s request for help.",
            target=asker.id,
            success=False,
            timeout=1,
            food=req.food,
            request_id=req.id,
        )


# --- theft, witnesses and discovery -----------------------------------------------------

FLOOR = 0.02  # every valid option keeps a chance: traits weight choices, never decide them
WITNESS_ACT, WITNESS_NEAR = 1, 3  # Chebyshev tiles: saw the act / saw someone near


def may_draw(v: Village, c: Citizen, group: Group) -> bool:
    return (
        c.id in group.members
        and group.barred.get(c.id, 0) <= v.tick
        and c.drawn_today < group.ration_per_day
        and (v.rules.survival is None or provisions.ration_block(v, c, group) is None)
    )


def witnesses(v: Village, thief: Citizen) -> list[tuple[str, str]]:
    """(citizen, evidence) for everyone who could see a theft by `thief` right now: within
    one tile saw the act, within three saw someone near. Nobody inside another building
    (resting or working at its door) sees anything."""
    here = v.building_at(thief.tile)
    seen = []
    for cid in sorted(v.citizens):
        w = v.citizens[cid]
        if cid == thief.id:
            continue
        spot = v.building_at(w.tile)
        if w.activity.type in ("resting", "working") and spot is not None:
            if here is None or spot.id != here.id:
                continue
        reach = max(abs(w.x - thief.x), abs(w.y - thief.y))
        if reach <= WITNESS_ACT:
            seen.append((cid, "saw_act"))
        elif reach <= WITNESS_NEAR:
            seen.append((cid, "saw_near"))
    return seen


def _tempted(v: Village, c: Citizen, group: Group) -> bool:
    """Hungry, empty-handed, and not allowed a ration from this store."""
    return c.needs.hunger >= v.rules.hungry_at and not c.count("food") and not may_draw(v, c, group)


def maybe_pose_theft(engine: "VillageEngine", c: Citizen) -> None:
    """Pose the theft dilemma to an idle citizen standing at a store they may not draw
    from, hungry with no food: at most once a day. If the store offers no real choice,
    the day is marked too, so a scripted villager does not walk back to it."""
    v = engine.village
    here = v.building_at(c.tile)
    group = v.store_at(here.id) if here is not None else None
    if (
        group is None
        or not _tempted(v, c, group)
        or c.theft_day == v.day
        or any(d.citizen == c.id for d in v.dilemmas)
    ):
        return
    options = theft_options(engine, c, group)
    if len(options) < 2:
        c.theft_day = v.day
        return
    c.theft_day = v.day
    take = any(o.id == "take" for o in options)
    amount = min(v.rules.daily_food, group.store_food) if take else 0
    engine.pose(
        "theft", c.id, options, theft_context(engine, c, group), group=group.id, amount=amount
    )


def _remembers_recent_refusal(engine: "VillageEngine", c: Citizen) -> bool:
    tpd = engine.village.rules.ticks_per_day
    return any(
        m.details.get("event_type") == "help_refused"
        and m.participants[:1] != [c.id]  # someone refused me
        and engine.village.tick - m.created_tick <= 2 * tpd
        for m in engine.memory.of(c.id)
    )


def theft_options(engine: "VillageEngine", c: Citizen, group: Group) -> list[Option]:
    v = engine.village
    t = c.traits
    options = []
    if group.store_food >= 1:
        weight = (c.needs.hunger / 100) * (1 - t.honesty) * (0.5 + t.greed)
        weight *= 0.5 + t.risk_tolerance
        if witnesses(v, c):
            weight *= 0.4
        if _remembers_recent_refusal(engine, c):
            weight *= 1.5
        amount = min(v.rules.daily_food, group.store_food)
        text = f"Take {amount} food from the {group.name} store"
        options.append(Option(id="take", text=text, weight=max(FLOOR, weight)))
    if validate_ask(engine, c, _ask_leader(v, group)) is None:
        leader = v.citizens[group.leader].name
        options.append(
            Option(
                id="ask_leader",
                text=f"Leave and ask {leader}, who leads {group.name}, for help",
                weight=max(FLOOR, t.honesty + t.fairness),
            )
        )
    options.append(Option(id="leave", text="Leave", weight=max(FLOOR, t.honesty)))
    return options


def _ask_leader(v: Village, group: Group) -> AskForHelp:
    return AskForHelp(to=group.leader, food=min(3, v.rules.daily_food))


def theft_context(engine: "VillageEngine", c: Citizen, group: Group) -> list[str]:
    lines = [
        f"You are hungry (hunger {c.needs.hunger}) with no food, at the {group.name} store.",
        f"You may not draw from it; it holds {group.store_food} food.",
    ]
    if witnesses(engine.village, c):
        lines.append("Somebody could see you here.")
    else:
        lines.append("Nobody is close enough to see what you do.")
    if _remembers_recent_refusal(engine, c):
        lines.append("You were recently refused help.")
    return lines


def theft_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    v = engine.village
    group = v.groups.get(d.group or "")
    if group is None:
        return "the store no longer exists"
    c = v.citizens[d.citizen]
    here = v.building_at(c.tile)
    if here is None or here.id != group.store_door:
        return "you are no longer at the store"
    if not _tempted(v, c, group):
        return "you are no longer hungry, empty-handed and shut out of the store"
    return None


def theft_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    v = engine.village
    c = v.citizens[d.citizen]
    group = v.groups[d.group or ""]
    if option == "leave":
        return
    if option == "take":
        amount = min(d.amount, group.store_food)
        if amount < 1:
            engine.expire(d, f"{c.name} found the store empty.")
            return
        steal(engine, c, group, amount)
        return
    leader = group.leader
    ask = _ask_leader(v, group)
    if validate_ask(engine, c, ask) is not None:
        engine.expire(d, f"{c.name} cannot ask {v.citizens[leader].name} for help.")
        return
    ask_for_help(engine, c, ask, "Refused at the store, so I ask its leader.")


def steal(engine: "VillageEngine", thief: Citizen, group: Group, amount: int) -> None:
    v = engine.village
    group.store_food -= amount
    thief.inventory["food"] = thief.count("food") + amount
    event = engine._log(
        "food_stolen",
        thief.id,
        f"{thief.name} took {amount} food from the {group.name} store.",
        group=group.id,
        food=amount,
    )
    seen = witnesses(v, thief)
    # The leader finds out on a later visit, unless they took it or saw it happen.
    if group.leader != thief.id and group.leader not in {cid for cid, _ in seen}:
        group.unseen_losses.append(event.id)
    for cid, evidence in seen:
        if evidence == "saw_act":
            text = f"I saw {thief.name} take {amount} food from the {group.name} store."
        else:
            text = f"I saw someone near the {group.name} store when food went missing."
        engine.memory.record_witness(cid, event, evidence, text, v)
    from civilization.village import justice  # justice builds on groups

    justice.after_theft(engine, event, seen)


def discover_losses(engine: "VillageEngine", c: Citizen) -> None:
    """A leader standing at their store's door finds out what was taken since last time."""
    v = engine.village
    for group in v.groups.values():
        if group.leader != c.id or not group.unseen_losses:
            continue
        if c.tile != v.buildings[group.store_door].door:
            continue
        for event_id in group.unseen_losses:
            stolen = next(e for e in engine.events if e.id == event_id)
            food = int(stolen.data["food"])
            engine._log(
                "food_missing_noticed",
                c.id,
                f"{c.name} noticed {food} food missing from the {group.name} store.",
                group=group.id,
                food=food,
            )
            engine.memory.record_witness(
                c.id,
                stolen,
                "discovered",
                f"I found {food} food missing from the {group.name} store.",
                v,
            )
        group.unseen_losses = []
        from civilization.village import justice  # justice builds on groups

        justice.consider(engine, group)
