"""Clan politics, with separate records for events, testimony and beliefs."""

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine
    from civilization.village.events import Event
    from civilization.village.model import Citizen

Stance = Literal["believes", "unsure", "disbelieves"]


class Incident(BaseModel):
    tick: int
    cause: Literal["storm", "theft"]
    location: str
    witnesses: list[str]
    food_lost: int
    responsible: str | None = None


class Reception(BaseModel):
    tick: int
    speaker: str
    listener: str


class Claim(BaseModel):
    incident: int
    author: str
    tick: int
    accused: str | None = None  # None attributes the damage to weather.
    wording: Literal["standard", "suspected", "exaggerated", "withdrawal"] = "standard"
    derived_from: int | None = None
    intent: Literal["report", "suspect", "mislead"] = "report"
    receptions: list[Reception] = Field(default_factory=list)


class War(BaseModel):
    started: int
    declared_by: str
    reason: str
    goal: str
    ended: int | None = None


class Dispute(BaseModel):
    location: str
    tension: int = 20
    demands: list[str] = Field(default_factory=list)
    wars: list[War] = Field(default_factory=list)
    truce_until: int = 0
    peace_offer: str | None = None
    pact_offer: str | None = None
    defense_pact: str | None = None
    pact_response: Literal["honored", "refused"] | None = None
    rejected: list[str] = Field(default_factory=list)
    control_until: int = 0
    governance: dict[str, Literal["leader", "vote", "council"]] = Field(default_factory=dict)
    ballots: dict[str, dict[str, bool]] = Field(default_factory=dict)
    duties: dict[str, Literal["guard", "escort", "refuse"]] = Field(default_factory=dict)
    peace_terms: Literal["shared access", "compensation", "restore trade"] = "shared access"
    nonaggression_offer: str | None = None
    nonaggression_until: int = 0
    public_pressure: int = 0
    last_diplomacy_tick: int = 0

    @property
    def war(self) -> War | None:
        if self.wars and self.wars[-1].ended is None:
            return self.wars[-1]
        return None

    exhaustion: dict[str, int] = Field(default_factory=dict)
    controller: str | None = None
    agreements: list[dict] = Field(default_factory=list)
    injury_until: dict[str, int] = Field(default_factory=dict)


class ClanPolitics(BaseModel):
    membership: dict[str, str] = Field(default_factory=dict)
    leaders: dict[str, str] = Field(default_factory=dict)
    incidents: list[Incident] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    withheld: list[int] = Field(default_factory=list)
    findings: list[dict] = Field(default_factory=list)
    dispute: Dispute | None = None


def start(engine: "VillageEngine") -> None:
    village = engine.village
    if village.first_contact:
        raise ValueError("Relations begin when residents of both settlements meet.")
    if village.politics.dispute is not None:
        raise ValueError("Clan politics is already active.")
    if len(village.citizens) < 3:
        raise ValueError("At least three citizens are needed.")
    forest = next((b for b in village.buildings.values() if b.kind == "forest"), None)
    if forest is None:
        raise ValueError("A forest is needed for the resource dispute.")
    ids = list(village.citizens)
    members = {cid: ("Hill" if index % 3 == 2 else "Riverside") for index, cid in enumerate(ids)}
    if len(ids) >= 5:
        members[ids[-1]] = "Meadow"
    village.politics = ClanPolitics(
        membership=members,
        leaders={
            clan: next(cid for cid in ids if members[cid] == clan)
            for clan in dict.fromkeys(members.values())
        },
        dispute=Dispute(location=forest.id),
    )
    engine._log("clans_formed", None, f"Riverside and Hill both seek access to {forest.name}.")


def storm_damage(engine: "VillageEngine") -> None:
    village = engine.village
    politics = village.politics
    if politics.dispute is None:
        return
    store = next((b for b in village.buildings.values() if b.kind == "market"), None)
    if store is None:
        return
    x, y = store.door
    witnesses = [c.id for c in village.citizens.values() if abs(c.x - x) + abs(c.y - y) <= 3]
    world = village.first_contact
    region = world.territory(x) if world else None
    if world and region:
        supply = world.settlements[region]
        lost = min(supply.pantry, 4)
        supply.pantry -= lost
    else:
        lost = min(village.pantry, 4)
        village.pantry -= lost
    politics.incidents.append(
        Incident(
            tick=village.tick,
            cause="storm",
            location=store.id,
            witnesses=witnesses,
            food_lost=lost,
        )
    )
    engine._log("clan_incident", None, f"The food store was damaged. {lost} pantry food was lost.")


def label(claim: Claim) -> str:
    if claim.wording == "withdrawal":
        return "I withdraw my accusation."
    if claim.intent == "report" and claim.accused:
        return f"I saw members of {claim.accused} take supplies."
    if claim.wording == "exaggerated":
        return f"{claim.accused} destroyed all our supplies."
    if claim.wording == "suspected":
        return f"I suspect {claim.accused} took or damaged supplies."
    if claim.accused:
        return f"{claim.accused} damaged the food store."
    return "The storm damaged the food store."


def knows(claim: Claim, citizen: str) -> bool:
    return citizen == claim.author or any(r.listener == citizen for r in claim.receptions)


