"""The caller's node and link ids, values keyed by id, and index levels as id columns."""

import numpy as np
import pandas as pd
import pytest

import pytraf

from _helpers import (
    TEN,
    gmns_example,
    home_to_work,
    keyed_network,
    ring_links,
    sioux_tables,
    two_turn_routes,
)


def test_non_contiguous_and_string_ids_round_trip():
    reference, ref_demand = home_to_work()
    expected = reference.assign(ref_demand, gap=1e-10)
    nodes = {"node_id": [10, 20, 30, 40, 50]}  # node 50 has no links
    trips = {"origin": [10, 10], "destination": [40, 50], "flow": [3000.0, 7.0]}
    net = pytraf.Network.from_tables(ring_links(), nodes=nodes)
    assert net.link_ids.tolist() == ["L0", "L1", "L2", "L3", "L4"]
    assert net.node_ids.tolist() == [10, 20, 30, 40, 50]
    result = net.assign(pytraf.Demand.from_table(trips), gap=1e-10, unreachable="skip")
    # The same equilibrium as with positions, link for link.
    np.testing.assert_allclose(result.links.flow, expected.links.flow, atol=1e-6)

    links = result.links.to_pandas()
    assert links.index.name == "link_id" and links.index.tolist() == ["L0", "L1", "L2", "L3", "L4"]
    assert links["from_node"].tolist() == [10, 20, 10, 30, 30]
    assert links["to_node"].tolist() == [20, 40, 30, 40, 20]
    turns = result.turns.to_pandas()
    assert turns["from_link"].tolist() == ["L0", "L2", "L2", "L4"]
    assert turns["to_link"].tolist() == ["L1", "L3", "L4", "L1"]
    assert turns["node"].tolist() == [20, 30, 30, 20]
    assert sorted(net.turn_links()[0].tolist()) == ["L0", "L2", "L2", "L4"]

    paths = result.paths.to_pandas()
    assert set(paths["origin"]) == {10} and set(paths["destination"]) == {40}
    assert sorted(paths["links"]) == [("L0", "L1"), ("L2", "L3"), ("L2", "L4", "L1")]
    # Arrays stay positional, and the network translates them.
    p = result.paths.arrays()
    assert set(net.node_ids[p["origin"]]) == {10} and set(net.node_ids[p["destination"]]) == {40}
    assert set(net.link_ids[p["links"]]) == {"L0", "L1", "L2", "L3", "L4"}

    unrouted = result.unrouted.to_pandas()
    assert unrouted["origin"].tolist() == [10] and unrouted["destination"].tolist() == [50]
    assert result.unrouted.flow == 7.0
    ua = result.unrouted.arrays()
    assert net.node_ids[ua["destination"]].tolist() == [50]


def test_string_node_ids_and_unsorted_nodes_table():
    nodes = {
        "node_id": ["work", "mid", "centre", "home"],
        "is_centroid": [True, False, False, True],
    }
    links = {
        "link_id": [7, 3, 9, 1, 5],
        "from_node": ["home", "mid", "home", "centre", "centre"],
        "to_node": ["mid", "work", "centre", "work", "mid"],
        "free_flow_time": [6.0, 6.0, 4.0, 4.0, 1.0],
        "capacity": [2000, 2000, 1500, 800, 1000],
    }
    net = pytraf.Network.from_tables(links, nodes=nodes)
    assert net.node_ids.tolist() == ["work", "mid", "centre", "home"]  # the table's order
    assert net.is_centroid.tolist() == [True, False, False, True]
    result = net.assign(
        pytraf.Demand.from_table({"origin": ["home"], "destination": ["work"], "flow": [3000.0]}),
        gap=1e-10,
    )
    reference, ref_demand = home_to_work()
    np.testing.assert_allclose(
        result.links.flow, reference.assign(ref_demand, gap=1e-10).links.flow, atol=1e-6
    )
    table = result.links.to_pandas()
    assert table.index.tolist() == [7, 3, 9, 1, 5]
    assert table.loc[9, "from_node"] == "home" and table.loc[9, "to_node"] == "centre"
    assert sorted(result.paths.to_pandas()["links"]) == [(7, 3), (9, 1), (9, 5, 3)]


