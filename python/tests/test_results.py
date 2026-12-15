"""Tables, the grouped result, options, classes and immutable objects."""

import numpy as np
import pytest

import pytraf

from _helpers import (
    DATA,
    home_to_work,
    ring_links,
    two_turn_routes,
    two_zone_network,
)


def test_tables_match_the_arrays():
    net, demand = home_to_work()
    result = net.assign(demand, gap=1e-10)

    links = result.links.to_pandas()
    assert list(links.columns) == ["from_node", "to_node", "flow", "volume", "voc", "time"]
    assert links.index.name == "link_id" and links.index.tolist() == [0, 1, 2, 3, 4]
    np.testing.assert_array_equal(links["flow"], result.links.by_class[0])
    np.testing.assert_allclose(links["voc"], result.links.volume / net.capacity)

    turns = result.turns.to_pandas()
    assert list(turns.columns) == ["from_link", "to_link", "node", "flow", "volume", "time"]
    np.testing.assert_array_equal(turns["node"], [1, 2, 2, 1])

    # Every used path has the same time at equilibrium, and the times add up.
    paths = result.paths.to_pandas()
    assert sorted(paths["links"]) == [(0, 1), (2, 3), (2, 4, 1)]
    np.testing.assert_allclose(paths["time"], paths["time"].iloc[0], rtol=1e-6)
    expected = [sum(result.links.time[list(p)]) for p in paths["links"]]
    np.testing.assert_allclose(paths["time"], expected)
    long = paths.explode("links")
    assert long.loc[long["links"] == 4, "flow"].sum() == pytest.approx(result.links.by_class[0][4])


def test_tables_label_classes_and_preloads():
    net, demand = home_to_work()
    trucks = pytraf.TrafficClass(
        pytraf.Demand.from_table({"origin": [0], "destination": [3], "flow": [200.0]}),
        pce=2.5,
        allowed_links=np.array([True, True, False, False, False]),
        name="trucks",
    )
    result = net.assign([demand, trucks], link_preload=np.full(5, 10.0))
    assert result.class_names == ["0", "trucks"]

    links = result.links.to_pandas()
    assert {"flow_0", "flow_trucks", "preload"} <= set(links.columns)
    np.testing.assert_allclose(links["flow"], links["flow_0"] + links["flow_trucks"])
    # volume = vehicles * PCE + preload, and voc is volume over capacity.
    np.testing.assert_allclose(links["volume"], links["flow_0"] + 2.5 * links["flow_trucks"] + 10.0)
    np.testing.assert_allclose(links["voc"], links["volume"] / net.capacity)
    np.testing.assert_allclose(result.links.volume, links["volume"])

    paths = result.paths.to_pandas()
    assert set(paths["class"]) == {"0", "trucks"}
    assert list(result.paths.to_pandas("trucks")["links"]) == [(0, 1)]


def test_volume_includes_the_preload_for_links_and_turns():
    delays = {
        "from_link": [0, 2],
        "to_link": [1, 3],
        "delay_free_flow": [2.0, 5.0],
        "delay_capacity": [10.0, 1.0],
        "delay_b": [1.0, 0.0],
        "delay_power": [1.0, 1.0],
    }
    net, demand = two_turn_routes(delays)
    plain = net.assign(demand, gap=1e-10)
    np.testing.assert_allclose(plain.links.volume, plain.links.flow)
    np.testing.assert_allclose(plain.turns.volume, plain.turns.flow)

    loaded = net.assign(
        demand,
        gap=1e-10,
        link_preload=np.array([1.0, 2.0, 3.0, 4.0]),
        turn_preload=np.array([5.0, 0.0]),
    )
    np.testing.assert_allclose(
        loaded.links.volume, loaded.links.flow + np.array([1.0, 2.0, 3.0, 4.0])
    )
    np.testing.assert_allclose(loaded.turns.volume, loaded.turns.flow + np.array([5.0, 0.0]))
    np.testing.assert_allclose(loaded.links.preload, [1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(loaded.links.voc, loaded.links.volume / net.capacity)
    assert (loaded.links.volume >= loaded.links.flow).all()
    # The tables agree with the arrays, and the times follow the volume.
    np.testing.assert_allclose(loaded.links.to_pandas()["volume"], loaded.links.volume)
    np.testing.assert_allclose(loaded.turns.to_pandas()["volume"], loaded.turns.volume)
    np.testing.assert_allclose(loaded.links.time, 3.0)  # b = 0: the preload does not slow links
    # The turn delay of 2 + 0.2 v is evaluated at the volume with the preload.
    expected = 2.0 + 0.2 * loaded.turns.volume[0]
    np.testing.assert_allclose(loaded.turns.time[0], expected)


def two_class_result():
    net = two_zone_network()
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [2], "flow": [3.0]})
    cars = pytraf.TrafficClass(demand, name="cars")
    trucks = pytraf.TrafficClass(demand, pce=2.0, name="trucks")
    return net, net.assign([cars, trucks], gap=1e-8)


