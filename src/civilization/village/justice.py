"""Telling and complaining (rules version 4): reports, accusations, responses, rulings.

The order of play is fixed. A villager who saw a theft is asked whether to tell the
group's leader, stay silent or confront the thief. A leader who knows food went missing
and has a suspect (named in a report, seen with their own eyes, or someone whose request
for help they refused) accuses them; the accused admits or denies; the leader rules; the
ruling is announced to everyone as a claim, while the theft itself stays hidden.

Nobody acts on more than they know: suspects and evidence come only from the leader's
own memories, never from the event log.
"""

from typing import TYPE_CHECKING, Literal

from civilization.village import contracts, groups
from civilization.village.dilemmas import Dilemma, Option
from civilization.village.events import Event
from civilization.village.model import Accusation, Citizen, Contract, Group, Items, Message

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine

FLOOR = 0.02  # every valid option keeps a chance: traits weight choices, never decide them
MOTIVE_DAYS = 2  # a refusal this recent gives the leader a suspect
BAR_DAYS = 3
REPAY_DAYS = 2
TRUSTED_WITNESS = 5  # the leader's trust in a witness at which a denial costs trust

Evidence = Literal["seen", "report", "motive"]


def _rel(engine: "VillageEngine", source: str, target: str) -> tuple[int, int]:
    rel = engine.relationships.get(source, target)
    return rel.trust, rel.affinity


# --- 1. the report dilemma ------------------------------------------------------------


def pose_report(engine: "VillageEngine", witness: str, theft: Event, group: Group) -> None:
    """Ask a villager who saw the act what to do about it (not the leader: they act)."""
    v = engine.village
    if witness == group.leader or theft.actor is None:
        return
    w, thief, leader = v.citizens[witness], v.citizens[theft.actor], v.citizens[group.leader]
    t = w.traits
    trust_leader, _ = _rel(engine, witness, leader.id)
    _, liking = _rel(engine, witness, thief.id)
    food = int(theft.data["food"])
    tell = t.fairness + trust_leader / 50 - t.loyalty * liking / 100
    silent = t.loyalty * max(0, liking) / 50 + (1 - t.risk_tolerance)
    options = [
        Option(
            id="tell_leader",
            text=f"Tell {leader.name}, who leads {group.name}, what you saw",
            weight=max(FLOOR, tell),
        ),
        Option(id="stay_silent", text="Say nothing", weight=max(FLOOR, silent)),
        Option(
            id="confront",
            text=f"Tell {thief.name} that you saw it",
            weight=max(FLOOR, t.risk_tolerance),
        ),
    ]
    context = [
        f"You saw {thief.name} take {food} food from the {group.name} store.",
        f"{leader.name} leads {group.name}.",
        f"Your view of {thief.name}: trust {_rel(engine, witness, thief.id)[0]}, "
        f"affinity {liking}.",
        f"Your trust in {leader.name}: {trust_leader}.",
    ]
    engine.pose(
        "report",
        witness,
        options,
        context,
        subject=thief.id,
        group=group.id,
        amount=food,
        about_event=theft.id,
    )


def report_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    group = engine.village.groups.get(d.group or "")
    if group is None:
        return "the group no longer exists"
    if d.subject not in engine.village.citizens:
        return "the thief is gone"
    if group.leader == d.citizen:
        return "you lead the group now"
    return None


def report_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    if option == "stay_silent":
        return
    v = engine.village
    group = v.groups[d.group or ""]
    thief = v.citizens[d.subject or ""]
    report: dict[str, int | str] = {
        "kind": "report" if option == "tell_leader" else "confront",
        "thief": thief.id,
        "group": group.id,
        "food": d.amount,
        "event": d.about_event or 0,
    }
    if option == "tell_leader":
        text = f"I saw {thief.name} take {d.amount} food from the {group.name} store."
        _send(engine, d.citizen, group.leader, text, report)
    else:
        text = f"I saw you take {d.amount} food from the {group.name} store."
        _send(engine, d.citizen, thief.id, text, report)


def _send(
    engine: "VillageEngine", sender: str, to: str, text: str, report: dict[str, int | str]
) -> None:
    v = engine.village
    msg = Message(
        id=v.next_message_id,
        sender=sender,
        recipient=to,
        text=text,
        sent_tick=v.tick,
        deliver_tick=v.tick + 1,
        report=report,
    )
    v.next_message_id += 1
    v.messages.append(msg)
    engine._log(
        "message_sent",
        sender,
        f'{v.citizens[sender].name} to {v.citizens[to].name}: "{text}"',
        target=to,
        summary=f"({report['kind']})",
        message_id=msg.id,
    )