def test_integer_node_ids_without_a_nodes_table_are_sorted_and_may_have_gaps():
    links = {
        "from_node": [30, 7],
        "to_node": [7, 100],
        "free_flow_time": [1.0, 1.0],
        "capacity": [5.0, 5.0],
    }
    net = pytraf.Network.from_tables(links)
    assert net.node_ids.tolist() == [7, 30, 100] and net.num_nodes == 3
    result = net.assign(
        pytraf.Demand.from_table({"origin": [30], "destination": [100], "flow": [2.0]})
    )
    assert result.links.flow.tolist() == [2.0, 2.0]
    # Tables that already use 0, 1, 2, ... keep their meaning.
    zero_based = pytraf.Network.from_tables({**links, "from_node": [2, 0], "to_node": [0, 1]})
    assert zero_based.node_ids.tolist() == [0, 1, 2]


def test_one_demand_serves_networks_with_other_nodes():
    links, trips = sioux_tables()
    demand = pytraf.Demand.from_table(trips)
    full = pytraf.Network.from_tables(links)
    # Another network of the same size with the node numbers shifted: the old demand would
    # have been taken for it silently; now its ids are not found.
    shifted = pytraf.Network.from_tables(
        links.assign(from_node=links["from_node"] + 100, to_node=links["to_node"] + 100)
    )
    assert shifted.num_nodes == full.num_nodes
    with pytest.raises(ValueError, match="not in the network: 0, 1, 2, 3, 4 and 19 more"):
        shifted.assign(demand)
    # A closed link leaves the nodes in place, so the same demand works on both.
    closed = pytraf.Network.from_tables(links.drop(index=[15]))
    a, b = full.assign(demand, gap=1e-6), closed.assign(demand, gap=1e-6)
    assert a.converged and b.converged and not np.allclose(a.links.volume[:15], b.links.volume[:15])
    assert demand.total() == 360_600.0 and len(demand) == len(trips)
    # The same demand with its own class on both networks.
    assert pytraf.assign(closed, pytraf.TrafficClass(demand, name="x"), gap=1e-6).converged


def test_unknown_node_is_an_error_but_an_isolated_node_is_unreachable():
    links = {"from_node": ["a"], "to_node": ["b"], "free_flow_time": [1.0], "capacity": [10.0]}
    net = pytraf.Network.from_tables(links, nodes={"node_id": ["a", "b", "island"]})
    to_island = pytraf.Demand.from_table(
        {"origin": ["a"], "destination": ["island"], "flow": [4.0]}
    )
    with pytest.raises(ValueError, match="no allowed path serves"):
        net.assign(to_island)
    result = net.assign(to_island, unreachable="skip")
    assert result.unrouted.flow == 4.0
    assert result.unrouted.to_pandas()[["origin", "destination"]].values.tolist() == [
        ["a", "island"]
    ]

    typo = pytraf.Demand.from_table(
        {"origin": ["a", "a", "c"], "destination": ["b", "bridge", "d"], "flow": [1.0, 1.0, 1.0]}
    )
    for option in ("error", "skip"):  # also with skip: it is usually a typo
        with pytest.raises(
            ValueError, match=r"demand: 3 node id\(s\) not in the network: 'c', 'bridge', 'd'"
        ):
            net.assign(typo, unreachable=option)
    many = pytraf.Demand.from_table(
        {"origin": ["a"] * 8, "destination": [f"n{i}" for i in range(8)], "flow": [1.0] * 8}
    )
    with pytest.raises(ValueError, match=r"'n0', 'n1', 'n2', 'n3', 'n4' and 3 more"):
        net.assign(many)
    # Links and nodes of a table must be in `nodes`.
    with pytest.raises(ValueError, match=r"links\['to_node'\].*not in `nodes`: 'b'"):
        pytraf.Network.from_tables(links, nodes={"node_id": ["a"]})


