"""`fetch_tntp`: test networks from the Transportation Networks for Research repository."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from . import _tntp_data
from .model import Demand, Network

__all__ = ["TntpData", "fetch_tntp"]


@dataclass(frozen=True, repr=False)
class TntpData:
    """A downloaded test network, as returned by `fetch_tntp`."""

    name: str
    """The name it was fetched by."""
    network: Network
    """The network. Node ids are the numbers in the file minus 1, link ids the row numbers."""
    demand: Demand
    """The trips, with the same node ids."""
    flows: NDArray[np.float64] | None
    """The published link flows, in the order of ``network.link_ids``, or ``None`` if the
    repository has none for this network."""
    nodes: dict[str, NDArray[Any]] | None
    """Node coordinates as a dict of arrays ``node_id``, ``x`` and ``y`` (``node_id`` is
    0-based, as in the network), or ``None`` if the repository has none. The units are the
    repository's: see its README for the network."""
    path: Path
    """The folder that holds the files."""

    def __repr__(self) -> str:
        flows = "None" if self.flows is None else f"{len(self.flows)} links"
        nodes = "None" if self.nodes is None else f"{len(self.nodes['node_id'])} nodes"
        return (
            f"TntpData(name={self.name!r}, network={self.network!r}, demand={self.demand!r}, "
            f"flows={flows}, nodes={nodes})"
        )


def fetch_tntp(
    name: str | None = None,
    *,
    folder: str | os.PathLike | None = None,
    timeout: float = 30.0,
) -> TntpData | list[str]:
    """Downloads a test network and loads it; without a name, lists the names.

    The networks come from the repository
    `Transportation Networks for Research <https://github.com/bstabler/TransportationNetworks>`_
    (Bar-Gera, Stabler and others), pinned to one commit so that results do not change. Each
    file is checked against a SHA-256 stored in PyTraf, and a mismatch is an error. The data
    is not part of the package.

    **Terms.** The upstream data is "for academic research purposes only", and you must cite
    its source: the repository above and, for the network you use, the source named in its
    README (in the folder ``path``). PyTraf only downloads the files; their terms are the
    upstream's.

    The files are kept, so a network is downloaded once. They go to ``folder``, or the folder
    in the environment variable ``PYTRAF_DATA``, or the user cache folder (``$XDG_CACHE_HOME``
    or ``~/.cache`` on Linux, ``~/Library/Caches`` on macOS, ``%LOCALAPPDATA%`` on Windows),
    in ``pytraf/tntp``. A file that is there is checked and downloaded again if it differs.

    Only networks that load and solve with PyTraf are listed; a few take minutes (Austin,
    Chicago Regional, Philadelphia). The published flows of the two Chicago networks were
    computed with a generalised cost that adds distance (and for Chicago Regional toll) to
    the travel time. PyTraf reads only the travel time, so a solve differs from them by up
    to a few percent of the largest flow. Sioux Falls and Anaheim agree to about 0.1
    vehicles per hour. The published cost column is not returned, since it is a travel time
    only for these two.

    Args:
        name: One of the names this function returns without an argument, such as
            ``"SiouxFalls"``. ``None`` returns the names.
        folder: Where to keep the files, instead of the default.
        timeout: Seconds to wait for the server on each request.

    Returns:
        A `TntpData` with ``name``, ``network``, ``demand``, ``flows``, ``nodes`` and
        ``path``, or the list of names if ``name`` is ``None``.

    Raises:
        ValueError: For an unknown name, or a download that does not match its SHA-256.
        OSError: If a file cannot be downloaded, for example offline.
    """
    if name is None:
        return _tntp_data.names()
    path = _tntp_data.fetch(name, folder, timeout)
    entry = _tntp_data.NETWORKS[name]
    network = Network.from_tntp(path / entry["net"])
    demand = Demand.from_tntp(path / entry["trips"])
    flows = _read_flows(path / entry["flow"], network) if "flow" in entry else None
    nodes = _read_nodes(path / entry["node"]) if "node" in entry else None
    return TntpData(name, network, demand, flows, nodes, path)


def _rows(path: Path, columns: int) -> list[list[str]]:
    """The data rows of a TNTP table: lines whose first field is a number."""
    rows = []
    for line in path.read_text().splitlines():
        fields = line.replace(";", " ").split()
        if len(fields) >= columns and fields[0].isdigit():
            rows.append(fields)
    return rows


def _read_flows(path: Path, network: Network) -> NDArray[np.float64]:
    """Published volumes by link, matched to the links by their end nodes. The published cost
    column is not returned: for some networks it is a generalised cost, not a time."""
    rows = _rows(path, 4)
    from_node, to_node = network.link_nodes()
    key = from_node * network.num_nodes + to_node
    if len(np.unique(key)) != len(key):
        raise ValueError(
            f"{path.name}: the network has parallel links, so rows cannot be matched by nodes"
        )
    order = np.argsort(key)
    wanted = np.array(
        [(int(r[0]) - 1) * network.num_nodes + int(r[1]) - 1 for r in rows], dtype=np.int64
    )
    at = np.minimum(np.searchsorted(key[order], wanted), len(key) - 1)
    if (
        len(rows) != network.num_links
        or (key[order][at] != wanted).any()
        or len(np.unique(at)) != len(at)
    ):
        raise ValueError(f"{path.name}: the rows do not match the links of the network")
    flows = np.empty(network.num_links)
    flows[order[at]] = [float(r[2]) for r in rows]
    flows.flags.writeable = False
    return flows


def _read_nodes(path: Path) -> dict[str, NDArray[Any]]:
    rows = _rows(path, 3)
    ids = np.array([int(r[0]) - 1 for r in rows], dtype=np.int64)
    x = np.array([float(r[1]) for r in rows])
    y = np.array([float(r[2]) for r in rows])
    for array in (ids, x, y):
        array.flags.writeable = False
    return {"node_id": ids, "x": x, "y": y}