def test_result_groups_agree_with_each_other():
    net, result = two_class_result()
    links = result.links
    assert links.by_class["cars"] is links.by_class[0]
    assert links.by_class.names == ["cars", "trucks"]
    np.testing.assert_allclose(links.flow, links.by_class[0] + links.by_class[1])
    np.testing.assert_allclose(links.volume, links.by_class[0] + 2.0 * links.by_class[1])
    np.testing.assert_allclose(links.voc, links.volume / net.capacity)
    assert links.preload is None and result.turns.preload is None
    with pytest.raises(KeyError, match="no class named 'vans'"):
        links.by_class["vans"]
    assert not links.flow.flags.writeable  # cached arrays cannot be edited by accident
    table = links.to_pandas()
    assert list(table["flow_trucks"]) == list(links.by_class["trucks"])
    assert result.paths.to_pandas()["class"].tolist() == ["cars", "trucks"]
    assert result.paths.to_pandas("trucks")["class"].tolist() == ["trucks"]


def test_diagnostics_and_summary():
    _, result = two_class_result()
    d = result.diagnostics
    assert len(d.sweep_gaps) == result.iterations
    assert set(d.times) >= {"shortest_paths", "flow_updates"}
    assert np.isnan(d.objective)  # several classes
    text = result.summary()
    assert "converged after" in text and "2 classes" in text
    assert "cars" in text and "trucks" in text and "busiest link" in text
    assert "left out" not in text
    assert repr(result).startswith("AssignResult(converged=True")


def test_summary_reports_demand_left_out():
    net = two_zone_network()
    demand = pytraf.Demand.from_table({"origin": [0, 2], "destination": [2, 0], "flow": [3.0, 4.0]})
    result = net.assign(demand, unreachable="skip")
    assert result.unrouted.flow == 4.0 and len(result.unrouted) == 1
    assert "4.0 trips left out" in result.summary()


def test_options_are_string_enums_that_check_their_values():
    net = two_zone_network()
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [2], "flow": [3.0]})
    assert pytraf.Order.SHUFFLE == "shuffle" and str(pytraf.Order.LARGEST_GAP) == "largest_gap"
    by_enum = net.assign(demand, order=pytraf.Order.SHUFFLE, seed=2)
    by_name = net.assign(demand, order="shuffle", seed=2)
    np.testing.assert_array_equal(by_enum.links.flow, by_name.links.flow)
    with pytest.raises(
        ValueError, match=r"unknown order 'sideways': use one of 'fixed', 'shuffle'"
    ):
        net.assign(demand, order="sideways")
    with pytest.raises(ValueError, match="unknown unreachable"):
        net.assign(demand, unreachable="ignore")
    assert net.assign(demand, unreachable=pytraf.Unreachable.SKIP).unrouted.flow == 0.0


def test_options_after_classes_are_keyword_only():
    net = two_zone_network()
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [2], "flow": [3.0]})
    with pytest.raises(TypeError):
        net.assign(demand, 1e-6)
    with pytest.raises(TypeError):
        pytraf.assign(net, demand, 1e-6)


def test_function_and_method_are_the_same():
    net = two_zone_network()
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [2], "flow": [3.0]})
    np.testing.assert_array_equal(
        pytraf.assign(net, demand).links.flow, net.assign(demand).links.flow
    )