def test_integer_and_string_ids_are_different_ids_and_the_error_says_so():
    links = {
        "from_node": [1, 2],
        "to_node": [2, 3],
        "free_flow_time": [1.0, 1.0],
        "capacity": [10.0, 10.0],
    }
    ints = pytraf.Network.from_tables(links)
    as_text = pytraf.Demand.from_table({"origin": ["1"], "destination": ["3"], "flow": [1.0]})
    with pytest.raises(ValueError) as error:
        ints.assign(as_text)
    assert "'1' is a string, but 1 is a node id" in str(error.value)

    strings = pytraf.Network.from_tables({**links, "from_node": ["1", "2"], "to_node": ["2", "3"]})
    as_numbers = pytraf.Demand.from_table({"origin": [1], "destination": [3], "flow": [1.0]})
    with pytest.raises(ValueError, match="1 is an integer, but '1' is a node id"):
        strings.assign(as_numbers)
    assert strings.assign(as_text).links.flow.tolist() == [1.0, 1.0]
    # Link ids too.
    with pytest.raises(ValueError, match="'0' is a string, but 0 is a link id"):
        pytraf.Network.from_tables(links).assign(
            pytraf.Demand.from_table({"origin": [1], "destination": [3], "flow": [1.0]}),
            link_preload={"0": 1.0},
        )


def test_mixed_integer_and_string_ids_are_never_coerced():
    # 1 and "1" are two nodes; a list that mixes them must not become all strings.
    links = {
        "link_id": ["a", "b"],
        "from_node": [1, "1"],
        "to_node": ["1", 2],
        "free_flow_time": [1.0, 1.0],
        "capacity": [10.0, 10.0],
    }
    net = pytraf.Network.from_tables(links)
    assert net.num_nodes == 3
    assert sorted(map(repr, net.node_ids.tolist())) == ["'1'", "1", "2"]
    demand = pytraf.Demand.from_table(
        {"origin": [1, "1"], "destination": ["1", 2], "flow": [3.0, 5.0]}
    )
    result = net.assign(demand)
    assert result.links.flow.tolist() == [3.0, 5.0]
    table = result.links.to_pandas()
    assert table.loc["a", "from_node"] == 1 and table.loc["a", "to_node"] == "1"
    assert table.loc["b", "from_node"] == "1" and table.loc["b", "to_node"] == 2
    assert repr(demand.origins.tolist()) == "[1, '1']"
    # Arrays from numpy and pandas behave the same.
    pandas_demand = pytraf.Demand.from_table(
        pd.DataFrame(
            {
                "origin": pd.Series([1, "1"], dtype=object),
                "destination": ["1", 2],
                "flow": [3.0, 5.0],
            }
        )
    )
    np.testing.assert_array_equal(net.assign(pandas_demand).links.flow, result.links.flow)


def test_bad_ids_are_reported_clearly():
    base = {"to_node": [1, 2], "free_flow_time": [1.0, 1.0], "capacity": [10.0, 10.0]}
    with pytest.raises(ValueError, match=r"1 of 2 ids are NaN"):
        pytraf.Network.from_tables({**base, "from_node": [0.0, np.nan]})
    with pytest.raises(ValueError, match="ids are NaN or infinite"):
        pytraf.Network.from_tables({**base, "from_node": pd.Series([0.0, np.inf])})
    with pytest.raises(ValueError, match="not fractional"):
        pytraf.Network.from_tables({**base, "from_node": [0.5, 1.0]})
    with pytest.raises(ValueError, match=r"found NoneType \(None and NaN are missing"):
        pytraf.Network.from_tables({**base, "from_node": [0, None]})
    with pytest.raises(ValueError, match="found float"):
        pytraf.Demand.from_table(
            {"origin": ["a", float("nan")], "destination": ["b", "b"], "flow": [1.0, 1.0]}
        )
    with pytest.raises(ValueError, match="found bool"):
        pytraf.Demand.from_table(
            {"origin": [True, False], "destination": [1, 1], "flow": [1.0, 1.0]}
        )
    # Whole floats are fine: a column with integers that went through floating point.
    ok = pytraf.Network.from_tables({**base, "from_node": [0.0, 1.0]})
    assert ok.node_ids.tolist() == [0, 1, 2]
    with pytest.raises(
        ValueError, match=r"trips\['destination'\] has 1 entries, but trips has 2 rows"
    ):
        pytraf.Demand.from_table({"origin": [0, 1], "destination": [1], "flow": [1.0]})


