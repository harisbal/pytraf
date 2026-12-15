"""Tests for the Python API. Sioux Falls is checked against its published equilibrium."""

import threading
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import pytraf

DATA = Path(__file__).resolve().parents[2] / "data" / "tntp" / "SiouxFalls"
PUBLISHED_OBJECTIVE = 4_231_335.29


def read_trip_table():
    """The Sioux Falls trip table as zero-based (origin, destination, flow) arrays."""
    origin, o, d, q = None, [], [], []
    for line in (DATA / "SiouxFalls_trips.tntp").read_text().splitlines():
        line = line.strip()
        if line.startswith("Origin"):
            origin = int(line.split()[1]) - 1
        elif origin is not None and ":" in line:
            for part in line.split(";"):
                if ":" in part:
                    dest, flow = part.split(":")
                    if float(flow) > 0:
                        o.append(origin)
                        d.append(int(dest) - 1)
                        q.append(float(flow))
    return np.array(o), np.array(d), np.array(q)


@pytest.fixture(scope="module")
def sioux():
    net = pytraf.Network.from_tntp(str(DATA / "SiouxFalls_net.tntp"))
    demand = pytraf.Demand.from_tntp(str(DATA / "SiouxFalls_trips.tntp"))
    return net, demand


@pytest.fixture(scope="module")
def published():
    """Published equilibrium volumes; the flow file lists links in network-file order."""
    rows = [line.split() for line in (DATA / "SiouxFalls_flow.tntp").read_text().splitlines()]
    return np.array([float(r[2]) for r in rows if len(r) >= 4 and r[0].isdigit()])


# ------------------------------------------------------------ single class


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


# --------------------------------------------------------------- multi-class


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


def two_parallel_links():
    """c1 = 10 + v1 and c2 = 20 + v2: capacity equals free-flow time and b = 1, power = 1."""
    links = {
        "from_node": [0, 0],
        "to_node": [1, 1],
        "free_flow_time": [10.0, 20.0],
        "capacity": [10.0, 20.0],
        "b": [1.0, 1.0],
        "power": [1.0, 1.0],
    }
    return pytraf.Network.from_tables(links)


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


# --------------------------------------------------------------------- turns


def two_turn_routes(turn_rows):
    """Routes 0-1-3 (links 0, 1) and 0-2-3 (links 2, 3); every link costs 3."""
    links = {
        "from_node": [0, 1, 0, 2],
        "to_node": [1, 3, 2, 3],
        "free_flow_time": [3.0] * 4,
        "capacity": [1.0] * 4,
        "b": [0.0] * 4,
        "power": [1.0] * 4,
    }
    net = pytraf.Network.from_tables(links, turn_rows)
    demand = pytraf.Demand.from_table({"origin": [0], "destination": [3], "flow": [30.0]})
    return net, demand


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


# -------------------------------------------------------------------- errors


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


def two_zone_network():
    # 0 -> 1 -> 2; node 3 is isolated and nothing leaves node 2.
    return pytraf.Network.from_tables(
        {
            "from_node": [0, 1],
            "to_node": [1, 2],
            "free_flow_time": [1.0, 1.0],
            "capacity": [100.0, 100.0],
        },
        nodes={"node_id": [0, 1, 2, 3]},
    )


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


# ------------------------------------------------------------------ GMNS


def write_gmns(folder: Path, nodes: str, links: str, movements: str = "", config: str = "") -> Path:
    folder.mkdir(exist_ok=True)
    (folder / "node.csv").write_text(nodes)
    (folder / "link.csv").write_text(links)
    if movements:
        (folder / "movement.csv").write_text(movements)
    if config:
        (folder / "config.csv").write_text(config)
    return folder


GMNS_LINK_HEAD = "link_id,from_node_id,to_node_id,directed,length,free_speed,capacity,lanes\n"