def test_unreachable_error_names_the_pairs():
    net = pytraf.Network.from_tables(
        {"from_node": [0], "to_node": [1], "free_flow_time": [1.0], "capacity": [10.0]},
        nodes={"node_id": range(8)},
    )
    pairs = [(0, d) for d in range(2, 8)]  # six pairs have no path
    demand = pytraf.Demand.from_table(
        {"origin": [o for o, _ in pairs], "destination": [d for _, d in pairs], "flow": [2.0] * 6}
    )
    with pytest.raises(ValueError) as error:
        net.assign(demand)
    message = str(error.value)
    assert "6 origin-destination pair(s) carrying 12 trips" in message
    assert "0 -> 2 (class 0, 2 trips)" in message and "and 1 more" in message
    assert "unreachable='skip'" in message


def test_unreachable_error_names_your_ids_not_positions():
    links = {
        "link_id": ["a"],
        "from_node": ["x"],
        "to_node": ["y"],
        "free_flow_time": [1.0],
        "capacity": [10.0],
    }
    net = pytraf.Network.from_tables(links, nodes={"node_id": ["w", "y", "x", "z"]})
    demand = pytraf.Demand.from_table({"origin": ["x"], "destination": ["z"], "flow": [2.0]})
    with pytest.raises(ValueError, match=r"'x' -> 'z' \(class 0, 2 trips\)"):
        net.assign(demand)


def test_table_is_gone_and_the_names_before_0_2_are_gone():
    net, result = two_class_result()
    for group in (result.links, result.turns, result.paths, result.unrouted):
        assert not hasattr(group, "table")
    for name in (
        "link_volume",
        "turn_volume",
        "link_time",
        "link_flow",
        "unrouted_flow",
        "sweep_gaps",
        "times",
        "class_link_flow",
        "objective",
        "link_table",
        "path_table",
        "unrouted_table",
    ):
        assert not hasattr(result, name), name
    with pytest.raises(TypeError):
        result.paths(1)
    with pytest.raises(TypeError):
        result.unrouted()
    assert not hasattr(result.unrouted, "total")
    assert not hasattr(net, "is_endpoint")
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [0], "flow": [5.0]})
    assert not hasattr(demand, "skipped_flow") and not hasattr(demand, "unknown_zone_flow")


def test_removed_arguments_and_constructors():
    links = {
        "from_node": [0, 1],
        "to_node": [1, 2],
        "free_flow_time": [1.0, 1.0],
        "capacity": [10.0, 10.0],
    }
    with pytest.raises(TypeError):
        pytraf.Network.from_tables(links, num_nodes=3)
    with pytest.raises(TypeError):
        pytraf.Network.from_tables(links, is_centroid=[False, True, False])
    with pytest.raises(TypeError):
        pytraf.Network.from_tables(links, is_endpoint=[False, True, False])
    with pytest.raises(TypeError, match="from_tables"):
        pytraf.Network(3, np.array([0, 1]), np.array([1, 2]), np.ones(2), np.full(2, 10.0))
    with pytest.raises(TypeError, match="from_table"):
        pytraf.Demand(3, np.array([0]), np.array([1]), np.ones(1))
    net = pytraf.Network.from_tables(links)
    with pytest.raises(TypeError):  # the network is no longer an argument
        pytraf.Demand.from_table(net, {"origin": [0], "destination": [2], "flow": [1.0]})
    with pytest.raises(TypeError):
        pytraf.Demand.from_tntp(net, str(DATA / "SiouxFalls_trips.tntp"))
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [2], "flow": [1.0]})
    with pytest.raises(TypeError):
        net.assign(demand, link_map=np.arange(2))
    with pytest.raises(TypeError):
        pytraf.Network.from_gmns("x", zone_nodes_are_endpoints=True)


def three_class_result():
    net, demand = home_to_work()
    trucks = pytraf.TrafficClass(
        pytraf.Demand.from_table({"origin": [0], "destination": [3], "flow": [200.0]}),
        pce=2.5,
        allowed_links=np.array([True, True, False, False, False]),
        name="trucks",
    )
    buses = pytraf.TrafficClass(
        pytraf.Demand.from_table({"origin": [0], "destination": [3], "flow": [50.0]}), name="buses"
    )
    cars = pytraf.TrafficClass(demand, name="cars")
    return net, net.assign([cars, trucks, buses], gap=1e-9)


