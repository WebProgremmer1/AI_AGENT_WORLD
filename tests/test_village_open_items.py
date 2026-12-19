"""Open offers and agreements are looked up without rescanning the whole history.

Statuses only move away from open (pending offers; pending or active agreements), so the
village can keep a short list of open ids, drop ids as they close and rebuild the list
whenever something is added, however it was added.
"""

from test_village import engine_with

from civilization.village.model import Contract, Items, TradeOffer, Village


def offer(n: int, status: str = "pending", proposer: str = "emma") -> TradeOffer:
    return TradeOffer(
        id=f"offer-{n}",
        proposer=proposer,
        recipient="arthur",
        gives=Items(food=1),
        requests=Items(wood=1),
        status=status,
        created_tick=n,
        visible_from=n + 1,
        expires_at=n + 40,
    )


def contract(n: int, status: str = "pending") -> Contract:
    return Contract(
        id=f"deal-{n}",
        proposer="emma",
        recipient="arthur",
        delivery=Items(food=1),
        advance=Items(),
        created_tick=n,
        due_tick=n + 40,
        status=status,
    )


def ids(items) -> list[str]:
    return [x.id for x in items]


def test_open_offers_in_creation_order():
    v = engine_with().village
    for n, status in enumerate(["pending", "accepted", "pending", "expired", "pending"], 1):
        v.offers[f"offer-{n}"] = offer(n, status)
    assert ids(v.open_offers()) == ["offer-1", "offer-3", "offer-5"]


def test_closed_offer_drops_out_and_new_offer_appears():
    v = engine_with().village
    v.offers["offer-1"] = offer(1)
    v.offers["offer-2"] = offer(2)
    assert ids(v.open_offers()) == ["offer-1", "offer-2"]
    v.offers["offer-1"].status = "rejected"
    assert ids(v.open_offers()) == ["offer-2"]
    v.offers["offer-3"] = offer(3)  # added directly, as tests and saves do
    assert ids(v.open_offers()) == ["offer-2", "offer-3"]


def test_open_contracts_include_pending_and_active():
    v = engine_with().village
    for n, status in enumerate(["active", "kept", "pending", "broken", "declined"], 1):
        v.contracts[f"deal-{n}"] = contract(n, status)
    assert ids(v.open_contracts()) == ["deal-1", "deal-3"]
    v.contracts["deal-1"].status = "kept"
    v.contracts["deal-6"] = contract(6, "pending")
    assert ids(v.open_contracts()) == ["deal-3", "deal-6"]


def test_copies_and_saves_rebuild_their_own_list():
    v = engine_with().village
    v.offers["offer-1"] = offer(1)
    assert ids(v.open_offers()) == ["offer-1"]
    copy = v.model_copy(deep=True)
    restored = Village.model_validate(v.model_dump(mode="json"))
    v.offers["offer-1"].status = "cancelled"  # the original changes; the others don't
    assert ids(v.open_offers()) == []
    assert ids(copy.open_offers()) == ["offer-1"]
    assert ids(restored.open_offers()) == ["offer-1"]
    assert "_open_ids" not in v.model_dump(mode="json")  # the cache is never saved


def test_replaced_offer_dict_is_noticed():
    v = engine_with().village
    v.offers["offer-1"] = offer(1)
    assert ids(v.open_offers()) == ["offer-1"]
    v.offers = {"offer-9": offer(9)}  # same length, different dict
    assert ids(v.open_offers()) == ["offer-9"]


def test_open_offer_limit_still_counts_only_pending_ones():
    e = engine_with()
    emma = e.village.citizens["emma"]
    limit = e.village.rules.max_open_offers
    for n in range(1, 20):
        e.village.offers[f"offer-{n}"] = offer(n, "expired")
    assert "open offers" not in (e._check_terms(emma, Items(food=1), Items(wood=1)) or "")
    for n in range(20, 20 + limit):
        e.village.offers[f"offer-{n}"] = offer(n)
    assert "open offers" in e._check_terms(emma, Items(food=1), Items(wood=1))


def test_cache_never_makes_equal_villages_differ():
    v = engine_with().village
    v.offers["offer-1"] = offer(1)
    other = v.model_copy(deep=True)
    v.open_offers()  # only one of the two has filled its cache
    assert v == other
