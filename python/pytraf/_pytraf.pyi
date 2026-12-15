"""Type stubs for the Rust extension module. Everything here is private: the public classes are
in `pytraf.model`. The extension works on positions, not ids."""

from typing import Any

import numpy as np
from numpy.typing import NDArray

__version__: str

class _Network:
    """A road network on positions: links by their place in the arrays, nodes as
    ``0..num_nodes``. ``turns`` is a dict of arrays with link positions in ``from_link`` and
    ``to_link``."""

    def __init__(
        self,
        num_nodes: int,
        from_node: NDArray[np.int64],
        to_node: NDArray[np.int64],
        free_flow_time: NDArray[np.float64],
        capacity: NDArray[np.float64],
        b: NDArray[np.float64] | None = None,
        power: NDArray[np.float64] | None = None,
        is_centroid: NDArray[np.bool_] | None = None,
        turns: dict[str, NDArray[Any]] | None = None,
        allow_u_turns: bool = False,
    ) -> None: ...
    @staticmethod
    def from_tntp(path: str) -> _Network: ...
    @staticmethod
    def from_gmns(
        path: str,
        length_unit: str | None = None,
        speed_unit: str | None = None,
        zone_nodes_are_centroids: bool = False,
    ) -> _Network: ...
    @property
    def node_ids(self) -> list[str] | None: ...
    @property
    def link_ids(self) -> list[str] | None: ...
    @property
    def is_reverse_copy(self) -> list[bool] | None: ...
    @property
    def num_nodes(self) -> int: ...
    @property
    def num_links(self) -> int: ...
    @property
    def num_turns(self) -> int: ...
    @property
    def capacity(self) -> NDArray[np.float64]: ...
    @property
    def is_centroid(self) -> NDArray[np.bool_]: ...
    def link_nodes(self) -> tuple[NDArray[np.uint32], NDArray[np.uint32]]: ...
    def turn_links(self) -> tuple[NDArray[np.uint32], NDArray[np.uint32]]: ...
    def expand_zones(
        self,
        origin_zones: list[str],
        destination_zones: list[str],
        origin_codes: NDArray[np.int64],
        destination_codes: NDArray[np.int64],
        flows: NDArray[np.float64],
        skip_unknown_zones: bool,
    ) -> tuple[NDArray[np.int64], NDArray[np.int64], NDArray[np.float64], float]: ...

class _Demand:
    """Trips between node positions."""

    def __init__(
        self,
        num_nodes: int,
        origins: NDArray[np.int64],
        destinations: NDArray[np.int64],
        flows: NDArray[np.float64],
    ) -> None: ...
    @property
    def num_nodes(self) -> int: ...
    def total(self) -> float: ...

class _TrafficClass:
    """One class on positions: ``extra_link_cost`` and ``allowed_links`` are per link."""

    def __init__(
        self,
        demand: _Demand,
        pce: float = 1.0,
        extra_link_cost: NDArray[np.float64] | None = None,
        allowed_links: NDArray[np.bool_] | None = None,
        name: str | None = None,
    ) -> None: ...

class _RawResult:
    """The solver's result as numpy arrays; wrapped by :class:`pytraf.AssignResult`."""

    network: _Network
    class_names: list[str]
    link_volume: NDArray[np.float64]
    turn_volume: NDArray[np.float64]
    link_time: NDArray[np.float64]
    turn_time: NDArray[np.float64]
    link_preload: NDArray[np.float64] | None
    turn_preload: NDArray[np.float64] | None
    class_link_flow: list[NDArray[np.float64]]
    class_turn_flow: list[NDArray[np.float64]]
    relative_gap: float
    iterations: int
    converged: bool
    sweep_gaps: NDArray[np.float64]
    times: dict[str, float]
    objective: float | None
    warm_start: tuple[int, float] | None
    unrouted_flow: list[float]
    def paths(self, class_index: int = 0) -> dict[str, NDArray[Any]]: ...
    def unrouted(self) -> dict[str, NDArray[Any]]: ...

def read_tntp_trips(
    path: str,
) -> tuple[NDArray[np.int64], NDArray[np.int64], NDArray[np.float64]]: ...
def read_gmns_zone_rows(
    path: str, origin: str, destination: str, flow: str
) -> tuple[list[str], list[str], NDArray[np.float64]]: ...
def assign(
    network: _Network,
    classes: list[_TrafficClass],
    *,
    gap: float = ...,
    max_iter: int = ...,
    order: str = ...,
    seed: int = ...,
    chunk_size: int = ...,
    threads: int | None = ...,
    link_preload: NDArray[np.float64] | None = ...,
    turn_preload: NDArray[np.float64] | None = ...,
    unreachable: str = ...,
    warm_start: _RawResult | None = ...,
    link_map: NDArray[np.int64] | None = ...,
    node_labels: list[Any] | None = ...,
) -> _RawResult: ...