def test_classes_are_selected_by_name_or_position_and_default_to_all():
    _, result = three_class_result()
    paths = result.paths
    everything = paths.arrays()
    assert set(everything["class_index"].tolist()) == {0, 1, 2}
    assert everything["link_offsets"][-1] == len(everything["links"])
    assert len(everything["link_offsets"]) == len(everything["flow"]) + 1
    assert everything["flow"].sum() == pytest.approx(3250.0)
    for k, name in enumerate(["cars", "trucks", "buses"]):
        by_name, by_position = paths.arrays(name), paths.arrays(k)
        for key in by_name:
            np.testing.assert_array_equal(by_name[key], by_position[key])
        assert (by_name["class_index"] == k).all()
        # The one-class arrays are the class's slice of the combined ones.
        rows = everything["class_index"] == k
        np.testing.assert_array_equal(everything["flow"][rows], by_name["flow"])
        np.testing.assert_array_equal(everything["time"][rows], by_name["time"])
        # Offsets still delimit each path's links in the combined arrays.
        offsets, links = everything["link_offsets"], everything["links"]
        combined = [links[a:b].tolist() for a, b, r in zip(offsets[:-1], offsets[1:], rows) if r]
        single = [
            by_name["links"][a:b].tolist()
            for a, b in zip(by_name["link_offsets"][:-1], by_name["link_offsets"][1:])
        ]
        assert combined == single
    assert paths.arrays("trucks")["flow"].sum() == pytest.approx(200.0)

    table = paths.to_pandas()
    assert table["class"].unique().tolist() == ["cars", "trucks", "buses"]
    assert paths.to_pandas("buses")["flow"].sum() == pytest.approx(50.0)
    assert paths.to_pandas(1).equals(paths.to_pandas("trucks"))
    assert result.links.by_class["buses"] is result.links.by_class[2]
    assert result.unrouted.by_class["trucks"] == 0.0

    with pytest.raises(KeyError, match="no class named 'vans'"):
        paths.arrays("vans")
    with pytest.raises(KeyError):
        paths.to_pandas("vans")
    with pytest.raises(IndexError, match="class 3 out of range"):
        paths.arrays(3)
    with pytest.raises(IndexError):
        paths.to_pandas(-1)
    with pytest.raises(TypeError):
        paths.arrays(1.5)


def test_a_single_class_result_has_a_class_array_too():
    net, demand = home_to_work()
    p = net.assign(demand).paths.arrays()
    assert p["class_index"].tolist() == [0] * len(p["flow"])


def test_duplicate_class_names_are_an_error():
    net, demand = home_to_work()
    with pytest.raises(ValueError, match="two classes are named 'cars'"):
        net.assign(
            [pytraf.TrafficClass(demand, name="cars"), pytraf.TrafficClass(demand, name="cars")]
        )
    # A name that equals another class's position counts too.
    with pytest.raises(ValueError, match="two classes are named '0'"):
        net.assign([demand, pytraf.TrafficClass(demand, name="0")])
    assert net.assign([pytraf.TrafficClass(demand, name="a"), demand]).class_names == ["a", "1"]


def test_unrouted_flow_is_the_sum_over_classes():
    net = two_zone_network()
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [2], "flow": [3.0]})
    cars = pytraf.TrafficClass(demand, name="cars")
    trucks = pytraf.TrafficClass(demand, name="trucks", allowed_links=np.array([True, False]))
    vans = pytraf.TrafficClass(demand, name="vans", allowed_links=np.array([False, True]))
    result = net.assign([cars, trucks, vans], unreachable="skip")
    assert result.unrouted.flow == 6.0
    assert list(result.unrouted.by_class) == [0.0, 3.0, 3.0]
    assert result.unrouted.by_class["vans"] == 3.0
    assert len(result.unrouted) == 2


