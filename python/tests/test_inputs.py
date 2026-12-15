"""Tests for turn dicts, scalar columns, direct path arrays and fetch_tntp (no internet)."""

import copy
import dataclasses
import hashlib
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import pytraf
from pytraf import _tntp_data

SIOUX = Path(__file__).resolve().parents[2] / "data" / "tntp" / "SiouxFalls"


def home_to_work(**links_extra):
    links = pd.DataFrame(
        {
            "link_id": ["ring-1", "ring-2", "centre-1", "centre-2", "shortcut"],
            "from_node": ["home", "ring", "home", "centre", "centre"],
            "to_node": ["ring", "work", "centre", "work", "ring"],
            "free_flow_time": [6.0, 6.0, 4.0, 4.0, 1.0],
            "capacity": [2000, 2000, 1500, 800, 1000],
        }
    )
    demand = pytraf.Demand.from_table(
        {"origin": ["home"], "destination": ["work"], "flow": [3000.0]}
    )
    return links, demand


# ------------------------------------------------------------ turn dicts


def test_turn_dict_matches_the_table_form():
    links, demand = home_to_work()
    pairs = {
        ("centre-1", "shortcut"): pytraf.BANNED,
        ("ring-1", "ring-2"): 0.5,
        ("centre-1", "centre-2"): pytraf.Delay(free_flow=0.2, capacity=900, penalty=0.1),
    }
    table = pd.DataFrame(
        {
            "from_link": ["centre-1", "ring-1", "centre-1"],
            "to_link": ["shortcut", "ring-2", "centre-2"],
            "banned": [True, False, False],
            "penalty": [np.nan, 0.5, 0.1],
            "delay_free_flow": [np.nan, np.nan, 0.2],
            "delay_capacity": [np.nan, np.nan, 900.0],
            "delay_b": [np.nan, np.nan, 0.15],
            "delay_power": [np.nan, np.nan, 4.0],
        }
    )
    a = pytraf.Network.from_tables(links, pairs).assign(demand, gap=1e-9)
    b = pytraf.Network.from_tables(links, table).assign(demand, gap=1e-9)
    np.testing.assert_array_equal(a.links.flow, b.links.flow)
    np.testing.assert_array_equal(a.turns.time, b.turns.time)
    assert a.links.flow[links["link_id"] == "shortcut"][0] == 0.0


def test_empty_turn_dict_means_no_turns_and_a_table_dict_still_works():
    links, _ = home_to_work()
    plain = pytraf.Network.from_tables(links)
    assert pytraf.Network.from_tables(links, {}).num_turns == plain.num_turns
    table = {"from_link": ["centre-1"], "to_link": ["shortcut"], "banned": [True]}
    assert pytraf.Network.from_tables(links, table).num_turns == plain.num_turns - 1


def test_turn_dict_errors_are_clear():
    links, _ = home_to_work()
    make = lambda turns: pytraf.Network.from_tables(links, turns)  # noqa: E731
    pair = ("centre-1", "shortcut")
    with pytest.raises(ValueError, match="mixes"):
        make({pair: pytraf.BANNED, "banned": [True]})
    with pytest.raises(ValueError, match="key must be"):
        make({3: pytraf.BANNED})
    with pytest.raises(ValueError, match=r"not a \(from_link, to_link\) pair"):
        make({("a", "b", "c"): pytraf.BANNED})
    for bad in (True, float("nan"), "ban", None, [1.0], float("inf")):
        with pytest.raises(ValueError, match=r"turns\[\('centre-1', 'shortcut'\)\]"):
            make({pair: bad})
    with pytest.raises(ValueError, match="cannot be negative"):
        make({pair: -1.0})
    with pytest.raises(ValueError, match="not in the network: 'nowhere'"):
        make({("nowhere", "shortcut"): 1.0})
    with pytest.raises(ValueError, match="not an allowed turn"):
        # centre-1 ends at centre, ring-1 starts at home: the links do not meet
        make({("centre-1", "ring-1"): pytraf.Delay(1.0, 10.0)})
    assert make({pair: np.float64(1.5)}).num_turns == 4  # numpy numbers are numbers
    assert make({pair: 2}).num_turns == 4


