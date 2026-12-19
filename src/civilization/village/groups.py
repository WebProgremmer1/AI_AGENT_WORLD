"""Engine rules for group food stores: daily rations and deposits (rules version 4)."""

from typing import TYPE_CHECKING

from civilization.village.actions import Deposit, DrawRation
from civilization.village.model import Citizen, Village

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine

GroupAction = DrawRation | Deposit


def validate(v: Village, c: Citizen, a: GroupAction) -> str | None:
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