def test_objects_are_immutable_and_arrays_read_only():
    net, demand = home_to_work()
    cls = pytraf.TrafficClass(demand, name="x", allowed_links=np.ones(5, dtype=bool))
    for obj in (net, demand, cls):
        with pytest.raises(AttributeError):
            obj.new_attribute = 1
    with pytest.raises(AttributeError):
        net.num_links = 3
    with pytest.raises(AttributeError):
        demand.flows = 3
    assert not net.link_ids.flags.writeable and not net.node_ids.flags.writeable
    assert not demand.flows.flags.writeable
    # Changing the input afterwards changes nothing.
    flows = np.array([5.0])
    owned = pytraf.Demand.from_table({"origin": [0], "destination": [3], "flow": flows})
    flows[0] = 99.0
    assert owned.total() == 5.0
    assert cls.name == "x" and cls.pce == 1.0 and cls.demand is demand
    with pytest.raises(TypeError, match="demand must be a Demand"):
        pytraf.TrafficClass("demand")


def test_demand_ids_come_back_as_given():
    trips = {"origin": [5, 5, 9], "destination": [9, 7, 5], "flow": [1.0, 2.0, 3.0]}
    demand = pytraf.Demand.from_table(trips)
    assert demand.origins.tolist() == [5, 5, 9] and demand.destinations.tolist() == [9, 7, 5]
    assert demand.flows.tolist() == [1.0, 2.0, 3.0] and len(demand) == 3
    strings = pytraf.Demand.from_table({**trips, "origin": ["b", "b", "z"]})
    assert strings.origins.tolist() == ["b", "b", "z"]
    assert repr(demand) == "Demand(rows=3, total=6.0)"


def test_tntp_node_ids_stay_zero_based(sioux):
    net, demand = sioux
    assert net.node_ids.tolist() == list(range(24))
    assert net.link_ids.tolist() == list(range(76))
    assert demand.origins.min() == 0 and demand.destinations.max() == 23
    assert demand.total() == 360_600.0
    from_node, to_node = net.link_nodes()
    assert (from_node[0], to_node[0]) == (0, 1)  # the file's "1 2" is link 0


def test_function_and_method_agree_on_ids():
    net = pytraf.Network.from_tables(ring_links())
    demand = pytraf.Demand.from_table({"origin": [10], "destination": [40], "flow": [100.0]})
    a, b = pytraf.assign(net, demand), net.assign(demand)
    assert a.links.to_pandas().equals(b.links.to_pandas())
    assert a.network is net


def test_pandas_is_needed_only_for_to_pandas():
    code = """
import sys
sys.modules["pandas"] = None   # an import now raises ImportError
import numpy as np, pytraf
links = {"link_id": ["a", "b"], "from_node": ["x", "y"], "to_node": ["y", "z"],
         "free_flow_time": np.ones(2), "capacity": np.full(2, 10.0)}
net = pytraf.Network.from_tables(links, nodes={"node_id": ["x", "y", "z"]})
demand = pytraf.Demand.from_table({"origin": ["x"], "destination": ["z"], "flow": [3.0]})
r = net.assign([demand], link_preload={"a": 1.0})
assert r.links.volume.tolist() == [4.0, 3.0]
r.paths.arrays(); r.unrouted.arrays(); r.summary()
try:
    r.links.to_pandas()
except ImportError as e:
    print("ok", e)
"""
    import subprocess
    import sys

    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.startswith("ok"), out.stderr


def test_a_large_string_demand_is_resolved_without_a_python_loop_per_row():
    rng = np.random.default_rng(0)
    n = 300_000
    names = np.array([f"zone-{i}" for i in range(50)])
    links = {
        "from_node": names[:-1],
        "to_node": names[1:],
        "free_flow_time": np.ones(49),
        "capacity": np.full(49, 1e6),
    }
    net = pytraf.Network.from_tables(links)
    o = rng.integers(0, 49, n)
    demand = pytraf.Demand.from_table(
        {"origin": names[o], "destination": names[o + 1], "flow": np.ones(n)}
    )
    result = net.assign(demand, gap=1e-3, max_iter=2)
    assert result.paths.arrays()["flow"].sum() == pytest.approx(n)