def test_duplicate_ids_are_errors():
    base = {
        "from_node": [0, 1],
        "to_node": [1, 2],
        "free_flow_time": [1.0, 1.0],
        "capacity": [10.0, 10.0],
    }
    with pytest.raises(ValueError, match="duplicate link ids: 'a'"):
        pytraf.Network.from_tables({**base, "link_id": ["a", "a"]})
    with pytest.raises(ValueError, match="duplicate link ids: 3"):
        pytraf.Network.from_tables({**base, "link_id": [3, 3]})
    with pytest.raises(ValueError, match="duplicate node ids: 1"):
        pytraf.Network.from_tables(base, nodes={"node_id": [0, 1, 1, 2]})
    # 1 and "1" are different ids, so they do not clash.
    assert pytraf.Network.from_tables({**base, "link_id": [1, "1"]}).num_links == 2


def test_turn_tables_use_link_ids_and_report_unknown_ones():
    delays = {
        "from_link": ["L0", "L2"],
        "to_link": ["L1", "L3"],
        "delay_free_flow": [2.0, 5.0],
        "delay_capacity": [10.0, 1.0],
        "delay_b": [1.0, 0.0],
        "delay_power": [1.0, 1.0],
    }
    links = {
        "link_id": ["L0", "L1", "L2", "L3"],
        "from_node": [0, 1, 0, 2],
        "to_node": [1, 3, 2, 3],
        "free_flow_time": [3.0] * 4,
        "capacity": [1.0] * 4,
        "b": [0.0] * 4,
        "power": [1.0] * 4,
    }
    net = pytraf.Network.from_tables(links, delays)
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [3], "flow": [30.0]})
    result = net.assign(demand, gap=1e-10)
    np.testing.assert_allclose(result.turns.flow, [15.0, 15.0], atol=1e-6)
    with pytest.raises(ValueError, match=r"turns\['from_link'\].*not in the network: 'L9'"):
        pytraf.Network.from_tables(
            links, {"from_link": ["L9"], "to_link": ["L1"], "banned": [True]}
        )


def test_link_preload_may_be_keyed_and_defaults_to_zero():
    net = keyed_network()
    demand = pytraf.Demand.from_table(TEN)
    by_array = net.assign(demand, gap=1e-10, link_preload=np.array([5.0, 0.0]))
    for keyed in (pd.Series({"a": 5.0}), {"a": 5.0}, pd.Series([0.0, 5.0], index=["b", "a"])):
        result = net.assign(demand, gap=1e-10, link_preload=keyed)
        np.testing.assert_allclose(result.links.preload, [5.0, 0.0])
        np.testing.assert_allclose(result.links.flow, by_array.links.flow)
    np.testing.assert_allclose(by_array.links.flow, [7.5, 2.5], atol=1e-6)
    with pytest.raises(ValueError, match=r"link_preload: 1 link id\(s\) not in the network: 'zzz'"):
        net.assign(demand, link_preload={"a": 1.0, "zzz": 2.0})
    with pytest.raises(ValueError, match="link_preload has 3 entries, expected 2"):
        net.assign(demand, link_preload=[1.0, 2.0, 3.0])
    with pytest.raises(ValueError, match="appears more than once"):
        net.assign(demand, link_preload=pd.Series([1.0, 2.0], index=["a", "a"]))


def test_extra_link_cost_and_allowed_links_may_be_keyed():
    net = keyed_network()
    ten = pytraf.Demand.from_table(TEN)
    reference = net.assign(
        [ten, pytraf.TrafficClass(ten, extra_link_cost=np.array([5.0, 0.0]))], gap=1e-10
    )
    for toll in (pd.Series({"a": 5.0}), {"a": 5.0}):  # link b is left out: no extra cost
        result = net.assign([ten, pytraf.TrafficClass(ten, extra_link_cost=toll)], gap=1e-10)
        np.testing.assert_allclose(result.links.by_class[1], reference.links.by_class[1])
    np.testing.assert_allclose(reference.links.by_class[1], [2.5, 7.5], atol=1e-6)

    twenty_five = pytraf.Demand.from_table({**TEN, "flow": [25.0]})
    for closed in (
        pd.Series({"a": False}),
        {"a": False},
        pd.Series([True, False], index=["b", "a"]),
    ):
        result = net.assign(
            [twenty_five, pytraf.TrafficClass(ten, allowed_links=closed)], gap=1e-10
        )
        # Links left out of a keyed input stay allowed, so class 1 can only use link b.
        np.testing.assert_allclose(result.links.by_class[1], [0.0, 10.0], atol=1e-6)
    with pytest.raises(ValueError, match=r"allowed_links: 1 link id.*'x'"):
        net.assign(pytraf.TrafficClass(ten, allowed_links={"x": False}))
    with pytest.raises(ValueError, match=r"extra_link_cost: 1 link id.*'x'"):
        net.assign(pytraf.TrafficClass(ten, extra_link_cost=pd.Series({"x": 1.0})))
    with pytest.raises(ValueError, match="allowed_links has 3 entries, expected 2"):
        net.assign(pytraf.TrafficClass(ten, allowed_links=[True, True, False]))


