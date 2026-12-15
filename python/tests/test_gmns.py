"""Reading GMNS networks."""

import pandas as pd
import pytest

import pytraf

from _helpers import (
    DATA,
    GMNS_LINK_HEAD,
    PUBLISHED_OBJECTIVE,
    gmns_example,
    read_trip_table,
    two_parallel_links,
    write_gmns,
)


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
