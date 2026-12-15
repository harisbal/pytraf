"""Warm starts from an earlier result, matched by link id and class name."""

import numpy as np
import pytest

import pytraf

from _helpers import (
    sioux_tables,
)


def test_warm_start_on_the_same_network(sioux):
    net, demand = sioux
    base = net.assign(demand, gap=1e-8)
    assert base.diagnostics.warm_start is None
    again = net.assign(demand, gap=1e-8, warm_start=base)
    assert again.converged and again.iterations < base.iterations
    info = again.diagnostics.warm_start
    assert info.kept_paths == len(base.paths.arrays(0)["flow"]) and info.reassigned_flow == 0
    np.testing.assert_allclose(again.links.flow, base.links.flow, atol=1.0)


def test_warm_start_matches_links_by_id_after_removing_a_link():
    links, trips = sioux_tables()
    net = pytraf.Network.from_tables(links)
    demand = pytraf.Demand.from_table(trips)
    base = net.assign(demand, gap=1e-9)
    fewer = links.drop(index=[15, 26]).reset_index(drop=True)
    closed = pytraf.Network.from_tables(fewer)
    warm = closed.assign(demand, gap=1e-9, warm_start=base)  # the same demand object
    cold = closed.assign(demand, gap=1e-9)
    assert warm.converged and warm.diagnostics.warm_start.reassigned_flow > 0
    np.testing.assert_allclose(warm.links.flow, cold.links.flow, atol=1.0)
    # Matching by id means the shifted rows were not mistaken for other links.
    assert warm.diagnostics.warm_start.kept_paths > 0


def test_warm_start_matches_links_by_id_after_adding_links():
    links, trips = sioux_tables()
    demand = pytraf.Demand.from_table(trips)
    fewer = pytraf.Network.from_tables(links.drop(index=[15, 26]).reset_index(drop=True))
    base = fewer.assign(demand, gap=1e-7)
    full = pytraf.Network.from_tables(links)
    warm = full.assign(demand, gap=1e-7, warm_start=base)
    cold = full.assign(demand, gap=1e-7)
    # Every earlier path can still be driven, so nothing is reassigned.
    assert warm.diagnostics.warm_start.reassigned_flow == 0
    assert warm.converged  # a warm start is not always faster
    np.testing.assert_allclose(warm.links.flow, cold.links.flow, atol=1.0)


def test_warm_start_matches_links_by_id_after_reordering():
    links, trips = sioux_tables()
    demand = pytraf.Demand.from_table(trips)
    base = pytraf.Network.from_tables(links).assign(demand, gap=1e-9)
    shuffled = pytraf.Network.from_tables(
        links.sample(frac=1.0, random_state=4).reset_index(drop=True)
    )
    assert shuffled.link_ids.tolist() != base.network.link_ids.tolist()
    warm = shuffled.assign(demand, gap=1e-9, warm_start=base)
    info = warm.diagnostics.warm_start
    assert info.reassigned_flow == 0 and info.kept_paths == len(base.paths.arrays()["flow"])
    assert warm.iterations <= 2
    by_id = warm.links.to_pandas()["flow"].reindex(base.network.link_ids)
    np.testing.assert_allclose(by_id, base.links.flow, atol=1.0)


def test_warm_start_with_row_numbers_needs_the_same_links_in_the_same_order():
    links, trips = sioux_tables()
    plain = links.drop(columns="link_id")
    demand = pytraf.Demand.from_table(trips)
    base = pytraf.Network.from_tables(plain).assign(demand, gap=1e-6)
    same = pytraf.Network.from_tables(plain)
    assert (
        same.assign(demand, gap=1e-6, warm_start=base).diagnostics.warm_start.reassigned_flow == 0
    )
    # A removed row would shift every id after it.
    removed = pytraf.Network.from_tables(plain.drop(index=[3]).reset_index(drop=True))
    with pytest.raises(ValueError, match="link_id column"):
        removed.assign(demand, warm_start=base)
    # One side with ids is not enough.
    with pytest.raises(ValueError, match="link_id column"):
        pytraf.Network.from_tables(links.drop(index=[3])).assign(demand, warm_start=base)
    with pytest.raises(ValueError, match="link_id column"):
        pytraf.Network.from_tables(plain).assign(
            demand,
            warm_start=pytraf.Network.from_tables(links.drop(index=[3])).assign(demand, gap=1e-3),
        )


def test_warm_start_row_numbers_compare_node_ids_not_positions():
    # Both have two links and positions (0 -> 1, 1 -> 2), but the node ids differ.
    a = pytraf.Network.from_tables(
        {
            "from_node": [10, 20],
            "to_node": [20, 30],
            "free_flow_time": [1.0, 1.0],
            "capacity": [10.0, 10.0],
        }
    )
    b = pytraf.Network.from_tables(
        {
            "from_node": [10, 20],
            "to_node": [20, 40],
            "free_flow_time": [1.0, 1.0],
            "capacity": [10.0, 10.0],
        }
    )
    base = a.assign(pytraf.Demand.from_table({"origin": [10], "destination": [30], "flow": [1.0]}))
    with pytest.raises(ValueError, match="link_id column"):
        b.assign(
            pytraf.Demand.from_table({"origin": [10], "destination": [40], "flow": [1.0]}),
            warm_start=base,
        )
    # Integer and string ends are different nodes too.
    c = pytraf.Network.from_tables(
        {
            "from_node": ["10", "20"],
            "to_node": ["20", "30"],
            "free_flow_time": [1.0, 1.0],
            "capacity": [10.0, 10.0],
        }
    )
    with pytest.raises(ValueError, match="link_id column"):
        c.assign(
            pytraf.Demand.from_table({"origin": ["10"], "destination": ["30"], "flow": [1.0]}),
            warm_start=base,
        )


def test_warm_start_matches_classes_by_name(sioux):
    net, demand = sioux
    cars = pytraf.TrafficClass(demand, name="cars")
    trucks = pytraf.TrafficClass(demand, pce=0.1, name="trucks")
    base = net.assign([cars, trucks], gap=1e-6)
    swapped = net.assign([trucks, cars], gap=1e-6, warm_start=base)
    assert swapped.diagnostics.warm_start.reassigned_flow == 0
    only_new = pytraf.TrafficClass(demand, name="buses")
    partly = net.assign([cars, only_new], gap=1e-4, warm_start=base)
    assert partly.diagnostics.warm_start.reassigned_flow == pytest.approx(demand.total())
    with pytest.raises(ValueError, match="no class in common"):
        net.assign(only_new, warm_start=base)


def test_warm_start_with_no_link_id_in_common_is_an_error():
    ends = {
        "from_node": [0, 1],
        "to_node": [1, 2],
        "free_flow_time": [1.0, 1.0],
        "capacity": [10.0, 10.0],
    }
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [2], "flow": [1.0]})
    ints = pytraf.Network.from_tables({**ends, "link_id": [1, 2]})
    strings = pytraf.Network.from_tables({**ends, "link_id": ["1", "2"]})
    base = ints.assign(demand)
    with pytest.raises(ValueError, match="no link id"):
        strings.assign(demand, warm_start=base)