def test_turn_preload_may_be_keyed_by_link_pairs():
    net, demand = two_turn_routes(
        {
            "from_link": [0, 2],
            "to_link": [1, 3],
            "delay_free_flow": [2.0, 5.0],
            "delay_capacity": [10.0, 1.0],
            "delay_b": [1.0, 0.0],
            "delay_power": [1.0, 1.0],
        }
    )
    by_array = net.assign(demand, gap=1e-10, turn_preload=np.array([5.0, 0.0]))
    assert by_array.turns.preload.tolist() == [5.0, 0.0]
    index = pd.MultiIndex.from_tuples([(0, 1)])
    for keyed in ({(0, 1): 5.0}, pd.Series([5.0], index=index)):
        result = net.assign(demand, gap=1e-10, turn_preload=keyed)
        np.testing.assert_allclose(result.turns.preload, [5.0, 0.0])
        np.testing.assert_allclose(result.turns.volume, by_array.turns.volume)
    with pytest.raises(ValueError, match=r"turn_preload: not an allowed turn: \(0, 3\)"):
        net.assign(demand, turn_preload={(0, 3): 1.0})
    with pytest.raises(ValueError, match=r"turn_preload from_link: 1 link id.*9"):
        net.assign(demand, turn_preload={(9, 1): 1.0})
    with pytest.raises(ValueError, match="pairs"):
        net.assign(demand, turn_preload={0: 1.0})
    with pytest.raises(ValueError, match="turn_preload has 3 entries, expected 2"):
        net.assign(demand, turn_preload=np.zeros(3))


def test_unknown_zone_flow_counts_per_class(tmp_path):
    net = gmns_example(tmp_path)
    (tmp_path / "demand.csv").write_text("o_zone_id,d_zone_id,volume\n7,8,60\n9,8,5\n")
    one = pytraf.Demand.from_gmns(str(tmp_path / "demand.csv"), skip_unknown_zones=True)
    other = pytraf.Demand.from_gmns(str(tmp_path / "demand.csv"), skip_unknown_zones=True)
    shared = net.assign(
        [pytraf.TrafficClass(one, name="a"), pytraf.TrafficClass(one, name="b")], unreachable="skip"
    )
    separate = net.assign(
        [pytraf.TrafficClass(one, name="a"), pytraf.TrafficClass(other, name="b")],
        unreachable="skip",
    )
    assert shared.unknown_zone_flow == separate.unknown_zone_flow == 10.0


def test_unknown_id_hints_survive_odd_strings():
    net = pytraf.Network.from_tables(
        {
            "from_node": [1, 2],
            "to_node": [2, 3],
            "free_flow_time": [1.0, 1.0],
            "capacity": [10.0, 10.0],
        }
    )
    for odd in ("99999999999999999999", "²", "-", "", " 7 "):
        demand = pytraf.Demand.from_table({"origin": [odd], "destination": [3], "flow": [1.0]})
        with pytest.raises(ValueError, match=r"node id\(s\) not in the network"):
            net.assign(demand)
    with pytest.raises(ValueError, match="must fit in 64 bits"):  # as an integer it is not an id
        pytraf.Demand.from_table(
            {"origin": [99999999999999999999], "destination": [3], "flow": [1.0]}
        )


