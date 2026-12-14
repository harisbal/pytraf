"""Type stubs for the Rust extension module. Everything here is private: the public classes are
in `pytraf.model`. The extension works on positions, not ids."""

from typing import Any, Dict, List, Optional, Tuple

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
        b: Optional[NDArray[np.float64]] = None,
        power: Optional[NDArray[np.float64]] = None,
        is_centroid: Optional[NDArray[np.bool_]] = None,
        turns: Optional[Dict[str, NDArray[Any]]] = None,
        allow_u_turns: bool = False,
    ) -> None: ...
    @staticmethod
    def from_tntp(path: str) -> _Network: ...
    @staticmethod
    def from_gmns(
        path: str,
        length_unit: Optional[str] = None,
        speed_unit: Optional[str] = None,
        zone_nodes_are_centroids: bool = False,
    ) -> _Network: ...
    @property
    def node_ids(self) -> Optional[List[str]]: ...
    @property
    def link_ids(self) -> Optional[List[str]]: ...
    @property
    def is_reverse_copy(self) -> Optional[List[bool]]: ...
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
    def link_nodes(self) -> Tuple[NDArray[np.uint32], NDArray[np.uint32]]: ...
    def turn_links(self) -> Tuple[NDArray[np.uint32], NDArray[np.uint32]]: ...
    def expand_zones(
        self,
        origin_zones: List[str],
        destination_zones: List[str],
        origin_codes: NDArray[np.int64],
        destination_codes: NDArray[np.int64],
        flows: NDArray[np.float64],
        skip_unknown_zones: bool,
    ) -> Tuple[NDArray[np.int64], NDArray[np.int64], NDArray[np.float64], float]: ...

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
        extra_link_cost: Optional[NDArray[np.float64]] = None,
        allowed_links: Optional[NDArray[np.bool_]] = None,
        name: Optional[str] = None,
    ) -> None: ...

class _RawResult:
    """The solver's result as numpy arrays; wrapped by :class:`pytraf.AssignResult`."""

    network: _Network
    class_names: List[str]
    link_volume: NDArray[np.float64]
    turn_volume: NDArray[np.float64]
    link_time: NDArray[np.float64]
    turn_time: NDArray[np.float64]
    link_preload: Optional[NDArray[np.float64]]
    turn_preload: Optional[NDArray[np.float64]]
    class_link_flow: List[NDArray[np.float64]]
    class_turn_flow: List[NDArray[np.float64]]
    relative_gap: float
    iterations: int
    converged: bool
    sweep_gaps: NDArray[np.float64]
    times: Dict[str, float]
    objective: Optional[float]
    warm_start: Optional[Tuple[int, float]]
    unrouted_flow: List[float]
    def paths(self, class_index: int = 0) -> Dict[str, NDArray[Any]]: ...
    def unrouted(self) -> Dict[str, NDArray[Any]]: ...

def read_tntp_trips(path: str) -> Tuple[NDArray[np.int64], NDArray[np.int64], NDArray[np.float64]]: ...
def read_gmns_zone_rows(
    path: str, origin: str, destination: str, flow: str
) -> Tuple[List[str], List[str], NDArray[np.float64]]: ...
def assign(
    network: _Network,
    classes: List[_TrafficClass],
    *,
    gap: float = ...,
    max_iter: int = ...,
    order: str = ...,
    seed: int = ...,
    chunk_size: int = ...,
    threads: Optional[int] = ...,
    link_preload: Optional[NDArray[np.float64]] = ...,
    turn_preload: Optional[NDArray[np.float64]] = ...,
    unreachable: str = ...,
    warm_start: Optional[_RawResult] = ...,
    link_map: Optional[NDArray[np.int64]] = ...,
    node_labels: Optional[List[Any]] = ...,
) -> _RawResult: ...