def belief(engine: "VillageEngine", citizen: str, claim: Claim) -> Stance | None:
    if not knows(claim, citizen):
        return None
    politics = engine.village.politics
    incident = politics.incidents[claim.incident]
    if citizen in incident.witnesses:
        return (
            "believes"
            if claim.accused == incident.responsible and claim.wording != "exaggerated"
            else "disbelieves"
        )

    def confidence(account: Claim) -> int:
        if citizen == account.author:
            return 24
        return max(
            (
                engine.relationships.get(citizen, r.speaker).trust
                + 12 * (politics.membership.get(citizen) == politics.membership.get(r.speaker))
                for r in account.receptions
                if r.listener == citizen
            ),
            default=-100,
        )

    opposing = max(
        (
            confidence(other)
            for other in politics.claims
            if other.incident == claim.incident and other.accused != claim.accused
        ),
        default=0,
    )
    corroboration = len({r.speaker for r in claim.receptions if r.listener == citizen}) > 1
    score = confidence(claim) - max(0, opposing) + 5 * corroboration
    if claim.wording == "suspected":
        score -= 5
    if any(
        other.wording == "withdrawal"
        and other.derived_from is not None
        and politics.claims[other.derived_from] is claim
        and knows(other, citizen)
        for other in politics.claims
    ):
        score -= 30
    if claim.accused == politics.membership.get(citizen):
        score -= 10
    return "believes" if score >= 10 else "disbelieves" if score <= -10 else "unsure"


def publish(
    engine: "VillageEngine",
    author: str,
    incident: int,
    accused: str | None,
    wording: Literal["standard", "suspected", "exaggerated", "withdrawal"] = "standard",
    derived_from: int | None = None,
    intent: Literal["report", "suspect", "mislead"] = "report",
) -> None:
    village = engine.village
    claim = Claim(
        incident=incident,
        author=author,
        tick=village.tick,
        accused=accused,
        wording=wording,
        derived_from=derived_from,
        intent=intent,
    )
    village.politics.claims.append(claim)
    engine._log("clan_announcement", author, f"{engine._name(author)}: “{label(claim)}”")
    for listener in village.citizens:
        if listener != author and village.distance(author, listener) <= 5:
            claim.receptions.append(Reception(tick=village.tick, speaker=author, listener=listener))


def share(engine: "VillageEngine") -> None:
    village = engine.village
    # At most one conversation per tick. Contradictory accounts travel independently.
    for claim in reversed(village.politics.claims):
        for speaker in village.citizens:
            if belief(engine, speaker, claim) != "believes":
                continue
            for listener in village.citizens:
                heard = [r for r in claim.receptions if r.listener == listener]
                if (
                    listener == claim.author
                    or len(heard) >= 2
                    or any(r.speaker == speaker for r in heard)
                    or village.distance(speaker, listener) > 2
                ):
                    continue
                if (
                    not heard
                    and claim.accused
                    and claim.derived_from is None
                    and speaker != claim.author
                    and village.tick % 7 == 0
                    and not any(
                        c.derived_from == village.politics.claims.index(claim)
                        for c in village.politics.claims
                    )
                ):
                    variant = Claim(
                        incident=claim.incident,
                        author=speaker,
                        tick=village.tick,
                        accused=claim.accused,
                        wording="exaggerated",
                        derived_from=village.politics.claims.index(claim),
                    )
                    village.politics.claims.append(variant)
                    claim = variant
                claim.receptions.append(
                    Reception(
                        tick=village.tick,
                        speaker=speaker,
                        listener=listener,
                    )
                )
                engine._log(
                    "clan_rumor",
                    speaker,
                    f"{engine._name(speaker)} shared: “{label(claim)}”",
                    target=listener,
                )
                return


def position(engine: "VillageEngine", citizen: str) -> str:
    politics = engine.village.politics
    clan = politics.membership.get(citizen)
    dispute = politics.dispute
    if dispute is None:
        return "uncertain"
    citizen_state = engine.village.citizens[citizen]
    tolerance = 35 + citizen_state.count("food")
    if dispute.duties.get(citizen) == "refuse":
        return "opposes"
    if dispute.war and dispute.exhaustion.get(clan or "", 0) >= tolerance:
        return "opposes"
    friends = [
        engine.relationships.get(citizen, cid).affinity
        for cid, member in politics.membership.items()
        if member != clan
    ]
    if max(friends, default=0) >= 25:
        return "opposes"
    if engine.village.first_contact:
        world = engine.village.first_contact
        perceived_threat = any(
            world.residents.get(peer) != clan and relation.trust <= -12
            for peer, relation in engine.relationships.toward(citizen).items()
        )
        if perceived_threat and citizen_state.traits.risk_tolerance >= 0.5:
            return "supports"
    claims = (c for c in politics.claims if c.accused and c.accused != clan)
    opinions = [belief(engine, citizen, claim) for claim in claims]
    if "believes" in opinions:
        return "supports"
    return "opposes" if "disbelieves" in opinions else "uncertain"