def test_banned_and_delay_values():
    assert repr(pytraf.BANNED) == "pytraf.BANNED"
    assert copy.deepcopy(pytraf.BANNED) is pytraf.BANNED
    assert pickle.loads(pickle.dumps(pytraf.BANNED)) is pytraf.BANNED
    delay = pytraf.Delay(1.0, 10.0)
    assert (delay.b, delay.power, delay.penalty) == (0.15, 4.0, None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        delay.b = 1.0
    for kwargs in (
        {"free_flow": -1},
        {"capacity": 0},
        {"b": -0.1},
        {"power": 0.5},
        {"penalty": -1},
        {"free_flow": float("nan")},
        {"capacity": True},
        {"free_flow": "1"},
    ):
        args = {"free_flow": 1.0, "capacity": 10.0, **kwargs}
        with pytest.raises(ValueError, match="Delay"):
            pytraf.Delay(**args)


# ------------------------------------------------------------ scalar columns


def test_scalars_apply_to_every_row():
    links, demand = home_to_work()
    scalar = pytraf.Network.from_tables(
        {
            "link_id": links["link_id"],
            "from_node": links["from_node"],
            "to_node": links["to_node"],
            "free_flow_time": links["free_flow_time"],
            "capacity": 1000.0,
            "b": 0.15,
            "power": 4,
        },
        nodes={"node_id": ["home", "ring", "centre", "work"], "is_centroid": False},
    )
    full = pytraf.Network.from_tables(links.assign(capacity=1000.0, b=0.15, power=4.0))
    np.testing.assert_array_equal(scalar.capacity, full.capacity)
    assert not scalar.is_centroid.any()
    a, b = scalar.assign(demand), full.assign(demand)
    np.testing.assert_allclose(a.links.flow, b.links.flow)
    turns = {"from_link": ["centre-1", "ring-1"], "to_link": ["shortcut", "ring-2"], "penalty": 0.5}
    explicit = {**turns, "penalty": [0.5, 0.5]}
    x = pytraf.Network.from_tables(links, turns).assign(demand)
    y = pytraf.Network.from_tables(links, explicit).assign(demand)
    np.testing.assert_array_equal(x.links.flow, y.links.flow)
    d = pytraf.Demand.from_table({"origin": ["a", "b"], "destination": ["b", "a"], "flow": 5.0})
    assert d.total() == 10.0


def test_id_columns_are_not_scalars():
    links, _ = home_to_work()
    with pytest.raises(
        ValueError, match=r"links\['from_node'\] must be a column with one id per row"
    ):
        pytraf.Network.from_tables({**links.to_dict("list"), "from_node": "home"})
    with pytest.raises(ValueError, match=r"links\['link_id'\] must be a column"):
        pytraf.Network.from_tables({**links.to_dict("list"), "link_id": 1})
    with pytest.raises(ValueError, match=r"trips\['origin'\] must be a column"):
        pytraf.Demand.from_table({"origin": 1, "destination": [2], "flow": [1.0]})
    with pytest.raises(ValueError, match=r"turns\['to_link'\] must be a column"):
        pytraf.Network.from_tables(links, {"from_link": ["ring-1"], "to_link": "ring-2"})
    with pytest.raises(ValueError, match=r"nodes\['node_id'\] must be a column"):
        pytraf.Network.from_tables(links, nodes={"node_id": "home"})


def test_wrong_lengths_name_the_table_the_column_and_both_lengths():
    links, _ = home_to_work()
    with pytest.raises(
        ValueError, match=r"links\['capacity'\] has 3 entries, but links has 5 rows"
    ):
        pytraf.Network.from_tables({**links.to_dict("list"), "capacity": [1.0, 2.0, 3.0]})
    # one entry for five rows is an error, not a broadcast
    with pytest.raises(
        ValueError, match=r"links\['capacity'\] has 1 entries, but links has 5 rows"
    ):
        pytraf.Network.from_tables({**links.to_dict("list"), "capacity": np.array([100.0])})
    with pytest.raises(ValueError, match=r"links\['to_node'\] has 4 entries, but links has 5 rows"):
        pytraf.Network.from_tables({**links.to_dict("list"), "to_node": ["a"] * 4})
    with pytest.raises(ValueError, match=r"turns\['penalty'\] has 2 entries, but turns has 1 rows"):
        pytraf.Network.from_tables(
            links, {"from_link": ["ring-1"], "to_link": ["ring-2"], "penalty": [1.0, 2.0]}
        )
    with pytest.raises(
        ValueError, match=r"nodes\['is_centroid'\] has 1 entries, but nodes has 4 rows"
    ):
        pytraf.Network.from_tables(
            links, nodes={"node_id": ["home", "ring", "centre", "work"], "is_centroid": [True]}
        )
    with pytest.raises(ValueError, match=r"trips\['flow'\] has 2 entries, but trips has 1 rows"):
        pytraf.Demand.from_table({"origin": ["a"], "destination": ["b"], "flow": [1.0, 2.0]})
    with pytest.raises(ValueError, match=r"links\['capacity'\]: cannot read 'wide' as float64"):
        pytraf.Network.from_tables({**links.to_dict("list"), "capacity": "wide"})


# ------------------------------------------------------------ path arrays


def test_paths_has_direct_arrays_that_match_arrays():
    links, demand = home_to_work()
    net = pytraf.Network.from_tables(links)
    trucks = pytraf.TrafficClass(demand, pce=2.5, name="trucks")
    result = net.assign([pytraf.TrafficClass(demand, name="cars"), trucks])
    paths = result.paths
    everything = paths.arrays()
    for key in ("flow", "time", "origin", "destination", "links", "link_offsets", "class_index"):
        value = getattr(paths, key)
        np.testing.assert_array_equal(value, everything[key])
        assert not value.flags.writeable
        assert getattr(paths, key) is value  # cached
    assert set(everything) == {
        "flow",
        "time",
        "origin",
        "destination",
        "links",
        "link_offsets",
        "class_index",
    }
    assert len(paths) == len(paths.flow) == len(paths.to_pandas())
    assert paths.link_offsets[-1] == len(paths.links)
    assert set(paths.class_index.tolist()) == {0, 1}
    assert paths.flow.sum() == pytest.approx(6000.0)
    assert paths.arrays("trucks")["class_index"].tolist() == [1] * len(
        paths.arrays("trucks")["flow"]
    )


# ------------------------------------------------------------ fetch_tntp


@pytest.fixture()
def upstream(tmp_path, monkeypatch):
    """A local stand-in for the upstream repository with the Sioux Falls files."""
    commit = "0123abcd"
    source = tmp_path / "upstream" / commit / "Sioux-Falls"
    source.mkdir(parents=True)
    entry = {"folder": "Sioux-Falls"}
    sums = {}
    for kind, file in (
        ("net", "SiouxFalls_net.tntp"),
        ("trips", "SiouxFalls_trips.tntp"),
        ("flow", "SiouxFalls_flow.tntp"),
        ("node", "SiouxFalls_node.tntp"),
    ):
        data = (SIOUX / file).read_bytes()
        (source / file).write_bytes(data)
        entry[kind] = file
        sums[f"Sioux-Falls/{file}"] = hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(_tntp_data, "BASE", (tmp_path / "upstream").as_uri())
    monkeypatch.setattr(_tntp_data, "COMMIT", commit)
    monkeypatch.setattr(_tntp_data, "NETWORKS", {"Sioux": entry})
    monkeypatch.setattr(_tntp_data, "SHA256", sums)
    monkeypatch.delenv("PYTRAF_DATA", raising=False)
    return source


def test_fetch_tntp_downloads_once_and_returns_the_data(upstream, tmp_path):
    assert pytraf.fetch_tntp() == ["Sioux"]
    folder = tmp_path / "cache"
    data = pytraf.fetch_tntp("Sioux", folder=folder)
    assert data.name == "Sioux" and data.path == folder / "Sioux"
    assert data.network.num_links == 76 and len(data.demand) == 528
    assert data.network.node_ids.tolist() == list(range(24))
    assert data.flows.shape == (76,) and not data.flows.flags.writeable
    result = data.network.assign(data.demand, gap=1e-8)
    np.testing.assert_allclose(result.links.flow, data.flows, atol=0.1)
    assert data.nodes["node_id"].tolist() == list(range(24))
    assert set(data.nodes) == {"node_id", "x", "y"}
    assert "flows=76 links" in repr(data)
    with pytest.raises(dataclasses.FrozenInstanceError):
        data.name = "other"
    assert sorted(p.name for p in data.path.iterdir()) == sorted(
        [
            "SiouxFalls_net.tntp",
            "SiouxFalls_trips.tntp",
            "SiouxFalls_flow.tntp",
            "SiouxFalls_node.tntp",
        ]
    )
    for file in upstream.iterdir():  # now the files are cached: the source is not needed
        file.unlink()
    assert pytraf.fetch_tntp("Sioux", folder=folder).network.num_links == 76


def test_fetch_tntp_uses_pytraf_data_and_the_user_cache(upstream, tmp_path, monkeypatch):
    monkeypatch.setenv("PYTRAF_DATA", str(tmp_path / "env"))
    assert pytraf.fetch_tntp("Sioux").path == tmp_path / "env" / "Sioux"
    assert _tntp_data.default_folder() == tmp_path / "env"
    monkeypatch.delenv("PYTRAF_DATA")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(sys, "platform", "linux")
    assert _tntp_data.default_folder() == tmp_path / "xdg" / "pytraf" / "tntp"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(sys, "platform", "win32")
    assert _tntp_data.default_folder() == tmp_path / "local" / "pytraf" / "tntp"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert _tntp_data.default_folder().parts[-3:] == ("Caches", "pytraf", "tntp")


def test_fetch_tntp_checks_the_checksum_and_leaves_nothing_broken(upstream, tmp_path):
    (upstream / "SiouxFalls_trips.tntp").write_bytes(b"tampered")
    folder = tmp_path / "cache"
    with pytest.raises(ValueError, match=r"SiouxFalls_trips\.tntp.*SHA-256"):
        pytraf.fetch_tntp("Sioux", folder=folder)
    names = sorted(p.name for p in (folder / "Sioux").iterdir())
    assert names == ["SiouxFalls_net.tntp"]  # no half-written or .part file
    # a cached file that differs from its checksum is replaced
    (upstream / "SiouxFalls_trips.tntp").write_bytes((SIOUX / "SiouxFalls_trips.tntp").read_bytes())
    (folder / "Sioux" / "SiouxFalls_net.tntp").write_bytes(b"corrupt")
    assert pytraf.fetch_tntp("Sioux", folder=folder).network.num_links == 76


def test_fetch_tntp_interrupted_download_leaves_nothing(upstream, tmp_path, monkeypatch):
    import urllib.request

    real = urllib.request.urlopen

    class Broken:
        def __init__(self, response):
            self.response = response
            self.calls = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.response.close()

        def read(self, n):
            self.calls += 1
            if self.calls > 1:
                raise ConnectionResetError("connection reset")
            return self.response.read(10)

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: Broken(real(*a, **k)))
    folder = tmp_path / "cache"
    with pytest.raises(OSError, match="could not download"):
        pytraf.fetch_tntp("Sioux", folder=folder)
    assert list((folder / "Sioux").iterdir()) == []


