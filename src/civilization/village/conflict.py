"""Clan politics, with separate records for events, testimony and beliefs."""

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine
    from civilization.village.events import Event

Stance = Literal["believes", "unsure", "disbelieves"]


class Incident(BaseModel):
    tick: int
    cause: Literal["storm", "theft"]
    location: str
    witnesses: list[str]
    food_lost: int


class Reception(BaseModel):
    tick: int
    speaker: str
    listener: str


class Claim(BaseModel):
    incident: int
    author: str
    tick: int
    accused: str | None = None  # None attributes the damage to weather.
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
    public_pressure: int = 0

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
        return "disbelieves" if claim.accused else "believes"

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
    score = confidence(claim) - max(0, opposing)
    if claim.accused == politics.membership.get(citizen):
        score -= 10
    return "believes" if score >= 10 else "disbelieves" if score <= -10 else "unsure"


def publish(
    engine: "VillageEngine",
    author: str,
    incident: int,
    accused: str | None,
) -> None:
    village = engine.village
    claim = Claim(incident=incident, author=author, tick=village.tick, accused=accused)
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
                if knows(claim, listener) or village.distance(speaker, listener) > 2:
                    continue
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
    if dispute.exhaustion.get(clan or "", 0) >= tolerance:
        return "opposes"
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
    for index, incident in enumerate(politics.incidents):
        claims = [c for c in politics.claims if c.incident == index]
        if (
            not claims
            and index not in politics.withheld
            and (village.tick >= incident.tick + village.rules.ticks_per_day)
        ):
            leader = politics.leaders["Riverside"]
            publish(engine, leader, index, None if leader in incident.witnesses else "Hill")
        elif (
            claims and village.tick >= claims[0].tick + village.rules.ticks_per_day
        ) or index in politics.withheld:
            witness = next(
                (
                    cid
                    for cid in incident.witnesses
                    if not any(c.author == cid and c.accused is None for c in claims)
                ),
                None,
            )
            if witness is not None:
                publish(engine, witness, index, None)
    support = sum(position(engine, cid) == "supports" for cid in politics.membership)
    pressure = min(support * 8, 30)
    dispute.tension = min(100, max(0, dispute.tension + pressure - dispute.public_pressure))
    dispute.public_pressure = pressure
    if dispute.controller and village.tick >= dispute.control_until:
        dispute.controller = None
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
            and position(engine, cid) == "supports"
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
    ]
    clan: Literal["Riverside", "Hill", "Meadow"] = "Riverside"
    claim: int = Field(default=0, ge=0)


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
            dispute.tension = min(100, dispute.tension + 20)
            engine._log("clan_demand", actor, f"{clan} demanded access to {location.name}.")
        case "reject":
            if other not in dispute.demands or other in dispute.rejected or dispute.war:
                raise ValueError("The other clan must have an unanswered demand.")
            dispute.rejected.append(other)
            dispute.tension = min(100, dispute.tension + 15)
            engine._log("clan_rejected", actor, f"{clan} rejected {other}'s demand.")
        case "declare":
            if dispute.war or dispute.tension < 55 or clan not in dispute.rejected:
                raise ValueError("A declaration requires high tension and a rejected demand.")
            dispute.exhaustion.clear()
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
            participants = {}
            for name in (clan, other):
                participants[name] = [
                    c
                    for cid, c in village.citizens.items()
                    if politics.membership.get(cid) == name
                    and abs(c.x - location.door[0]) + abs(c.y - location.door[1]) <= 3
                    and dispute.injury_until.get(cid, 0) <= village.tick
                    and position(engine, cid) != "opposes"
                ]
            if not participants[clan]:
                raise ValueError("No willing, uninjured members near the disputed location.")
            strength = {
                name: sum(1 + (c.count("food") > 0) for c in group)
                for name, group in participants.items()
            }
            winner = clan if strength[clan] > strength[other] else other
            loser = other if winner == clan else clan
            dispute.controller = winner
            dispute.control_until = village.tick + village.rules.ticks_per_day
            if participants[loser]:
                citizen = participants[loser][0]
                dispute.injury_until[citizen.id] = village.tick + village.rules.ticks_per_day
                citizen.inventory["food"] = max(0, citizen.count("food") - 1)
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
                conclude(engine, "negotiation")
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
            conclude(engine, "Meadow mediation")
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


def conclude(engine: "VillageEngine", reason: str) -> None:
    dispute = engine.village.politics.dispute
    assert dispute is not None
    if dispute.war:
        dispute.war.ended = engine.village.tick
    record_agreement(engine, "shared access")
    dispute.demands.clear()
    dispute.rejected.clear()
    dispute.peace_offer = None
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
        and c.accused is None
        and c.author in politics.incidents[c.incident].witnesses
        and knows(c, actor)
    ]
    result = "inconclusive" if not statements else "contradicted" if claim.accused else "supported"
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
        }
    )
    if result == "contradicted" and politics.dispute:
        politics.dispute.tension = max(0, politics.dispute.tension - 15)
    engine._log("clan_investigation", actor, f"Investigation finding: {result}.")


def citizen_view(engine: "VillageEngine", citizen: str) -> dict:
    politics = engine.village.politics
    return {
        "clan": politics.membership.get(citizen),
        "position": position(engine, citizen),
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
            choices = ["testify"] if citizen in incident.witnesses else ["accuse"]
            options[index] = [*choices, "withhold"]
    return options


def apply_statement(engine: "VillageEngine", citizen: str, incident: int, statement: str) -> None:
    if statement == "withhold":
        engine.village.politics.withheld.append(incident)
        engine._log("clan_withheld", citizen, "The leader reserved judgment on the store damage.")
    else:
        publish(engine, citizen, incident, "Hill" if statement == "accuse" else None)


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
    elif dispute.demands:
        offers.append("peace")
    if not dispute.war:
        if clan not in dispute.demands and position(engine, citizen) == "supports":
            offers.append("demand")
        if other in dispute.demands and other not in dispute.rejected:
            offers.append("reject")
        if clan in dispute.rejected and dispute.tension >= 55:
            offers.append("declare")
    return offers


def apply_diplomacy(engine: "VillageEngine", citizen: str, choice: str) -> None:
    clan = engine.village.politics.membership[citizen]
    order(engine, ClanOrder.model_validate({"action": choice, "clan": clan}))
