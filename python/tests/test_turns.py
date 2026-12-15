"""Turn delays, penalties and bans, with closed-form equilibria."""

import numpy as np

import pytraf

from _helpers import (
    two_turn_routes,
)


def test_turn_delays_and_penalties_have_closed_form_equilibria():
    # Turn (0->1) has delay 2 + 0.2 v, turn (2->3) a constant delay of 5: vA = 15.
    delays = {
        "from_link": [0, 2],
        "to_link": [1, 3],
        "delay_free_flow": [2.0, 5.0],
        "delay_capacity": [10.0, 1.0],
        "delay_b": [1.0, 0.0],
        "delay_power": [1.0, 1.0],
    }
    net, demand = two_turn_routes(delays)
    from_link, to_link = net.turn_links()
    assert list(zip(from_link, to_link)) == [(0, 1), (2, 3)]
    result = net.assign(demand, gap=1e-10)
    assert np.allclose(result.turns.by_class[0], [15.0, 15.0], atol=1e-6)

    # A fixed penalty of 2 on the second turn moves the split to 25 / 5.
    delays["penalty"] = [np.nan, 2.0]
    net, demand = two_turn_routes(delays)
    result = net.assign(demand, gap=1e-10)
    assert np.allclose(result.turns.by_class[0], [25.0, 5.0], atol=1e-6)


def test_banned_turn_forces_the_other_route():
    net, demand = two_turn_routes({"from_link": [0], "to_link": [1], "banned": [True]})
    assert net.num_turns == 1
    result = net.assign(demand, gap=1e-10)
    assert np.allclose(result.links.by_class[0], [0.0, 0.0, 30.0, 30.0])


def test_centroids_are_not_passed_through():
    # Node 1 sits on the cheap route; making it a centroid forces the long way round.
    links = {
        "from_node": [0, 1, 0, 2],
        "to_node": [1, 3, 2, 3],
        "free_flow_time": [1.0, 1.0, 5.0, 5.0],
        "capacity": [100.0] * 4,
    }
    open_net = pytraf.Network.from_tables(links)
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [3], "flow": [10.0]})
    nodes = {"node_id": [0, 1, 2, 3], "is_centroid": [False, True, False, False]}
    closed = pytraf.Network.from_tables(links, nodes=nodes)
    assert open_net.assign(demand).links.by_class[0][0] > 9.0
    assert closed.assign(demand).links.by_class[0][0] == 0.0
    assert closed.is_centroid.tolist() == [False, True, False, False]