# --- 2. accusation (code, not a choice) -------------------------------------------------


def consider(engine: "VillageEngine", group: Group) -> None:
    """The group's leader goes over the thefts from its store they know of and accuses a
    suspect for each one not yet acted on. A case without a suspect stays open."""
    v = engine.village
    leader = group.leader
    for theft_id, (food, suspect, evidence, source) in sorted(_cases(engine, group).items()):
        if theft_id in group.cases or suspect is None:
            continue
        group.cases.append(theft_id)
        _learn_of_loss(engine, group, theft_id, food)
        if suspect == leader:  # nobody rules on themselves
            complainer = v.citizens[source].name if source else "Someone"
            event = engine._log(
                "complaint_unheard",
                leader,
                f"{complainer}'s complaint against {v.citizens[leader].name}, who leads "
                f"{group.name}, went unheard.",
                target=source,
                group=group.id,
                food=food,
            )
            group.history.append(event.id)
            continue
        accused = v.citizens[suspect]
        event = engine._log(
            "accused",
            leader,
            f"{v.citizens[leader].name} accused {accused.name} of taking {food} food from "
            f"the {group.name} store.",
            target=suspect,
            group=group.id,
            food=food,
            evidence=evidence,
        )
        group.history.append(event.id)
        group.accusations[str(theft_id)] = Accusation(
            suspect=suspect, evidence=evidence, source=source, food=food
        )
        _pose_response(engine, accused, group, food, evidence, theft_id)


def _learn_of_loss(engine: "VillageEngine", group: Group, theft_id: int, food: int) -> None:
    """A leader told of a theft before visiting the store learns of the loss before
    accusing anyone, and will not discover the same loss again at the store."""
    if theft_id not in group.unseen_losses:
        return
    group.unseen_losses.remove(theft_id)
    leader = engine.village.citizens[group.leader]
    engine._log(
        "food_missing_noticed",
        leader.id,
        f"{leader.name} learned that {food} food is missing from the {group.name} store.",
        group=group.id,
        food=food,
    )


def _pinned(group: Group, theft_id: int) -> tuple[Evidence, str | None]:
    """The evidence and source as they stood at the accusation: a report that arrives
    later does not change a case already under way."""
    case = group.accusations.get(str(theft_id))
    return (case.evidence, case.source) if case is not None else ("motive", None)


Case = tuple[int, str | None, Evidence, str | None]  # food, suspect, evidence, source


def _cases(engine: "VillageEngine", group: Group) -> dict[int, Case]:
    """What the leader knows of each theft from the store, by theft event id: the
    strongest account wins (seen > report > motive)."""
    rank = {"seen": 3, "report": 2, "motive": 1}
    found: dict[int, Case] = {}
    mine = engine.memory.of(group.leader)
    for m in mine:
        d = m.details
        if d.get("group") != group.id:
            continue
        kind = d.get("evidence")
        if kind in ("saw_act", "saw_near", "discovered") and m.source_event_ids:
            theft_id = m.source_event_ids[0]
        elif kind == "reported":
            theft_id = int(d["theft_event"])
        else:
            continue
        food = int(d.get("food", 0))
        if kind == "saw_act":
            case: Case = (food, str(d["thief"]), "seen", None)
        elif kind == "reported":
            case = (food, str(d["thief"]), "report", str(d["source"]))
        else:
            case = (food, _motive_suspect(engine, group.leader, m.created_tick), "motive", None)
        old = found.get(theft_id)
        if old is None or rank[case[2]] > rank[old[2]] or (old[1] is None and case[1]):
            found[theft_id] = case
    return found


def _motive_suspect(engine: "VillageEngine", leader: str, learned: int) -> str | None:
    """Whoever the leader refused help most recently, within the last two days and
    before they learned the food was gone (their own memory of the refusal)."""
    v = engine.village
    window = MOTIVE_DAYS * v.rules.ticks_per_day
    for m in engine.memory.of(leader):  # newest first
        if (
            m.details.get("event_type") == "help_refused"
            and m.participants[:1] == [leader]
            and len(m.participants) == 2
            and m.created_tick <= learned
            and v.tick - m.created_tick <= window
            and m.participants[1] in v.citizens
        ):
            return m.participants[1]
    return None


# --- 3. the response dilemma ------------------------------------------------------------