def daily(engine: "VillageEngine") -> None:
    village = engine.village
    politics = village.politics
    dispute = politics.dispute
    if dispute is None:
        return
    settle_recovery(engine)
    for index, incident in enumerate(politics.incidents):
        claims = [c for c in politics.claims if c.incident == index]
        if (
            not claims
            and index not in politics.withheld
            and (village.tick >= incident.tick + village.rules.ticks_per_day)
        ):
            leader = politics.leaders["Riverside"]
            accused = incident.responsible if leader in incident.witnesses else "Hill"
            publish(
                engine,
                leader,
                index,
                accused,
                intent="report" if leader in incident.witnesses else "suspect",
            )
        elif (
            claims and village.tick >= claims[0].tick + village.rules.ticks_per_day
        ) or index in politics.withheld:
            witness = next(
                (
                    cid
                    for cid in incident.witnesses
                    if not any(c.author == cid and c.intent == "report" for c in claims)
                ),
                None,
            )
            if witness is not None:
                publish(engine, witness, index, incident.responsible)
    support = sum(position(engine, cid) == "supports" for cid in politics.membership)
    pressure = min(support * 8, 30)
    dispute.tension = min(100, max(0, dispute.tension + pressure - dispute.public_pressure))
    dispute.public_pressure = pressure
    routine_diplomacy(engine)
    if not dispute.war or dispute.truce_until > village.tick:
        return
    if max(dispute.exhaustion.values(), default=0) >= 70:
        conclude(engine, "exhaustion")
        return
    for clan in ("Riverside", "Hill"):
        guards = [
            village.citizens[cid]
            for cid, member in politics.membership.items()
            if member == clan
            and (
                dispute.duties.get(cid) in {"guard", "escort"}
                or position(engine, cid) == "supports"
            )
            and dispute.injury_until.get(cid, 0) <= village.tick
        ]
        supplied = [c for c in guards if c.count("food") > village.rules.daily_food]
        for guard in supplied:
            guard.inventory["food"] -= 1
        dispute.exhaustion[clan] = min(
            100,
            dispute.exhaustion.get(clan, 0) + 8 + len(guards) - len(supplied),
        )
        engine._log("clan_cost", None, f"{clan} spent {len(supplied)} food on guards.")


class ClanOrder(BaseModel):
    action: Literal[
        "start",
        "demand",
        "reject",
        "declare",
        "contest",
        "peace",
        "accept",
        "ceasefire",
        "investigate",
        "pact",
        "mediate",
        "honor",
        "refuse",
        "governance",
        "vote",
        "reject_offer",
        "counteroffer",
        "challenge",
        "apologize",
        "guard",
        "escort",
        "stand_down",
        "leave",
        "contribute",
        "repair",
        "nonaggression",
        "supply",
        "site",
        "leadership",
    ]
    clan: Literal["Riverside", "Hill", "Meadow"] = "Riverside"
    claim: int = Field(default=0, ge=0)
    citizen: str | None = None
    site: str | None = None
    governance: Literal["leader", "vote", "council"] = "leader"
    approve: bool = True
    term: Literal["shared access", "compensation", "restore trade"] = "shared access"
    resource: Literal["food", "wood", "stone"] = "food"


