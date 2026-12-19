"""The two-village first-contact world gives the second village its own groups."""

from civilization.village import first_contact


def test_second_village_has_its_own_groups():
    v = first_contact.build(open_tick=40, west_food=20, east_food=20, west_wood=20, east_wood=20)
    west = {g.id for g in v.groups.values() if not g.id.startswith("hill_")}
    east = {g.id for g in v.groups.values() if g.id.startswith("hill_")}
    assert east == {f"hill_{gid}" for gid in west}
    for gid in east:
        g = v.groups[gid]
        assert g.leader.startswith("hill_") and g.store_door in v.buildings
        assert all(m.startswith("hill_") and v.citizens[m].group == gid for m in g.members)


def test_ten_citizen_villages_give_twenty_residents_with_distinct_names():
    v = first_contact.build(120, 14, 5, 10, 30, base_village="ten_citizens")
    assert len(v.citizens) == 20
    names = [c.name for c in v.citizens.values()]
    assert len(set(names)) == 20
