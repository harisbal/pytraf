"""Bad input and demand that cannot be routed."""

import numpy as np
import pytest

import pytraf

from _helpers import (
    two_turn_routes,
    two_zone_network,
)


def test_bad_input_raises_value_error(sioux):
    net, demand = sioux
    with pytest.raises(ValueError, match="unknown order"):
        net.assign(demand, order="sideways")
    with pytest.raises(ValueError, match="at least one class"):
        net.assign([])
    with pytest.raises(ValueError, match="must be a Demand"):
        net.assign("demand")
    with pytest.raises(ValueError, match="missing column 'capacity'"):
        pytraf.Network.from_tables({"from_node": [0], "to_node": [1], "free_flow_time": [1.0]})
    with pytest.raises(ValueError, match="not in `nodes`: 5"):  # a node the table lacks
        pytraf.Network.from_tables(
            {"from_node": [0], "to_node": [5], "free_flow_time": [1.0], "capacity": [1.0]},
            nodes={"node_id": [0, 1]},
        )
    with pytest.raises(ValueError, match=r"not an allowed turn|NotAdjacent"):
        two_turn_routes({"from_link": [0], "to_link": [3], "penalty": [1.0]})
    with pytest.raises(ValueError, match="all of delay_free_flow"):
        two_turn_routes({"from_link": [0], "to_link": [1], "delay_free_flow": [1.0]})
    with pytest.raises(ValueError, match=r"InvalidClass|pce"):
        net.assign(pytraf.TrafficClass(demand, pce=0.0))
    with pytest.raises(IndexError):
        net.assign(demand, gap=1e-3).paths.arrays(4)


def test_unreachable_demand_is_an_error():
    net = pytraf.Network.from_tables(
        {"from_node": [0], "to_node": [1], "free_flow_time": [1.0], "capacity": [10.0]},
        nodes={"node_id": [0, 1, 2]},
    )
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [2], "flow": [1.0]})
    with pytest.raises(ValueError, match="no allowed path serves"):
        net.assign(demand)


def test_skip_unreachable_assigns_the_rest_and_reports_the_rest():
    net = two_zone_network()
    trips = {"origin": [0, 2, 0], "destination": [2, 0, 3], "flow": [10.0, 4.0, 1.5]}
    demand = pytraf.Demand.from_table(trips)
    result = net.assign(demand, unreachable="skip")
    assert result.converged
    assert result.links.by_class[0].tolist() == [10.0, 10.0]
    assert result.unrouted.flow == 5.5 and result.unrouted.by_class[0] == 5.5
    table = result.unrouted.to_pandas().sort_values("origin").reset_index(drop=True)
    assert table.to_dict("list") == {"origin": [0, 2], "destination": [3, 0], "flow": [1.5, 4.0]}


def test_skip_unreachable_reports_per_class_and_honours_allowed_links():
    net = two_zone_network()
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [2], "flow": [3.0]})
    cars = pytraf.TrafficClass(demand, name="cars")
    trucks = pytraf.TrafficClass(demand, name="trucks", allowed_links=np.array([True, False]))
    result = net.assign([cars, trucks], unreachable="skip")
    assert result.unrouted.flow == 3.0 and list(result.unrouted.by_class) == [0.0, 3.0]
    assert result.unrouted.by_class["trucks"] == 3.0
    assert result.links.by_class[0].tolist() == [3.0, 3.0]
    assert result.links.by_class[1].tolist() == [0.0, 0.0]
    table = result.unrouted.to_pandas()
    assert table["class"].tolist() == ["trucks"]
    with pytest.raises(ValueError, match="no allowed path serves"):
        net.assign([cars, trucks])


def test_skip_unreachable_with_nothing_left_to_route():
    net = two_zone_network()
    demand = pytraf.Demand.from_table({"origin": [2], "destination": [0], "flow": [4.0]})
    result = net.assign(demand, unreachable="skip")
    assert result.converged
    assert result.links.by_class[0].tolist() == [0.0, 0.0]
    assert result.unrouted.flow == 4.0


def test_skip_unreachable_changes_nothing_when_all_demand_is_routable():
    net = two_zone_network()
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [2], "flow": [10.0]})
    plain = net.assign(demand)
    skipped = net.assign(demand, unreachable="skip")
    assert skipped.links.by_class[0].tolist() == plain.links.by_class[0].tolist()
    assert skipped.unrouted.flow == 0.0
    assert len(skipped.unrouted.to_pandas()) == 0


def test_unreachable_option_is_validated():
    net = two_zone_network()
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [2], "flow": [1.0]})
    with pytest.raises(ValueError, match=r"unknown unreachable 'ignore': use one of"):
        net.assign(demand, unreachable="ignore")