def order(engine: "VillageEngine", request: ClanOrder) -> None:
    if request.action == "start":
        start(engine)
        return
    village = engine.village
    politics = village.politics
    dispute = politics.dispute
    if dispute is None:
        raise ValueError("Start clan politics first.")
    clan = request.clan
    if clan not in politics.leaders:
        raise ValueError("That clan has not formed.")
    if apply_civic_order(engine, request):
        return
    if clan == "Meadow" and request.action not in {
        "investigate",
        "pact",
        "mediate",
        "honor",
        "refuse",
    }:
        raise ValueError("Meadow is neutral in the dispute.")
    other = "Hill" if clan == "Riverside" else "Riverside"
    actor = politics.leaders[clan]
    location = village.buildings[dispute.location]
    match request.action:
        case "demand":
            if clan in dispute.demands or dispute.war:
                raise ValueError("A demand is already pending or the clans are at war.")
            dispute.demands.append(clan)
            dispute.ballots.pop(clan, None)
            dispute.tension = min(100, dispute.tension + 20)
            dispute.last_diplomacy_tick = village.tick
            engine._log("clan_demand", actor, f"{clan} demanded access to {location.name}.")
        case "reject":
            if other not in dispute.demands or other in dispute.rejected or dispute.war:
                raise ValueError("The other clan must have an unanswered demand.")
            dispute.rejected.append(other)
            dispute.tension = min(100, dispute.tension + 15)
            dispute.last_diplomacy_tick = village.tick
            engine._log("clan_rejected", actor, f"{clan} rejected {other}'s demand.")
        case "declare":
            if dispute.war or dispute.tension < 55 or clan not in dispute.rejected:
                raise ValueError("A declaration requires high tension and a rejected demand.")
            if dispute.nonaggression_until > village.tick:
                raise ValueError("A nonaggression agreement is in force.")
            if not declaration_approved(engine, clan):
                raise ValueError("The clan has not approved the declaration.")
            dispute.exhaustion.clear()
            dispute.duties.clear()
            dispute.pact_response = None
            dispute.truce_until = 0
            dispute.peace_offer = None
            dispute.wars.append(
                War(
                    started=village.tick,
                    declared_by=clan,
                    reason="rejected access demand",
                    goal=f"Secure access to {location.name}",
                )
            )
            engine._log(
                "clan_war",
                actor,
                f"{clan} declared war over its unmet demand for access to {location.name}.",
            )
        case "contest":
            if not dispute.war or dispute.truce_until > village.tick:
                raise ValueError("A confrontation requires an active war without a ceasefire.")
            participants = {name: contenders(engine, name) for name in (clan, other)}
            if not participants[clan]:
                raise ValueError("No willing, uninjured members near the disputed location.")
            strength = {
                name: sum(
                    1 + (c.count("food") > 0) + (dispute.duties.get(c.id) == "guard") for c in group
                )
                for name, group in participants.items()
            }
            winner = clan if strength[clan] > strength[other] else other
            loser = other if winner == clan else clan
            dispute.controller = winner
            dispute.last_diplomacy_tick = village.tick
            dispute.control_until = village.tick + village.rules.ticks_per_day
            if participants[loser]:
                citizen = participants[loser][0]
                dispute.injury_until[citizen.id] = village.tick + village.rules.ticks_per_day
                if citizen.count("food"):
                    citizen.inventory["food"] -= 1
                    captor = participants[winner][0]
                    captor.inventory["food"] += 1
                    politics.incidents.append(
                        Incident(
                            tick=village.tick,
                            cause="theft",
                            location=location.id,
                            food_lost=1,
                            responsible=winner,
                            witnesses=[c.id for group in participants.values() for c in group],
                        )
                    )
            engine._log(
                "clan_contest", actor, f"{loser} retreated. {winner} controls {location.name}."
            )
        case "peace" | "ceasefire":
            if not dispute.demands and not dispute.war:
                raise ValueError("There is no demand or war to settle.")
            if request.action == "ceasefire" and not dispute.war:
                raise ValueError("A ceasefire requires an ongoing war.")
            if dispute.peace_offer:
                raise ValueError("There is already an offer awaiting a response.")
            dispute.peace_offer = f"{clan}:{request.action}"
            dispute.peace_terms = request.term
            dispute.last_diplomacy_tick = village.tick
            engine._log("clan_offer", actor, f"{clan} proposed {request.action}.")
        case "accept":
            if not dispute.peace_offer or dispute.peace_offer.startswith(f"{clan}:"):
                raise ValueError("Only the other side can accept this offer.")
            _, term = dispute.peace_offer.split(":")
            if term == "ceasefire":
                dispute.truce_until = village.tick + village.rules.ticks_per_day
                dispute.peace_offer = None
                dispute.controller = None
                record_agreement(engine, "one-day ceasefire")
                engine._log("clan_ceasefire", actor, "The clans agreed to a one-day ceasefire.")
            else:
                conclude(engine, "negotiation", clan)
        case "pact":
            if dispute.defense_pact or dispute.war or "Meadow" not in politics.leaders:
                raise ValueError("A pact requires an available neutral clan and peacetime.")
            if clan == "Meadow":
                if not dispute.pact_offer:
                    raise ValueError("There is no pact offer to accept.")
                dispute.defense_pact = dispute.pact_offer
                dispute.pact_offer = None
                record_agreement(engine, f"Meadow defense pact with {dispute.defense_pact}")
            else:
                dispute.pact_offer = clan
            engine._log("clan_pact", actor, f"{clan} supported a defense pact.")
        case "honor" | "refuse":
            war = dispute.war
            if (
                clan != "Meadow"
                or not war
                or not dispute.defense_pact
                or dispute.defense_pact == war.declared_by
                or dispute.pact_response
            ):
                raise ValueError("Meadow has no unanswered defensive obligation.")
            if request.action == "honor":
                defender = village.citizens[politics.leaders[dispute.defense_pact]]
                envoy = village.citizens[actor]
                if envoy.count("food") <= village.rules.daily_food:
                    raise ValueError("Meadow needs spare food to honor the supply pledge.")
                envoy.inventory["food"] -= 1
                defender.inventory["food"] += 1
                dispute.pact_response = "honored"
            else:
                dispute.pact_response = "refused"
                dispute.tension = min(100, dispute.tension + 5)
            engine._log("clan_alliance", actor, f"Meadow {dispute.pact_response} its promise.")
        case "mediate":
            if clan != "Meadow" or dispute.defense_pact or not dispute.peace_offer:
                raise ValueError("An unaffiliated mediator needs an outstanding peace offer.")
            offerer, term = dispute.peace_offer.split(":")
            if term != "peace":
                raise ValueError("Only a peace offer can be mediated.")
            recipient = "Hill" if offerer == "Riverside" else "Riverside"
            if position(engine, politics.leaders[recipient]) == "supports":
                raise ValueError("The other leader still supports continuing the dispute.")
            conclude(engine, "Meadow mediation", recipient)
        case "investigate":
            investigate(engine, actor, request.claim)


def record_agreement(engine: "VillageEngine", term: str) -> None:
    dispute = engine.village.politics.dispute
    assert dispute is not None
    dispute.agreements.append(
        {
            "tick": engine.village.tick,
            "term": term,
            "location": dispute.location,
            "fulfilled": True,
        }
    )


