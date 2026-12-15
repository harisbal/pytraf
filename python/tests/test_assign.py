"""Assignments: Sioux Falls against its published equilibrium, classes, preloads."""

import threading

import numpy as np
import pandas as pd
import pytest

import pytraf

from _helpers import (
    DATA,
    PUBLISHED_OBJECTIVE,
    read_trip_table,
    two_parallel_links,
)


def test_published_equilibrium(sioux, published):
    net, demand = sioux
    result = net.assign(demand, gap=1e-8)
    assert result.converged and result.relative_gap <= 1e-8
    assert abs(result.diagnostics.objective - PUBLISHED_OBJECTIVE) < 0.01
    assert np.abs(result.links.by_class[0] - published).max() < 0.1
    assert result.links.by_class[0].dtype == np.float64
    assert result.turns.by_class[0].shape == (net.num_turns,)
    assert len(result.diagnostics.sweep_gaps) == result.iterations
    assert "converged=True" in repr(result)


def test_tables_and_dataframes_build_the_same_model(sioux):
    net, _ = sioux
    from_node, to_node = net.link_nodes()
    raw = pd.read_csv(
        DATA / "SiouxFalls_net.tntp",
        sep=r"\s+",
        skiprows=8,
        comment="~",
        names=[
            "init",
            "term",
            "capacity",
            "length",
            "fftt",
            "b",
            "power",
            "speed",
            "toll",
            "type",
            "end",
        ],
    )
    links = pd.DataFrame(
        {
            "from_node": raw["init"] - 1,
            "to_node": raw["term"] - 1,
            "free_flow_time": raw["fftt"],
            "capacity": raw["capacity"],
            "b": raw["b"],
            "power": raw["power"],
        }
    )
    assert (links["from_node"].to_numpy() == from_node).all()
    assert (links["to_node"].to_numpy() == to_node).all()
    rebuilt = pytraf.Network.from_tables(links)
    assert (rebuilt.num_nodes, rebuilt.num_links, rebuilt.num_turns) == (24, 76, 178)

    o, d, q = read_trip_table()
    demand = pytraf.Demand.from_table(pd.DataFrame({"origin": o, "destination": d, "flow": q}))
    assert demand.total() == 360_600.0
    a = rebuilt.assign(demand, gap=1e-9)
    b = net.assign(demand, gap=1e-9)
    assert np.allclose(a.links.by_class[0], b.links.by_class[0], atol=1e-6)


def test_paths_table_is_consistent(sioux):
    net, demand = sioux
    result = net.assign(demand, gap=1e-6)
    paths = result.paths.arrays()
    n = len(paths["flow"])
    assert len(paths["origin"]) == len(paths["destination"]) == n
    assert len(paths["link_offsets"]) == n + 1
    assert paths["link_offsets"][-1] == len(paths["links"])
    assert (paths["flow"] > 0).all()
    assert abs(paths["flow"].sum() - 360_600.0) < 1e-6
    # Link flows rebuilt from the paths match the reported ones.
    rebuilt = np.zeros(net.num_links)
    counts = np.diff(paths["link_offsets"])
    np.add.at(rebuilt, paths["links"], np.repeat(paths["flow"], counts))
    assert np.allclose(rebuilt, result.links.by_class[0], atol=1e-6)


@pytest.mark.parametrize(
    "order", ["fixed", "shuffle", "alternate", "largest_gap", "largest_demand", "smallest_demand"]
)
def test_every_origin_order_converges(sioux, published, order):
    net, demand = sioux
    result = net.assign(demand, gap=1e-6, order=order, seed=3)
    assert result.converged
    assert np.abs(result.links.by_class[0] - published).max() < 5.0  # 1e-6 gap: a few vehicles


def test_iteration_limit_is_reported(sioux):
    net, demand = sioux
    result = net.assign(demand, gap=1e-12, max_iter=3)
    assert not result.converged and result.iterations == 3


def test_chunk_size_and_threads(sioux, published):
    net, demand = sioux
    sequential = net.assign(demand, gap=1e-8, chunk_size=1)
    chunked = net.assign(demand, gap=1e-8, chunk_size=8)
    assert sequential.converged and chunked.converged
    assert np.abs(chunked.links.by_class[0] - published).max() < 0.1
    # The same chunk size gives bit-identical answers whatever the number of threads.
    one = net.assign(demand, gap=1e-7, chunk_size=8, threads=1)
    four = net.assign(demand, gap=1e-7, chunk_size=8, threads=4)
    assert np.array_equal(one.links.by_class[0], four.links.by_class[0])
    with pytest.raises(ValueError, match="threads must be at least 1"):
        net.assign(demand, threads=0)


def test_phase_times(sioux):
    net, demand = sioux
    times = net.assign(demand, gap=1e-6).diagnostics.times
    assert set(times) == {
        "initial_assignment",
        "shortest_paths",
        "flow_updates",
        "sweep_rebuild",
        "gap_checks",
    }
    assert all(t >= 0.0 for t in times.values())
    assert times["shortest_paths"] > 0.0