def _pose_response(
    engine: "VillageEngine",
    accused: Citizen,
    group: Group,
    food: int,
    evidence: Evidence,
    theft_id: int,
) -> None:
    v = engine.village
    leader = v.citizens[group.leader]
    confronted = [
        m
        for m in engine.memory.of(accused.id)
        if "confronted_by" in m.details and m.details.get("theft_event") == theft_id
    ]
    took = _took(engine, accused.id, theft_id)
    if took:  # a thief weighs the truth by their honesty
        honesty = accused.traits.honesty
        admit = honesty + (0.5 if evidence == "report" and confronted else 0)
        deny = 1 - honesty
    else:  # an innocent villager has nothing to admit: denying is the honest answer
        admit, deny = FLOOR, 1.0
    options = [
        Option(id="admit", text="Admit taking the food", weight=max(FLOOR, admit)),
        Option(id="deny", text="Deny taking the food", weight=max(FLOOR, deny)),
    ]
    basis = {
        "seen": f"{leader.name} says they saw it.",
        "report": f"{leader.name} says someone saw you take it.",
        "motive": f"{leader.name} knows you were refused help recently.",
    }[evidence]
    context = [
        f"{leader.name}, who leads {group.name}, accuses you of taking {food} food from its store.",
        basis,
        "You took that food." if took else "You did not take that food.",
    ]
    for m in confronted[:1]:
        who = v.citizens[str(m.details["confronted_by"])].name
        context.append(f"{who} told you they saw you take it.")
    engine.pose(
        "response",
        accused.id,
        options,
        context,
        subject=leader.id,
        group=group.id,
        amount=food,
        about_event=theft_id,
    )


def _took(engine: "VillageEngine", cid: str, theft_id: int) -> bool:
    """Whether the villager remembers taking the food themselves (their own memory of the
    theft, not the event log)."""
    return any(
        m.details.get("event_type") == "food_stolen" and m.source_event_ids[:1] == [theft_id]
        for m in engine.memory.of(cid)
    )


def response_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    group = engine.village.groups.get(d.group or "")
    if group is None or group.leader != d.subject or group.leader == d.citizen:
        return "the leader who accused you no longer leads the group"
    return None


def response_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    v = engine.village
    group = v.groups[d.group or ""]
    accused, leader = v.citizens[d.citizen], v.citizens[group.leader]
    theft_id = d.about_event or 0
    if option == "admit":
        engine._log(
            "admitted",
            accused.id,
            f"{accused.name} admitted taking {d.amount} food from the {group.name} store.",
            target=leader.id,
            group=group.id,
            food=d.amount,
        )
    else:
        evidence, source = _pinned(group, theft_id)
        trusted = (
            evidence == "report"
            and source is not None
            and _rel(engine, leader.id, source)[0] >= TRUSTED_WITNESS
        )
        engine._log(
            "denied",
            accused.id,
            f"{accused.name} denied taking food from the {group.name} store.",
            target=leader.id,
            group=group.id,
            food=d.amount,
            lie=int(_thief_of(engine, theft_id) == accused.id),
            trusted_witness=int(trusted),
        )
    _pose_ruling(engine, group, accused, d.amount, theft_id, admitted=option == "admit")


def _thief_of(engine: "VillageEngine", event_id: int) -> str | None:
    """The truth, from the event log: only for the log itself (a denial's `lie`)."""
    event = next((e for e in reversed(engine.events) if e.id == event_id), None)
    return event.actor if event is not None else None


# --- 4. the ruling dilemma ----------------------------------------------------------------


def _pose_ruling(
    engine: "VillageEngine",
    group: Group,
    suspect: Citizen,
    food: int,
    theft_id: int,
    admitted: bool,
) -> None:
    v = engine.village
    leader = v.citizens[group.leader]
    evidence, source = _pinned(group, theft_id)
    options = ruling_options(engine, group, suspect, food, evidence, admitted)
    account = {
        "seen": f"You saw {suspect.name} take it.",
        "report": (
            f"{v.citizens[source].name} told you they saw {suspect.name} take it."
            if source
            else f"Someone told you they saw {suspect.name} take it."
        ),
        "motive": f"You refused {suspect.name} help recently; that was your only reason to "
        "suspect them.",
    }[evidence]
    trust, _ = _rel(engine, leader.id, suspect.id)
    context = [
        f"{food} food went missing from the {group.name} store, which you lead.",
        account,
        f"{suspect.name} {'admitted' if admitted else 'denied'} it.",
        f"Your trust in {suspect.name}: {trust}.",
    ]
    if suspect.id in group.members:
        context.append(f"{suspect.name} is a member of {group.name}.")
    engine.pose(
        "ruling",
        leader.id,
        options,
        context,
        subject=suspect.id,
        group=group.id,
        amount=food,
        about_event=theft_id,
    )