def conclude(engine: "VillageEngine", reason: str, payer_clan: str | None = None) -> None:
    dispute = engine.village.politics.dispute
    assert dispute is not None
    if dispute.war:
        dispute.war.ended = engine.village.tick
    term = dispute.peace_terms if payer_clan else "shared access"
    offerer = dispute.peace_offer.split(":")[0] if dispute.peace_offer else None
    record_agreement(engine, term)
    if term == "restore trade":
        dispute.tension = max(0, dispute.tension - 5)
    if term == "compensation" and payer_clan and offerer:
        leaders = engine.village.politics.leaders
        dispute.agreements[-1].update(
            fulfilled=False,
            payer=leaders[payer_clan],
            recipient=leaders[offerer],
        )
        settle_recovery(engine)
    dispute.ballots.clear()
    dispute.duties.clear()
    dispute.demands.clear()
    dispute.rejected.clear()
    dispute.peace_offer = None
    dispute.last_diplomacy_tick = engine.village.tick
    dispute.controller = None
    dispute.tension = max(10, dispute.tension - 30)
    engine._log("clan_peace", None, f"The clans agreed to share the disputed site after {reason}.")


def investigate(engine: "VillageEngine", actor: str, index: int) -> None:
    village = engine.village
    politics = village.politics
    if index >= len(politics.claims):
        raise ValueError("Select an existing claim.")
    claim = politics.claims[index]
    if not knows(claim, actor):
        raise ValueError("The investigator has not heard that claim.")
    statements = [
        c
        for c in politics.claims
        if c.incident == claim.incident
        and c.intent == "report"
        and c.author in politics.incidents[c.incident].witnesses
        and knows(c, actor)
    ]
    support = claim.wording != "exaggerated" and any(c.accused == claim.accused for c in statements)
    contradict = any(
        c.accused != claim.accused or claim.wording == "exaggerated" for c in statements
    )
    result = (
        "supported"
        if support and not contradict
        else "contradicted"
        if contradict and not support
        else "inconclusive"
    )
    if any(
        f["claim"] == index and f["actor"] == actor and f["result"] == result
        for f in politics.findings
    ):
        raise ValueError("There is no new evidence for this investigation.")
    politics.findings.append(
        {
            "claim": index,
            "actor": actor,
            "tick": village.tick,
            "result": result,
            "statements": [c.author for c in statements],
            "listeners": [
                cid for cid in village.citizens if cid == actor or village.distance(cid, actor) <= 5
            ],
        }
    )
    if result == "contradicted" and politics.dispute:
        politics.dispute.tension = max(0, politics.dispute.tension - 15)
    engine._log(
        "clan_investigation",
        actor,
        f"Investigation finding: {result}.",
        target=claim.author,
        claim=index,
        finding=result,
    )


def citizen_view(engine: "VillageEngine", citizen: str) -> dict:
    politics = engine.village.politics
    return {
        "clan": politics.membership.get(citizen),
        "position": position(engine, citizen),
        "duty": politics.dispute.duties.get(citizen) if politics.dispute else None,
        "injured": bool(
            politics.dispute and politics.dispute.injury_until.get(citizen, 0) > engine.village.tick
        ),
        "dispute": {
            "location": politics.dispute.location,
            "tension": politics.dispute.tension,
            "at_war": politics.dispute.war is not None,
            "own_exhaustion": politics.dispute.exhaustion.get(
                politics.membership.get(citizen, ""),
                0,
            ),
        }
        if politics.dispute
        else None,
        "findings": [
            {
                "text": label(politics.claims[f["claim"]]),
                "result": f["result"],
                "investigator": f["actor"],
                "tick": f["tick"],
            }
            for f in politics.findings
            if citizen in f.get("listeners", [f["actor"]])
        ],
        "firsthand": [
            i.model_dump(exclude={"witnesses"})
            for i in politics.incidents
            if citizen in i.witnesses
        ],
        "claims": [
            {
                "text": label(c),
                "stance": belief(engine, citizen, c),
                "author": c.author,
                "sources": [
                    r.model_dump(exclude={"listener"})
                    for r in c.receptions
                    if r.listener == citizen
                ],
            }
            for c in politics.claims
            if knows(c, citizen)
        ],
    }


def observer_view(engine: "VillageEngine") -> dict:
    politics = engine.village.politics
    if politics.dispute is None:
        return {}
    return politics.model_dump() | {
        "at_war": politics.dispute.war is not None,
        "declaration_approved": {
            clan: declaration_approved(engine, clan) for clan in politics.leaders
        },
        "voters": {
            clan: eligible_voters(engine, clan)
            for clan in politics.leaders
            if politics.dispute.governance.get(clan, "leader") != "leader"
        },
        "speech": next(
            (
                event.model_dump()
                for event in reversed(engine.events[-60:])
                if event.tick >= engine.village.tick - 3
                and event.type in {"clan_announcement", "clan_rumor"}
            ),
            None,
        ),
        "claims": [
            c.model_dump()
            | {
                "text": label(c),
                "beliefs": {
                    cid: belief(engine, cid, c) for cid in engine.village.citizens if knows(c, cid)
                },
            }
            for c in politics.claims
        ],
    }