def test_assign_releases_the_gil(sioux):
    net, demand = sioux
    results = []

    def work():
        results.append(net.assign(demand, gap=1e-7).relative_gap)

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 4 and all(g <= 1e-7 for g in results)


def test_two_classes_split_reproduce_the_published_equilibrium(sioux, published):
    net, _ = sioux
    o, d, q = read_trip_table()
    cars = pytraf.Demand.from_table({"origin": o, "destination": d, "flow": 0.6 * q})
    vans = pytraf.Demand.from_table({"origin": o, "destination": d, "flow": 0.4 * q})
    result = net.assign([cars, vans], gap=1e-8)
    assert result.converged and len(result.links.by_class) == 2
    total = result.links.by_class[0] + result.links.by_class[1]
    assert np.abs(total - published).max() < 0.1
    assert np.abs(result.links.volume - published).max() < 0.1
    assert np.isnan(result.diagnostics.objective)  # not defined for several classes


def test_objective_only_for_a_single_unit_pce_class(sioux):
    net, demand = sioux
    assert not np.isnan(net.assign(demand, gap=1e-4).diagnostics.objective)
    heavy = pytraf.TrafficClass(demand, pce=2.0)
    assert np.isnan(net.assign(heavy, gap=1e-4).diagnostics.objective)


def test_toll_and_ban_have_closed_form_equilibria():
    net = two_parallel_links()
    ten = pytraf.Demand.from_table({"origin": [0], "destination": [1], "flow": [10.0]})
    toll = pytraf.TrafficClass(ten, extra_link_cost=np.array([5.0, 0.0]))
    result = net.assign([ten, toll], gap=1e-10)
    a, b = result.links.by_class
    assert np.allclose(a, [10.0, 0.0], atol=1e-6)
    assert np.allclose(b, [2.5, 7.5], atol=1e-6)

    twenty_five = pytraf.Demand.from_table({"origin": [0], "destination": [1], "flow": [25.0]})
    banned = pytraf.TrafficClass(ten, allowed_links=np.array([False, True]))
    result = net.assign([twenty_five, banned], gap=1e-10)
    a, b = result.links.by_class
    assert np.allclose(a, [22.5, 2.5], atol=1e-6)
    assert np.allclose(b, [0.0, 10.0], atol=1e-6)


def test_pce_loads_the_network_by_its_weight():
    net = two_parallel_links()
    fifteen = pytraf.Demand.from_table({"origin": [0], "destination": [1], "flow": [15.0]})
    result = net.assign(pytraf.TrafficClass(fifteen, pce=2.0), gap=1e-10)
    assert np.allclose(result.links.volume, [20.0, 10.0], atol=1e-6)
    assert np.allclose(result.links.by_class[0], [10.0, 5.0], atol=1e-6)


def test_preload_acts_like_fixed_traffic():
    # c1 = 10 + v1, c2 = 20 + v2 with 10 trips and 5 fixed vehicles on link 1:
    # 15 + x = 20 + (10 - x) gives x = 7.5.
    net = two_parallel_links()
    ten = pytraf.Demand.from_table({"origin": [0], "destination": [1], "flow": [10.0]})
    result = net.assign(ten, gap=1e-10, link_preload=np.array([5.0, 0.0]))
    np.testing.assert_allclose(result.links.by_class[0], [7.5, 2.5], atol=1e-6)
    np.testing.assert_allclose(result.links.time, [22.5, 22.5], atol=1e-6)
    np.testing.assert_allclose(result.links.preload, [5.0, 0.0])
    # The volume the delays see includes the preload; flow is the assigned vehicles only.
    np.testing.assert_allclose(result.links.volume, [12.5, 2.5], atol=1e-6)
    np.testing.assert_allclose(result.links.voc, result.links.volume / net.capacity)
    assert result.turns.preload is None

    # The same as five vehicles that can only use link 1.
    five = pytraf.Demand.from_table({"origin": [0], "destination": [1], "flow": [5.0]})
    fixed = pytraf.TrafficClass(five, allowed_links=np.array([True, False]))
    both = net.assign([ten, fixed], gap=1e-10)
    np.testing.assert_allclose(both.links.by_class[0], result.links.by_class[0], atol=1e-6)


def test_zero_preload_changes_nothing_and_bad_preloads_are_rejected(sioux):
    net, demand = sioux
    plain = net.assign(demand, gap=1e-6)
    zero = net.assign(
        demand, gap=1e-6, link_preload=np.zeros(net.num_links), turn_preload=np.zeros(net.num_turns)
    )
    np.testing.assert_array_equal(zero.links.by_class[0], plain.links.by_class[0])
    assert zero.diagnostics.objective == plain.diagnostics.objective
    with pytest.raises(ValueError, match="link_preload has 3 entries"):
        net.assign(demand, link_preload=np.zeros(3))
    with pytest.raises(ValueError, match="non-negative"):
        net.assign(demand, turn_preload=np.full(net.num_turns, -1.0))