def test_fetch_tntp_says_so_when_offline(upstream, tmp_path, monkeypatch):
    monkeypatch.setattr(_tntp_data, "BASE", "http://127.0.0.1:9")
    with pytest.raises(OSError, match=r"could not download.*offline"):
        pytraf.fetch_tntp("Sioux", folder=tmp_path / "cache", timeout=2)


def test_fetch_tntp_unknown_name_and_catalog_consistency():
    with pytest.raises(ValueError, match="unknown network 'Nowhere'; choose from"):
        pytraf.fetch_tntp("Nowhere")
    assert _tntp_data.COMMIT == "d1639b4ef218c17928ba573e806ddf8ba5e7ae6d"
    assert "SiouxFalls" in _tntp_data.names()
    for name, entry in _tntp_data.NETWORKS.items():
        assert {"net", "trips"} <= set(entry), name
        for kind in ("net", "trips", "flow", "node"):
            if kind in entry:
                key = f"{entry['folder']}/{entry[kind]}"
                assert len(_tntp_data.SHA256[key]) == 64, key
    # the copies in the repository are the pinned files
    for file in SIOUX.glob("*.tntp"):
        key = f"SiouxFalls/{file.name}"
        assert hashlib.sha256(file.read_bytes()).hexdigest() == _tntp_data.SHA256[key]