def statement_options(engine: "VillageEngine", citizen: str) -> dict[int, list[str]]:
    politics = engine.village.politics
    if not politics.dispute:
        return {}
    options = {}
    for index, incident in enumerate(politics.incidents):
        claims = [c for c in politics.claims if c.incident == index]
        if citizen in incident.witnesses and not any(
            c.author == citizen and c.accused is None for c in claims
        ):
            options[index] = ["testify"]
        if (
            citizen == politics.leaders["Riverside"]
            and not claims
            and index not in politics.withheld
        ):
            choices = (
                ["testify", "mislead"]
                if citizen in incident.witnesses and incident.responsible != "Hill"
                else ["testify"]
                if citizen in incident.witnesses
                else ["accuse", "suspect"]
            )
            options[index] = [*choices, "withhold"]
    return options


def apply_statement(engine: "VillageEngine", citizen: str, incident: int, statement: str) -> None:
    if statement == "withhold":
        engine.village.politics.withheld.append(incident)
        engine._log("clan_withheld", citizen, "The leader reserved judgment on the store damage.")
    else:
        actual = engine.village.politics.incidents[incident]
        accused = actual.responsible if statement == "testify" else "Hill"
        publish(
            engine,
            citizen,
            incident,
            accused,
            wording="suspected" if statement == "suspect" else "standard",
            intent={
                "accuse": "mislead" if citizen in actual.witnesses else "suspect",
                "suspect": "suspect",
                "mislead": "mislead",
            }.get(statement, "report"),
        )


def observe_exchange(engine: "VillageEngine", event: "Event") -> None:
    politics = engine.village.politics
    dispute = politics.dispute
    if dispute is None or not event.actor or not event.target:
        return
    clans = {politics.membership.get(event.actor), politics.membership.get(event.target)}
    if clans != {"Riverside", "Hill"}:
        return
    if event.type in {"trade_accepted", "contract_kept"}:
        dispute.tension = max(0, dispute.tension - 3)
    if event.type == "contract_broken":
        dispute.tension = min(100, dispute.tension + 10)


def contenders(engine: "VillageEngine", clan: str) -> list["Citizen"]:
    village = engine.village
    politics = village.politics
    dispute = politics.dispute
    assert dispute
    door = village.buildings[dispute.location].door
    return [
        c
        for cid, c in village.citizens.items()
        if politics.membership.get(cid) == clan
        and abs(c.x - door[0]) + abs(c.y - door[1]) <= 3
        and dispute.injury_until.get(cid, 0) <= village.tick
        and position(engine, cid) != "opposes"
    ]


def diplomacy_options(engine: "VillageEngine", citizen: str) -> list[str]:
    politics = engine.village.politics
    dispute = politics.dispute
    clan = politics.membership.get(citizen)
    if not dispute or clan not in ("Riverside", "Hill") or politics.leaders[clan] != citizen:
        return []
    other = "Hill" if clan == "Riverside" else "Riverside"
    offers = []
    if dispute.peace_offer:
        if dispute.peace_offer.startswith(f"{other}:"):
            offers.append("accept")
    elif dispute.war:
        offers.extend(("peace", "ceasefire"))
    if (
        engine.village.first_contact
        and dispute.war
        and dispute.truce_until <= engine.village.tick
        and dispute.controller != clan
        and contenders(engine, clan)
    ):
        offers.append("contest")
    elif dispute.demands:
        offers.append("peace")
    if not dispute.war:
        if clan not in dispute.demands and position(engine, citizen) == "supports":
            offers.append("demand")
        if other in dispute.demands and other not in dispute.rejected:
            offers.append("reject")
        if (
            clan in dispute.rejected
            and dispute.tension >= 55
            and dispute.nonaggression_until <= engine.village.tick
            and declaration_approved(engine, clan)
        ):
            offers.append("declare")
    return offers


def apply_diplomacy(engine: "VillageEngine", citizen: str, choice: str) -> None:
    clan = engine.village.politics.membership[citizen]
    order(engine, ClanOrder.model_validate({"action": choice, "clan": clan}))


def eligible_voters(engine: "VillageEngine", clan: str) -> list[str]:
    politics = engine.village.politics
    dispute = politics.dispute
    assert dispute
    members = [cid for cid, member in politics.membership.items() if member == clan]
    if dispute.governance.get(clan) == "council":
        peers = tuple(members)
        leader = politics.leaders[clan]
        members.sort(
            key=lambda cid: (
                cid != leader,
                -sum(engine.relationships.get(peer, cid).respect for peer in peers),
                cid,
            )
        )
        return members[:3]
    return members


def declaration_approved(engine: "VillageEngine", clan: str) -> bool:
    dispute = engine.village.politics.dispute
    assert dispute
    if dispute.governance.get(clan, "leader") == "leader":
        return True
    ballots = dispute.ballots.get(clan, {})
    voters = eligible_voters(engine, clan)
    return sum(ballots.get(cid, False) for cid in voters) > len(voters) // 2