def test_gmns_sioux_falls_matches_published_equilibrium(tmp_path):
    """Sioux Falls written as GMNS (km at 60 km/h makes length equal minutes)."""
    net = pytraf.Network.from_tntp(str(DATA / "SiouxFalls_net.tntp"))
    table = pd.read_csv(
        DATA / "SiouxFalls_net.tntp",
        sep=r"\s+",
        skiprows=8,
        comment="~",
        header=None,
        usecols=range(10),
        names=["f", "t", "cap", "len", "fft", "b", "power", "speed", "toll", "type"],
    )
    nodes = "node_id,zone_id\n" + "".join(f"{n},{n}\n" for n in range(1, 25))
    links = "link_id,from_node_id,to_node_id,directed,length,free_speed,capacity,lanes,vdf_alpha,vdf_beta\n"
    for i, r in table.iterrows():
        links += f"{i},{int(r.f)},{int(r.t)},1,{r.fft},60,{r.cap},1,{r.b},{r.power}\n"
    folder = write_gmns(tmp_path / "sf", nodes, links)
    o, d, q = read_trip_table()
    pd.DataFrame({"o_zone_id": o + 1, "d_zone_id": d + 1, "volume": q}).to_csv(
        tmp_path / "demand.csv", index=False
    )

    gmns = pytraf.Network.from_gmns(str(folder), length_unit="km", speed_unit="kph")
    assert gmns.num_links == net.num_links and gmns.node_ids[0] == "1"
    demand = pytraf.Demand.from_gmns(str(tmp_path / "demand.csv"))
    assert demand.total() == pytest.approx(360_600)
    result = gmns.assign(demand, gap=1e-6)
    assert result.converged
    assert result.diagnostics.objective == pytest.approx(PUBLISHED_OBJECTIVE, rel=1e-6)


def gmns_example(tmp_path, links_extra=""):
    # Zone 7 spans nodes a and c; zone 8 is node b. One undirected link a-b.
    nodes = "node_id,zone_id\na,7\nb,8\nc,7\nd,\n"
    links = (
        GMNS_LINK_HEAD + "ab,a,b,false,6,60,900,2\nbc,b,c,true,6,60,900,2\n"
        "cd,c,d,true,1,60,900,1\nbd,b,d,true,1,60,900,1\n" + links_extra
    )
    movements = "mvmt_id,node_id,ib_link_id,ob_link_id,penalty\n1,b,ab,bd,30\n"
    folder = write_gmns(tmp_path / "g", nodes, links, movements, "long_length,speed\nkm,kph\n")
    return pytraf.Network.from_gmns(str(folder))


def test_gmns_ids_reverse_copies_and_movements(tmp_path):
    net = gmns_example(tmp_path)
    assert net.num_links == 5  # the undirected link is two links
    # The reverse copy gets its own id; the file's id stays available.
    assert net.link_ids.tolist() == ["ab", "ab:reverse", "bc", "cd", "bd"]
    assert net.gmns_link_ids.tolist() == ["ab", "ab", "bc", "cd", "bd"]
    assert net.node_ids.tolist() == ["a", "b", "c", "d"]
    assert net.link_nodes()[0].tolist() == ["a", "b", "b", "c", "b"]
    # Entering b on ab only bd is listed, so bc is banned for that link.
    from_link, to_link = (x.tolist() for x in net.turn_links())
    assert [t for f, t in zip(from_link, to_link) if f == "ab"] == ["bd"]

    demand = pytraf.Demand.from_table({"origin": ["a"], "destination": ["d"], "flow": [10.0]})
    table = net.assign(demand).links.to_pandas()
    assert table.index.name == "link_id"
    assert table.index.tolist() == net.link_ids.tolist()
    assert table["gmns_link_id"].tolist() == ["ab", "ab", "bc", "cd", "bd"]
    assert table.loc["ab", "flow"] == 10.0 and table.loc["ab:reverse", "flow"] == 0.0
    # Other networks have no such column.
    assert (
        "gmns_link_id"
        not in two_parallel_links()
        .assign(pytraf.Demand.from_table({"origin": [0], "destination": [1], "flow": [1.0]}))
        .links.to_pandas()
        .columns
    )


def test_gmns_reverse_id_collision_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="ab:reverse"):
        gmns_example(tmp_path, "ab:reverse,d,a,true,1,60,900,1\n")


def test_gmns_zones_are_split_in_assign_and_unknown_zones_are_reported(tmp_path):
    net = gmns_example(tmp_path)
    (tmp_path / "demand.csv").write_text("o_zone_id,d_zone_id,volume\n7,8,60\n9,8,5\n")
    # Reading does not need the network; a zone it lacks is found by assign.
    strict = pytraf.Demand.from_gmns(str(tmp_path / "demand.csv"))
    assert strict.total() == 65 and strict.origins.tolist() == ["7", "9"]
    with pytest.raises(ValueError, match="unknown zone '9'"):
        net.assign(strict, unreachable="skip")
    lenient = pytraf.Demand.from_gmns(str(tmp_path / "demand.csv"), skip_unknown_zones=True)
    # Zone 7 is nodes a and c: 30 trips each to b. Nothing leaves c towards b.
    result = net.assign(lenient, unreachable="skip")
    assert result.unknown_zone_flow == 5
    assert result.unrouted.flow == 30
    assert result.unrouted.to_pandas()[["origin", "destination"]].values.tolist() == [["c", "b"]]
    assert result.paths.arrays()["flow"].tolist() == [30.0]
    assert result.links.flow.tolist() == [30.0, 0.0, 0.0, 0.0, 0.0]
    assert "zone without a node" in result.summary()
    # Without the unknown zone nothing is reported.
    assert (
        net.assign(
            pytraf.Demand.from_gmns(str(tmp_path / "demand.csv"), skip_unknown_zones=True),
            unreachable="skip",
        ).unknown_zone_flow
        == 5
    )
    only_known = tmp_path / "known.csv"
    only_known.write_text("o_zone_id,d_zone_id,volume\n7,8,60\n")
    assert (
        net.assign(pytraf.Demand.from_gmns(str(only_known)), unreachable="skip").unknown_zone_flow
        == 0
    )