def ruling_options(
    engine: "VillageEngine",
    group: Group,
    suspect: Citizen,
    food: int,
    evidence: Evidence,
    admitted: bool,
) -> list[Option]:
    """At most four: forgive (after an admission) or take no action (after a denial),
    repay, bar, and expel for a member. Strong evidence (seen, report) favours repay and
    bar; suspicion alone favours forgiving or no action. Fairness raises repay over
    expel; the leader's trust in the suspect lowers every punishment."""
    leader = engine.village.citizens[group.leader]
    fairness = leader.traits.fairness
    trust, _ = _rel(engine, leader.id, suspect.id)
    strong = evidence != "motive"
    harsh = min(2.0, max(0.2, 1 - trust / 50))
    mercy = min(2.0, max(0.2, 1 + trust / 50))
    options = []
    if admitted:
        weight = (0.4 if strong else 1.0) * mercy
        options.append(Option(id="forgive", text=f"Forgive {suspect.name}", weight=weight))
    else:
        weight = (0.2 if strong else 1.0) * mercy
        options.append(
            Option(id="no_action", text="Take no action: there is not enough proof", weight=weight)
        )
    options.append(
        Option(
            id="repay",
            text=f"Order {suspect.name} to repay {food} food to the store within two days",
            weight=(1.0 if strong else 0.3) * (0.5 + fairness) * harsh,
        )
    )
    options.append(
        Option(
            id="bar",
            text=f"Bar {suspect.name} from the store for three days",
            weight=(0.8 if strong else 0.2) * harsh,
        )
    )
    if suspect.id in group.members:
        options.append(
            Option(
                id="expel",
                text=f"Expel {suspect.name} from {group.name}",
                weight=(0.4 if strong else 0.1) * (1.5 - fairness) * harsh,
            )
        )
    for o in options:
        o.weight = max(FLOOR, o.weight)
    return options


def ruling_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    v = engine.village
    group = v.groups.get(d.group or "")
    if group is None or group.leader != d.citizen:
        return "you no longer lead the group"
    if d.subject not in v.citizens:
        return "the accused is gone"
    return None


# --- 5. consequences ------------------------------------------------------------------------

RULING_TEXT = {
    "forgive": "forgave {s} over food missing from the store",
    "no_action": "took no action against {s} over food missing from the store",
    "repay": "ordered {s} to repay {n} food to the store",
    "bar": "barred {s} from the store for three days",
    "expel": "expelled {s} from the group",
}


def ruling_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    v = engine.village
    group = v.groups[d.group or ""]
    leader, suspect = v.citizens[d.citizen], v.citizens[d.subject or ""]
    if option == "expel" and suspect.id not in group.members:
        engine.expire(d, f"{suspect.name} is no longer a member of {group.name}.")
        return
    what = RULING_TEXT[option].format(s=suspect.name, n=d.amount)
    event = engine._log(
        "ruling_announced",
        leader.id,
        f"{leader.name}, who leads {group.name}, {what}.",
        target=suspect.id,
        ruling=option,
        group=group.id,
    )
    group.history.append(event.id)
    tpd = v.rules.ticks_per_day
    if option == "repay":
        k = Contract(
            id=f"deal-{len(v.contracts) + 1}",
            proposer=suspect.id,
            recipient=leader.id,
            delivery=Items(food=d.amount),
            advance=Items(),
            created_tick=v.tick,
            due_tick=v.tick + REPAY_DAYS * tpd,
            accepted_tick=v.tick,
            store=group.id,
        )
        v.contracts[k.id] = k
        contracts.record(engine, k, "active", f"Repayment ruled by {leader.name}.")
    elif option == "bar":
        group.barred[suspect.id] = v.tick + BAR_DAYS * tpd
    elif option == "expel":
        groups.set_membership(v, suspect.id, None)


# --- engine hooks -----------------------------------------------------------------------------


def after_theft(engine: "VillageEngine", theft: Event, seen: list[tuple[str, str]]) -> None:
    """Witnesses who saw the act are asked what to do; a leader who saw anything thinks
    it over at once."""
    group = engine.village.groups[str(theft.data["group"])]
    for cid, evidence in seen:
        if evidence == "saw_act":
            pose_report(engine, cid, theft, group)
    if group.leader in {cid for cid, _ in seen}:
        consider(engine, group)


def after_delivery(engine: "VillageEngine", delivered: list[Message]) -> None:
    """A leader who was just told of a theft from their store thinks it over."""
    v = engine.village
    for m in delivered:
        if m.report and m.report.get("kind") == "report":
            group = v.groups.get(str(m.report["group"]))
            if group is not None and group.leader == m.recipient:
                consider(engine, group)