def test_per_link_values_must_be_one_dimensional():
    net = keyed_network()
    demand = pytraf.Demand.from_table(TEN)
    frame = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]})
    with pytest.raises(ValueError, match="link_preload must be one-dimensional"):
        net.assign(demand, link_preload=frame)
    with pytest.raises(ValueError, match="extra_link_cost must be one-dimensional"):
        pytraf.TrafficClass(demand, extra_link_cost=frame)
    with pytest.raises(ValueError, match="allowed_links must be one-dimensional"):
        pytraf.TrafficClass(demand, allowed_links=np.ones((2, 2), dtype=bool))


def test_a_named_index_level_works_as_an_id_column():
    links, trips = sioux_tables()
    by_column = pytraf.Network.from_tables(links)
    indexed = links.set_index("link_id")
    by_index = pytraf.Network.from_tables(indexed)
    assert by_index.link_ids.tolist() == by_column.link_ids.tolist()
    # An index of ids is explicit ids, so warm starts match by id even after removing a row.
    demand = pytraf.Demand.from_table(trips)
    base = by_index.assign(demand, gap=1e-6)
    fewer = pytraf.Network.from_tables(indexed.drop(index=["1-2", "7-8"]))
    warm = fewer.assign(demand, gap=1e-6, warm_start=base)
    assert warm.converged and warm.diagnostics.warm_start.reassigned_flow > 0
    # Links from a filtered, reindexed frame keep their labels.
    filtered = links[links["capacity"] > 5000].set_index("link_id")
    assert pytraf.Network.from_tables(filtered).link_ids.tolist() == filtered.index.tolist()


def test_index_levels_of_every_id_column_and_multiindex_demand():
    nodes = pd.DataFrame(
        {"node_id": ["x", "y", "z"], "is_centroid": [True, False, True]}
    ).set_index("node_id")
    links = pd.DataFrame(
        {
            "link_id": ["a", "b"],
            "from_node": ["x", "y"],
            "to_node": ["y", "z"],
            "free_flow_time": [1.0, 1.0],
            "capacity": [10.0, 10.0],
        }
    ).set_index(["link_id"])
    turns = pd.DataFrame({"from_link": ["a"], "to_link": ["b"], "banned": [True]}).set_index(
        ["from_link", "to_link"]
    )
    net = pytraf.Network.from_tables(
        links.set_index(["from_node", "to_node"], append=True), turns, nodes=nodes
    )
    assert net.node_ids.tolist() == ["x", "y", "z"] and net.is_centroid.tolist() == [
        True,
        False,
        True,
    ]
    assert net.link_ids.tolist() == ["a", "b"] and net.num_turns == 0
    rows = pd.DataFrame(
        {"origin": ["x", "x", "y"], "destination": ["y", "y", "z"], "flow": [1.0, 2.0, 5.0]}
    )
    summed = rows.groupby(["origin", "destination"]).sum()
    demand = pytraf.Demand.from_table(summed)
    assert demand.origins.tolist() == ["x", "y"] and demand.flows.tolist() == [3.0, 5.0]


def test_column_and_index_level_must_agree_and_other_indexes_are_ignored():
    base = pd.DataFrame(
        {
            "link_id": ["a", "b"],
            "from_node": [0, 1],
            "to_node": [1, 2],
            "free_flow_time": [1.0, 1.0],
            "capacity": [10.0, 10.0],
        }
    )
    same = base.set_index("link_id", drop=False)
    assert pytraf.Network.from_tables(same).link_ids.tolist() == ["a", "b"]
    clash = base.set_index(pd.Index(["p", "q"], name="link_id"))
    with pytest.raises(ValueError, match="column and the index level 'link_id' hold different ids"):
        pytraf.Network.from_tables(clash)
    # An unnamed index, or one with another name, is ignored: ids are row numbers.
    plain = base.drop(columns="link_id")
    for index in (pd.Index(["p", "q"]), pd.Index(["p", "q"], name="other")):
        net = pytraf.Network.from_tables(plain.set_index(index))
        assert net.link_ids.tolist() == [0, 1]
    # Non-id columns must still be columns.
    with pytest.raises(ValueError, match="missing column 'capacity'"):
        pytraf.Network.from_tables(base.set_index("capacity"))
    with pytest.raises(ValueError, match="missing column 'flow'"):
        pytraf.Demand.from_table(
            pd.DataFrame({"origin": [0], "destination": [1]}).set_index(
                pd.Index([1.0], name="flow")
            )
        )
