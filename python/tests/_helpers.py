"""Networks and data shared by the tests."""

from pathlib import Path

import numpy as np
import pandas as pd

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
