"""The clan board: one plain, read-only view for the page of who belongs to which clan
(the engine calls them groups), who switched clans, who stole and who could be tempted.

It shows the observer the truth, hidden thefts included, and never changes the village."""

import zlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine
    from civilization.village.events import Event
    from civilization.village.model import Citizen, Group

# Distinct banner colours that read on the page's light panels.
PALETTE = [
    "#c2410c",  # rust
    "#1d4ed8",  # blue
    "#15803d",  # green
    "#7e22ce",  # purple
    "#b45309",  # amber
    "#0f766e",  # teal
    "#be123c",  # rose
    "#4d7c0f",  # olive
    "#1e3a8a",  # navy
    "#a21caf",  # magenta
]
GONE = "#78716c"  # a clan that no longer exists and whose colour is unknown

# The theft dilemma weighs (1 - honesty) * (0.5 + greed) * (0.5 + risk tolerance), then
# multiplies by hunger. This is that weight at full hunger, scaled so 1.2 reads as 100.
STEAL_SCALE = 1.2
CORRUPTIBLE, TEMPTED = 50, 25  # steal_risk bands
WAVERING, LOYAL = 0.35, 0.7  # loyalty bands: loyalty is the weight to stay when invited


def clan_colors(engine: "VillageEngine") -> dict[str, str]:
    """A colour per clan id, stable while the clan exists: hashed into the palette, with
    clashes moved to the next free colour in id order."""
    taken: dict[str, str] = {}
    used: set[str] = set()
    for gid in sorted(engine.village.groups):
        start = zlib.crc32(gid.encode()) % len(PALETTE)
        for step in range(len(PALETTE)):
            color = PALETTE[(start + step) % len(PALETTE)]
            if color not in used or step == len(PALETTE) - 1:
                break
        taken[gid] = color
        used.add(color)
    return taken


def steal_risk(c: "Citizen") -> int:
    t = c.traits
    raw = (1 - t.honesty) * (0.5 + t.greed) * (0.5 + t.risk_tolerance)
    return max(0, min(100, round(100 * raw / STEAL_SCALE)))


def _steal_band(risk: int) -> str:
    return "corruptible" if risk >= CORRUPTIBLE else "tempted" if risk >= TEMPTED else "honest"


def _loyalty_band(loyalty: float) -> str:
    return "wavering" if loyalty <= WAVERING else "loyal" if loyalty >= LOYAL else "steady"


def _moved_names(e: "Event") -> tuple[str, str]:
    """The clan names in "X left A and joined B." (kept even after A dissolves)."""
    text = e.message.removesuffix(".")
    _, _, rest = text.partition(" left ")
    old, _, new = rest.partition(" and joined ")
    return old, new


def clan_board(engine: "VillageEngine") -> dict:
    v = engine.village
    colors = clan_colors(engine)
    names = {gid: g.name for gid, g in v.groups.items()}

    thefts: dict[str, int] = {}
    switches: dict[str, int] = {}
    crimes: list[dict] = []
    moves: list[dict] = []
    later: list[Event] = []  # accusations, answers and rulings, matched to thefts below
    for e in engine.events:
        if e.type == "food_stolen" and e.actor:
            thefts[e.actor] = thefts.get(e.actor, 0) + 1
            crimes.append(_crime(v.groups.get(str(e.data.get("group"))), e, names))
        elif e.type == "changed_sides" and e.actor:
            switches[e.actor] = switches.get(e.actor, 0) + 1
            old, new = _moved_names(e)
            src, dst = str(e.data.get("from_group", "")), str(e.data.get("to_group", ""))
            moves.append(
                {
                    "id": e.id,
                    "tick": e.tick,
                    "citizen": e.actor,
                    "from_group": src,
                    "to_group": dst,
                    "from_name": names.get(src, old) if src else "no clan",
                    "to_name": names.get(dst, new),
                    "from_color": colors.get(src, GONE),
                    "to_color": colors.get(dst, GONE),
                    "message": e.message,
                }
            )
        elif e.type in {"accused", "admitted", "denied", "ruling_announced"}:
            later.append(e)
    for crime in crimes:
        _follow_case(crime, later)

    settlement = v.first_contact.residents if v.first_contact else {}
    side = v.politics.membership

    def card(c: "Citizen", group: "Group | None") -> dict:
        risk = steal_risk(c)
        role = None if group is None else "leader" if group.leader == c.id else "member"
        tags = [t for t in (role,) if t == "leader"]
        if thefts.get(c.id):
            tags.append("thief")
        if switches.get(c.id):
            tags.append("switched")
        band, loyalty = _steal_band(risk), _loyalty_band(c.traits.loyalty)
        if band == "corruptible":  # "tempted" is shown on the chart, not as a badge
            tags.append(band)
        if loyalty == "wavering":
            tags.append("wavering")
        return {
            "id": c.id,
            "name": c.name,
            "occupation": c.occupation,
            "color": c.color,
            "clan": group.id if group else None,
            "role": role,
            "settlement": settlement.get(c.id),
            "side": side.get(c.id),
            "thefts": thefts.get(c.id, 0),
            "switches": switches.get(c.id, 0),
            "steal_risk": risk,
            "steal_band": band,
            "loyalty": round(c.traits.loyalty * 100),
            "loyalty_band": loyalty,
            "tags": tags,
        }

    clans = []
    for gid in sorted(v.groups, key=lambda g: v.groups[g].name):
        g = v.groups[gid]
        ordered = [g.leader, *(m for m in g.members if m != g.leader)]
        members = [card(v.citizens[m], g) for m in ordered if m in v.citizens]
        clans.append(
            {
                "id": g.id,
                "name": g.name,
                "purpose": g.purpose,
                "leader": g.leader,
                "color": colors[g.id],
                "store_food": g.store_food,
                "barred": sorted(g.barred),
                "settlement": settlement.get(g.leader),
                "members": members,
            }
        )
    loners = [card(c, None) for c in v.citizens.values() if c.group not in v.groups]
    return {"clans": clans, "loners": loners, "moves": moves, "crimes": crimes}


def _crime(group: "Group | None", e: "Event", names: dict[str, str]) -> dict:
    gid = str(e.data.get("group", ""))
    if group is None:
        found = False
    else:
        found = e.id in group.cases or (e.id not in group.unseen_losses and group.leader != e.actor)
    name = names.get(gid) or e.message.split(" from the ", 1)[-1].removesuffix(" store.")
    case = group.accusations.get(str(e.id)) if group else None
    return {
        "id": e.id,
        "tick": e.tick,
        "thief": e.actor,
        "group": gid,
        "group_name": name,
        "food": int(e.data.get("food", 0)),
        "found_out": found,
        "accused": case.suspect if case else None,
        "wrong_person": bool(case and case.suspect != e.actor),
        "answer": None,
        "outcome": None,
    }


def _follow_case(crime: dict, later: list["Event"]) -> None:
    """The accused's answer and the leader's ruling: the first of each, after the theft,
    in the same clan, about the accused."""
    who = crime["accused"]
    if who is None:
        return
    for e in later:
        if e.id <= crime["id"] or e.data.get("group") != crime["group"]:
            continue
        if crime["answer"] is None and e.type in {"admitted", "denied"} and e.actor == who:
            crime["answer"] = e.type
        if crime["outcome"] is None and e.type == "ruling_announced" and e.target == who:
            crime["outcome"] = str(e.data.get("ruling"))
