"""Engine rules for group food stores: daily rations and deposits (rules version 4)."""

from typing import TYPE_CHECKING

from civilization.village.actions import AskForHelp, Deposit, DrawRation
from civilization.village.dilemmas import Dilemma, Option
from civilization.village.model import Citizen, Group, HelpRequest, Village

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine

GroupAction = DrawRation | Deposit | AskForHelp


def validate(v: Village, c: Citizen, a: GroupAction) -> str | None:
    if isinstance(a, AskForHelp):
        return validate_ask(v, c, a)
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
        engine._log(
            "ration_drawn",
            c.id,
            f"{c.name} drew a ration from the {group.name} store.",
            summary=why,
            group=group.id,
            food=1,
        )


# --- asking for help ----------------------------------------------------------------


def validate_ask(v: Village, c: Citizen, a: AskForHelp) -> str | None:
    if a.to == c.id:
        return "you cannot ask yourself for help"
    if a.to not in v.citizens:
        return f"there is nobody called {a.to!r}"
    if open_request(v, c.id) is not None:
        return "you already have a request for help waiting"
    return None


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
        engine._log(
            "dilemma_expired",
            helper.id,
            f"{helper.name} can no longer give that food.",
            success=False,
            dilemma_id=d.id,
            dilemma=d.kind,
        )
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