def apply_civic_order(engine: "VillageEngine", request: ClanOrder) -> bool:
    village = engine.village
    politics = village.politics
    dispute = politics.dispute
    assert dispute
    clan = request.clan
    actor = request.citizen or politics.leaders[clan]
    action = request.action
    if politics.membership.get(actor) != clan:
        raise ValueError("Choose a citizen from the represented clan.")
    other = "Hill" if clan == "Riverside" else "Riverside"
    match action:
        case "site":
            site = village.buildings.get(request.site or "")
            if (
                not site
                or site.kind not in {"forest", "farm", "quarry"}
                or dispute.demands
                or dispute.war
                or clan == "Meadow"
            ):
                raise ValueError("Choose a resource site while there is no outstanding dispute.")
            dispute.location = site.id
            dispute.tension = min(100, dispute.tension + 5)
            engine._log(
                "clan_site", politics.leaders[clan], f"{clan} disputed access to {site.name}."
            )
        case "leadership":
            leader = politics.leaders[clan]
            if actor == leader or politics.membership.get(actor) != clan:
                raise ValueError("Choose a different member of this clan.")
            evidence = any(
                finding["result"] == "contradicted"
                and politics.claims[finding["claim"]].author == leader
                and actor in finding.get("listeners", [finding["actor"]])
                and knows(politics.claims[finding["claim"]], actor)
                for finding in politics.findings
            )
            if not evidence:
                raise ValueError("The candidate needs evidence of a contradicted leader claim.")
            if dispute.war:
                raise ValueError("Resolve the war before holding a leadership challenge.")
            politics.leaders[clan] = actor
            dispute.ballots.pop(clan, None)
            engine._log(
                "clan_leader",
                actor,
                f"{engine._name(actor)} took leadership of {clan}.",
                target=leader,
            )
        case "governance":
            if dispute.war or clan in dispute.demands or clan == "Meadow":
                raise ValueError("Choose a governance rule before issuing a demand.")
            dispute.governance[clan] = request.governance
            dispute.ballots.pop(clan, None)
            engine._log(
                "clan_governance",
                politics.leaders[clan],
                f"{clan} adopted {request.governance} rule.",
            )
        case "vote":
            if (
                clan not in dispute.rejected
                or dispute.war
                or dispute.governance.get(clan, "leader") == "leader"
                or actor not in eligible_voters(engine, clan)
            ):
                raise ValueError("There is no declaration vote open to this citizen.")
            ballots = dispute.ballots.setdefault(clan, {})
            if actor in ballots:
                raise ValueError("This citizen already voted.")
            ballots[actor] = request.approve
            engine._log("clan_vote", actor, f"{engine._name(actor)} voted on the war declaration.")
        case "reject_offer" | "counteroffer":
            if (
                clan == "Meadow"
                or not dispute.peace_offer
                or not (dispute.peace_offer.startswith(f"{other}:"))
            ):
                raise ValueError("Only the recipient can reply to an offer.")
            dispute.peace_offer = f"{clan}:peace" if action == "counteroffer" else None
            dispute.peace_terms = request.term
            dispute.last_diplomacy_tick = village.tick
            if action == "reject_offer":
                dispute.tension = min(100, dispute.tension + 5)
            engine._log("clan_counter", actor, f"{clan} responded to the peace terms.")
        case "challenge" | "apologize":
            if request.claim >= len(politics.claims):
                raise ValueError("Select a claim first.")
            claim = politics.claims[request.claim]
            incident = politics.incidents[claim.incident]
            if action == "apologize":
                if actor != claim.author or not claim.accused:
                    raise ValueError("Only the accuser can withdraw an accusation.")
                if any(
                    c.derived_from == request.claim and c.wording == "withdrawal"
                    for c in politics.claims
                ):
                    raise ValueError("The accusation was already withdrawn.")
                publish(engine, actor, claim.incident, None, "withdrawal", request.claim)
                dispute.tension = max(0, dispute.tension - 10)
            else:
                if (
                    not knows(claim, actor)
                    or actor not in incident.witnesses
                    or any(
                        c.author == actor and c.derived_from == request.claim
                        for c in politics.claims
                    )
                ):
                    raise ValueError("A challenge requires a heard claim and firsthand evidence.")
                publish(
                    engine, actor, claim.incident, incident.responsible, derived_from=request.claim
                )
        case "guard" | "escort" | "stand_down":
            if not dispute.war or clan == "Meadow":
                raise ValueError("Choose a citizen in a clan at war.")
            if action != "stand_down" and position(engine, actor) == "opposes":
                raise ValueError("This citizen opposes participation.")
            dispute.duties[actor] = "refuse" if action == "stand_down" else action
            engine._log("clan_duty", actor, f"{engine._name(actor)} chose to {action}.")
        case "leave":
            if actor in politics.leaders.values():
                raise ValueError("A leader must resolve succession before leaving.")
            del politics.membership[actor]
            dispute.duties.pop(actor, None)
            engine._log("clan_leave", actor, f"{engine._name(actor)} left {clan}.")
        case "contribute" | "supply":
            if (
                not dispute.war
                or (action == "supply" and clan != "Meadow")
                or (action == "contribute" and position(engine, actor) == "opposes")
            ):
                raise ValueError("Supplies must be offered by a willing participant or Meadow.")
            recipient = (
                next(name for name in ("Riverside", "Hill") if name != dispute.war.declared_by)
                if action == "supply"
                else clan
            )
            citizen = village.citizens[actor]
            reserve = village.rules.daily_food if request.resource == "food" else 0
            if citizen.count(request.resource) <= reserve:
                raise ValueError("This citizen has no spare supplies of that resource.")
            citizen.inventory[request.resource] -= 1
            if action == "supply":
                recipient_id = politics.leaders[recipient]
                inventory = village.citizens[recipient_id].inventory
                inventory[request.resource] = inventory.get(request.resource, 0) + 1
            dispute.exhaustion[recipient] = max(0, dispute.exhaustion.get(recipient, 0) - 4)
            engine._log("clan_supply", actor, f"{recipient} received {request.resource} supplies.")
        case "repair":
            if dispute.war or dispute.controller:
                raise ValueError("Wait until the fighting has ended.")
            injuries = [
                cid
                for cid, until in dispute.injury_until.items()
                if until > village.tick and politics.membership.get(cid) == clan
            ]
            if not injuries:
                raise ValueError("No injured clan members need supplies.")
            citizen = village.citizens[actor]
            if citizen.count("food") <= village.rules.daily_food:
                raise ValueError("Recovery assistance requires spare food.")
            citizen.inventory["food"] -= 1
            dispute.injury_until[injuries[0]] = village.tick
            engine._log(
                "clan_recovery",
                actor,
                "Recovery supplies helped an injured citizen.",
                target=injuries[0],
            )
        case "nonaggression":
            if dispute.war or clan == "Meadow" or dispute.nonaggression_until > village.tick:
                raise ValueError("A nonaggression pact is negotiated in peacetime.")
            if dispute.nonaggression_offer == clan:
                raise ValueError("The other side must accept the pact.")
            if dispute.nonaggression_offer == other:
                dispute.nonaggression_until = village.tick + 3 * village.rules.ticks_per_day
                dispute.nonaggression_offer = None
                record_agreement(engine, "three-day nonaggression")
            else:
                dispute.nonaggression_offer = clan
            engine._log("clan_nonaggression", actor, f"{clan} supported nonaggression.")
        case _:
            return False
    return True