def test_gmns_needs_units_and_a_gmns_network(tmp_path):
    folder = write_gmns(
        tmp_path / "g", "node_id\na\nb\n", GMNS_LINK_HEAD + "ab,a,b,true,1,60,900,1\n"
    )
    with pytest.raises(ValueError, match="no length unit"):
        pytraf.Network.from_gmns(str(folder))
    sioux = pytraf.Network.from_tntp(str(DATA / "SiouxFalls_net.tntp"))
    (tmp_path / "d.csv").write_text("o_zone_id,d_zone_id,volume\n1,2,1\n")
    zones = pytraf.Demand.from_gmns(str(tmp_path / "d.csv"))
    with pytest.raises(ValueError, match="from_gmns"):
        sioux.assign(zones)
    assert sioux.gmns_link_ids is None


# --------------------------------------------------------------- preloads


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


# ------------------------------------------------------------------ tables


def home_to_work():
    """The getting-started example: three routes from node 0 to node 3."""
    links = pd.DataFrame(
        {
            "from_node": [0, 1, 0, 2, 2],
            "to_node": [1, 3, 2, 3, 1],
            "free_flow_time": [6.0, 6.0, 4.0, 4.0, 1.0],
            "capacity": [2000, 2000, 1500, 800, 1000],
        }
    )
    net = pytraf.Network.from_tables(links)
    return net, pytraf.Demand.from_table({"origin": [0], "destination": [3], "flow": [3000.0]})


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


# ---------------------------------------------------------------- grouped result and options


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


# ------------------------------------------------------------ warm start


def sioux_tables():
    rows = [line.split() for line in (DATA / "SiouxFalls_net.tntp").read_text().splitlines()]
    rows = [r for r in rows if len(r) >= 10 and r[0].isdigit()]
    o, d, q = read_trip_table()
    links = pd.DataFrame(
        {
            "link_id": [f"{r[0]}-{r[1]}" for r in rows],
            "from_node": [int(r[0]) - 1 for r in rows],
            "to_node": [int(r[1]) - 1 for r in rows],
            "capacity": [float(r[2]) for r in rows],
            "free_flow_time": [float(r[4]) for r in rows],
        }
    )
    return links, pd.DataFrame({"origin": o, "destination": d, "flow": q})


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


# ------------------------------------------------------------------ ids


def ring_links(**extra):
    """Home -> Work example with the caller's ids: nodes 10, 20, 30, 40 and links L0 ... L4."""
    links = {
        "link_id": ["L0", "L1", "L2", "L3", "L4"],
        "from_node": [10, 20, 10, 30, 30],
        "to_node": [20, 40, 30, 40, 20],
        "free_flow_time": [6.0, 6.0, 4.0, 4.0, 1.0],
        "capacity": [2000, 2000, 1500, 800, 1000],
    }
    links.update(extra)
    return links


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


# ------------------------------------------------------------ values per link


def keyed_network():
    """c_a = 10 + v_a, c_b = 20 + v_b, with string link ids and a table of turns."""
    links = {
        "link_id": ["a", "b"],
        "from_node": [0, 0],
        "to_node": [1, 1],
        "free_flow_time": [10.0, 20.0],
        "capacity": [10.0, 20.0],
        "b": [1.0, 1.0],
        "power": [1.0, 1.0],
    }
    return pytraf.Network.from_tables(links)


TEN = {"origin": [0], "destination": [1], "flow": [10.0]}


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


# ------------------------------------------------------------ classes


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


# ------------------------------------------------------------ objects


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


# ------------------------------------------------------------ review fixes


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


# ------------------------------------------------------------ index levels as id columns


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
