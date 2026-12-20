"""Agreement rules used by the engine. An unpaid advance is never silently refunded."""

from typing import TYPE_CHECKING

from civilization.village.actions import AnswerContract, Deliver, ProposeContract
from civilization.village.model import Citizen, Contract

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine

ContractAction = ProposeContract | AnswerContract | Deliver


def validate(engine: "VillageEngine", c: Citizen, action: ContractAction) -> str | None:
    v = engine.village
    if isinstance(action, ProposeContract):
        if error := engine._check_partner(c, action.recipient_id):
            return error
        if not v.tick + 2 <= action.due_tick <= v.tick + 10 * v.rules.ticks_per_day:
            return "choose a deadline from two ticks to ten days ahead"
        if not action.delivery.total():
            return "must promise at least one item"
        for bundle in (action.delivery, action.advance):
            if any(n > v.rules.max_trade_qty for n in bundle.nonzero().values()):
                return "quantity exceeds the trade limit"
        outstanding = sum(k.proposer == c.id for k in v.open_contracts())
        if outstanding >= v.rules.max_open_offers:
            return "too many outstanding promises"
        return None
    k = v.contracts.get(action.contract_id)
    if not k or v.tick > k.due_tick:
        return "unknown or overdue agreement"
    if isinstance(action, AnswerContract):
        if k.recipient != c.id or k.status != "pending" or v.tick <= k.created_tick:
            return "no pending agreement for you"
        if action.accept and v.tick >= k.due_tick:
            return "no time left to deliver"
        if action.accept and k.advance.total():
            return engine._check_near(c, k.proposer) or engine._check_bundle(
                c, k.advance, "advance"
            )
        return None
    if k.proposer != c.id or k.status != "active":
        return "no accepted obligation for you"
    group = v.groups.get(k.store) if k.store is not None else None
    if group is not None:  # a repayment goes into the group's store, while it exists
        here = v.building_at(c.tile)
        if here is None or here.id != group.store_door:
            return f"stand at the {group.name} store to repay"
        return engine._check_bundle(c, k.delivery, "delivery")
    return engine._check_near(c, k.recipient) or engine._check_bundle(c, k.delivery, "delivery")


def record(engine: "VillageEngine", k: Contract, status: str, why: str = "") -> None:
    v = engine.village
    k.status = status
    if status not in ("pending", "active"):
        k.outcome_event = engine._next_id
    actor, target = k.proposer, k.recipient
    if status in ("active", "declined"):
        actor, target = target, actor
    text = (
        f"{k.id} ({status}): {v.citizens[k.proposer].name} to deliver "
        f"{k.delivery.describe()} to {v.citizens[k.recipient].name} by tick {k.due_tick}"
        f" for {k.advance.describe()} up front."
    )
    engine._log(
        "contract_" + status,
        actor,
        text,
        target=target,
        contract_id=k.id,
        success=status != "broken",
        summary=why,
    )


def apply(engine: "VillageEngine", c: Citizen, action: ContractAction, why: str) -> None:
    v = engine.village
    if isinstance(action, ProposeContract):
        k = Contract(
            id=f"deal-{len(v.contracts) + 1}",
            proposer=c.id,
            recipient=action.recipient_id,
            created_tick=v.tick,
            due_tick=action.due_tick,
            delivery=action.delivery.model_copy(),
            advance=action.advance.model_copy(),
        )
        v.contracts[k.id] = k
        record(engine, k, "pending", why)
        return
    k = v.contracts[action.contract_id]
    if isinstance(action, AnswerContract):
        if action.accept:
            engine._transfer(c, v.citizens[k.proposer], k.advance)
            k.accepted_tick = v.tick
        record(engine, k, "active" if action.accept else "declined", why)
    else:
        group = v.groups.get(k.store) if k.store is not None else None
        if group is not None:  # food owed to a group goes into its store
            c.inventory["food"] -= k.delivery.food
            group.store_food += k.delivery.food
        else:  # an ordinary promise, or a repayment to a group that no longer exists
            engine._transfer(c, v.citizens[k.recipient], k.delivery)
        record(engine, k, "kept", why)


def settle_due(engine: "VillageEngine") -> None:
    """Delivery is allowed through the last turn of the due tick."""
    for k in engine.village.open_contracts():
        if k.due_tick <= engine.village.tick:
            record(engine, k, "broken" if k.status == "active" else "expired")