def settle_recovery(engine: "VillageEngine") -> None:
    village = engine.village
    dispute = village.politics.dispute
    assert dispute
    for term in dispute.agreements:
        if term["fulfilled"] or term["term"] != "compensation":
            continue
        payer = village.citizens[term["payer"]]
        if payer.count("food") <= village.rules.daily_food:
            continue
        payer.inventory["food"] -= 1
        village.citizens[term["recipient"]].inventory["food"] += 1
        term["fulfilled"] = True
        engine._log(
            "clan_repayment",
            payer.id,
            "The peace compensation was delivered.",
            target=term["recipient"],
        )


def duty_site(engine: "VillageEngine", citizen: str) -> str | None:
    village = engine.village
    dispute = village.politics.dispute
    if (
        not dispute
        or not dispute.war
        or dispute.truce_until > village.tick
        or dispute.injury_until.get(citizen, 0) > village.tick
    ):
        return None
    duty = dispute.duties.get(citizen)
    if duty == "guard":
        return dispute.location
    if duty == "escort":
        return next((b.id for b in village.buildings.values() if b.kind == "market"), None)
    return None


def trade_suspended(engine: "VillageEngine", first: str, second: str) -> bool:
    village = engine.village
    politics = village.politics
    dispute = politics.dispute
    return bool(
        dispute
        and dispute.war
        and dispute.truce_until <= village.tick
        and {politics.membership.get(first), politics.membership.get(second)}
        == {"Riverside", "Hill"}
        and not any(
            duty_site(engine, cid)
            and politics.dispute.duties[cid] == "escort"
            and village.distance(first, cid) <= 2
            and village.distance(second, cid) <= 2
            for cid in politics.dispute.duties
            if cid not in (first, second)
        )
    )


def expire_control(engine: "VillageEngine") -> None:
    dispute = engine.village.politics.dispute
    if dispute and dispute.controller and engine.village.tick >= dispute.control_until:
        engine._log("clan_control_ended", None, "Temporary control of the disputed site ended.")
        dispute.controller = None


def routine_diplomacy(engine: "VillageEngine") -> None:
    """Allow time for players and model decisions before a leader uses the fallback."""
    village = engine.village
    politics = village.politics
    dispute = politics.dispute
    assert dispute
    if village.tick < dispute.last_diplomacy_tick + 2 * village.rules.ticks_per_day:
        return
    for clan in ("Riverside", "Hill"):
        leader = politics.leaders[clan]
        stance = position(engine, leader)
        options = diplomacy_options(engine, leader)
        members = [cid for cid, membership in politics.membership.items() if membership == clan]
        backed = sum(position(engine, cid) == "supports" for cid in members)
        wants_war = stance == "supports" and backed > len(members) // 2
        choice = next(
            (
                action
                for action, allowed in (
                    ("accept", stance != "supports"),
                    ("peace", dispute.war is not None and stance == "opposes"),
                    ("declare", wants_war),
                    ("contest", wants_war),
                    ("reject", wants_war),
                    ("demand", wants_war and dispute.tension >= 35),
                )
                if allowed and action in options
            ),
            None,
        )
        if choice:
            apply_diplomacy(engine, leader, choice)
            return
