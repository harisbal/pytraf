"""The result of :func:`pytraf.assign`, grouped by what it describes.

``result.links`` and ``result.turns`` hold the flows and times per link and per turn,
``result.paths`` the paths, ``result.unrouted`` the demand that was left out and
``result.diagnostics`` how the solver got there. The convergence summary
(``converged``, ``iterations``, ``relative_gap``) is on the result itself.

Arrays are positional: ``result.links.flow`` is in the order of ``network.link_ids``, and the link
and node numbers in ``paths.arrays()`` are positions in ``network.link_ids`` and
``network.node_ids``. Tables (``to_pandas()``) carry the ids.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Union

import numpy as np
from numpy.typing import NDArray

from ._pytraf import _RawResult

if TYPE_CHECKING:  # pragma: no cover
    from .model import Network

__all__ = [
    "AssignResult",
    "ClassFlows",
    "Diagnostics",
    "LinkResults",
    "PathResults",
    "TurnResults",
    "UnroutedDemand",
    "WarmStartInfo",
]


def _pandas() -> Any:
    try:
        import pandas
    except ImportError as e:  # pragma: no cover - depends on the environment
        raise ImportError("result tables need pandas: pip install pandas") from e
    return pandas


def _fixed(array: NDArray[Any]) -> NDArray[Any]:
    """Marks a cached array read-only, so editing one access cannot change the next."""
    array.flags.writeable = False
    return array


def _select(names: Sequence[str], which: Union[int, str, None]) -> List[int]:
    """The positions of the classes a ``classes`` argument selects: all of them for ``None``,
    else the one with that name (KeyError) or position (IndexError)."""
    if which is None:
        return list(range(len(names)))
    if isinstance(which, str):
        if which not in names:
            raise KeyError(f"no class named {which!r}; the classes are {list(names)}")
        return [list(names).index(which)]
    if isinstance(which, (int, np.integer)) and not isinstance(which, bool):
        if not 0 <= which < len(names):
            raise IndexError(f"class {which} out of range ({len(names)} classes)")
        return [int(which)]
    raise TypeError("select a class by name (str) or position (int), or None for all")


class ClassFlows(Sequence):
    """One value per class, such as the vehicles per link of each class.

    Index by position (``flows[0]``) or by class name (``flows["truck"]``); iterate for
    the values in class order.
    """

    def __init__(self, names: Sequence[str], arrays: Sequence[Any]) -> None:
        self._names = list(names)
        self._arrays = list(arrays)

    @property
    def names(self) -> List[str]:
        """The class names, in class order."""
        return list(self._names)

    def __len__(self) -> int:
        return len(self._arrays)

    def __getitem__(self, key: Union[int, str, slice]) -> Any:
        if isinstance(key, str):
            try:
                return self._arrays[self._names.index(key)]
            except ValueError:
                raise KeyError(f"no class named {key!r}; the classes are {self._names}") from None
        return self._arrays[key]

    def __iter__(self) -> Iterator[Any]:
        return iter(self._arrays)

    def __repr__(self) -> str:
        return f"ClassFlows(classes={self._names})"


class _Elements:
    """What `LinkResults` and `TurnResults` share: one value per link or per turn."""

    _prefix = ""  # "link" or "turn": the names of the raw result's attributes

    def __init__(self, raw: _RawResult, class_names: Sequence[str], network: Network) -> None:
        self._raw = raw
        self._class_names = list(class_names)
        self._network = network

    @cached_property
    def preload(self) -> Optional[NDArray[np.float64]]:
        """The fixed volume passed to ``assign``, or ``None`` if there was none."""
        preload = getattr(self._raw, f"{self._prefix}_preload")
        return None if preload is None else _fixed(preload)

    @cached_property
    def volume(self) -> NDArray[np.float64]:
        """Flow in car units (vehicles times their PCE) summed over the classes, plus the
        preload. This is what the delay functions see."""
        volume = getattr(self._raw, f"{self._prefix}_volume")
        return _fixed(volume if self.preload is None else volume + self.preload)

    @cached_property
    def time(self) -> NDArray[np.float64]:
        """Travel time at the final volumes, preload included."""
        return _fixed(getattr(self._raw, f"{self._prefix}_time"))

    @cached_property
    def by_class(self) -> ClassFlows:
        """Vehicles per class, without the preload. Index by position or by class name."""
        arrays = getattr(self._raw, f"class_{self._prefix}_flow")
        return ClassFlows(self._class_names, [_fixed(a) for a in arrays])

    @cached_property
    def flow(self) -> NDArray[np.float64]:
        """Vehicles of all classes (not weighted by PCE), without the preload."""
        return _fixed(np.sum(list(self.by_class), axis=0))

    def _flow_columns(self) -> Dict[str, NDArray[np.float64]]:
        """The flow, volume, preload and time columns of the table."""
        columns: Dict[str, NDArray[np.float64]] = {"flow": self.flow}
        if len(self.by_class) > 1:
            for name, flow in zip(self._class_names, self.by_class):
                columns[f"flow_{name}"] = flow
        columns["volume"] = self.volume
        if self.preload is not None:
            columns["preload"] = self.preload
        columns["time"] = self.time
        return columns


class LinkResults(_Elements):
    """Flows and times per link, in the order of ``network.link_ids``."""

    _prefix = "link"

    @cached_property
    def voc(self) -> NDArray[np.float64]:
        """Volume over capacity (``volume`` already includes the preload)."""
        return _fixed(self.volume / self._network.capacity)

    def to_pandas(self) -> Any:
        """One row per link as a pandas DataFrame, indexed by ``link_id``.

        Columns: ``gmns_link_id`` for GMNS networks, ``from_node``, ``to_node`` (node ids),
        ``flow`` (vehicles of all classes), ``flow_<class>`` when there are several classes,
        ``volume`` (in car units, preload included), ``preload`` if one was given, ``voc``
        (volume over capacity) and ``time``.
        """
        net = self._network
        from_node, to_node = net.link_nodes()
        columns: Dict[str, Any] = {}
        if net.gmns_link_ids is not None:
            columns["gmns_link_id"] = net.gmns_link_ids
        columns.update(from_node=from_node, to_node=to_node)
        flows = self._flow_columns()
        time = flows.pop("time")
        columns.update(flows)
        columns["voc"] = self.voc
        columns["time"] = time
        pd = _pandas()
        return pd.DataFrame(columns, index=pd.Index(net.link_ids, name="link_id"))


class TurnResults(_Elements):
    """Flows and times per turn, in turn order (see ``Network.turn_links``)."""

    _prefix = "turn"

    def to_pandas(self) -> Any:
        """One row per turn as a pandas DataFrame, indexed by turn number.

        Columns: ``from_link``, ``to_link`` (link ids), ``node`` (the node id where the turn
        happens), then the same flow, volume, preload and time columns as the link table (no
        ``voc``).
        """
        net = self._network
        from_link, to_link = net._raw.turn_links()
        columns: Dict[str, Any] = {
            "from_link": net.link_ids[from_link],
            "to_link": net.link_ids[to_link],
            "node": net.node_ids[net._to[from_link]],
        }
        columns.update(self._flow_columns())
        table = _pandas().DataFrame(columns)
        table.index.name = "turn"
        return table


class PathResults:
    """The paths of the final solution, with the flow and travel time of each.

    The attributes hold every class and are positional, like ``result.links.flow``: entry
    ``i`` of ``flow``, ``time``, ``origin``, ``destination`` and ``class_index`` belongs to
    path ``i``, and its links are ``links[link_offsets[i]:link_offsets[i + 1]]``. They are
    the same arrays as in ``arrays()`` under the same names, read-only and cached. Use
    ``arrays(class)`` or ``to_pandas(class)`` for one class, and ``len(paths)`` for the
    number of paths.
    """

    def __init__(self, raw: _RawResult, class_names: Sequence[str], network: Network) -> None:
        self._raw = raw
        self._class_names = list(class_names)
        self._network = network

    @cached_property
    def _all(self) -> Dict[str, NDArray[Any]]:
        return {key: _fixed(value) for key, value in self.arrays().items()}

    @property
    def class_index(self) -> NDArray[np.int64]:
        """The position of each path's class (see ``result.class_names``)."""
        return self._all["class_index"]

    @property
    def origin(self) -> NDArray[np.int64]:
        """The origin node of each path, as a position in ``network.node_ids``."""
        return self._all["origin"]

    @property
    def destination(self) -> NDArray[np.int64]:
        """The destination node of each path, as a position in ``network.node_ids``."""
        return self._all["destination"]

    @property
    def flow(self) -> NDArray[np.float64]:
        """The vehicles on each path."""
        return self._all["flow"]

    @property
    def time(self) -> NDArray[np.float64]:
        """The travel time of each path, in the units of the link times."""
        return self._all["time"]

    @property
    def links(self) -> NDArray[np.int64]:
        """The links of all paths back to back, as positions in ``network.link_ids``."""
        return self._all["links"]

    @property
    def link_offsets(self) -> NDArray[np.int64]:
        """Where each path starts in ``links``; one more entry than there are paths."""
        return self._all["link_offsets"]

    def __len__(self) -> int:
        """The number of paths, over all classes."""
        return len(self._all["flow"])

    def arrays(self, classes: Union[int, str, None] = None) -> Dict[str, NDArray[Any]]:
        """The paths of one class, or of all classes, as flat arrays.

        Returns ``class_index`` (the position of the path's class), ``origin``,
        ``destination``, ``flow`` and ``time`` (one entry per path), ``link_offsets`` (one more
        entry) and
        ``links`` (all links back to back; the links of path ``i`` are
        ``links[link_offsets[i]:link_offsets[i + 1]]``). Origins and destinations are node
        positions and links are link positions: ``network.node_ids[p["origin"]]`` and
        ``network.link_ids[p["links"]]`` give the ids.

        Args:
            classes: A class name or position; ``None`` (default) gives all classes.

        Raises:
            KeyError: If no class has that name.
            IndexError: If the class does not exist.
        """
        parts = []
        for k in _select(self._class_names, classes):
            p = dict(self._raw.paths(k))
            p["class_index"] = np.full(len(p["flow"]), k, dtype=np.int64)
            parts.append(p)
        if len(parts) == 1:
            return parts[0]
        out: Dict[str, NDArray[Any]] = {
            key: np.concatenate([p[key] for p in parts])
            for key in ("class_index", "origin", "destination", "flow", "time", "links")
        }
        bases = np.cumsum([0] + [len(p["links"]) for p in parts])
        out["link_offsets"] = np.concatenate(
            [p["link_offsets"][:-1] + base for p, base in zip(parts, bases)] + [bases[-1:]]
        ).astype(np.int64)
        return out

    def to_pandas(self, classes: Union[int, str, None] = None) -> Any:
        """One row per path as a pandas DataFrame.

        Columns: ``class`` (when the assignment has several classes), ``origin``,
        ``destination`` (node ids), ``flow``, ``time`` and ``links`` (a tuple of link ids).
        ``classes`` limits it to one class, by name or position.
        """
        net = self._network
        p = self.arrays(classes)
        ids = net.link_ids[p["links"]].tolist()
        links = [tuple(ids[a:b]) for a, b in zip(p["link_offsets"][:-1], p["link_offsets"][1:])]
        columns: Dict[str, Any] = {
            "origin": net.node_ids[p["origin"]],
            "destination": net.node_ids[p["destination"]],
            "flow": p["flow"],
            "time": p["time"],
            "links": links,
        }
        if len(self._class_names) > 1:
            names = np.array(self._class_names, dtype=object)
            columns = {"class": names[p["class_index"]], **columns}
        table = _pandas().DataFrame(columns)
        table.index.name = "path"
        return table


class UnroutedDemand:
    """Demand that ``unreachable="skip"`` left out because no allowed path serves it.

    Empty (``len(result.unrouted) == 0``) when everything was routable or the
    ``unreachable`` option is ``"error"``.
    """

    def __init__(self, raw: _RawResult, class_names: Sequence[str], network: Network) -> None:
        self._raw = raw
        self._class_names = list(class_names)
        self._network = network

    @cached_property
    def by_class(self) -> ClassFlows:
        """Trips left out, one total per class. Index by position or by class name."""
        return ClassFlows(self._class_names, list(self._raw.unrouted_flow))

    @cached_property
    def flow(self) -> float:
        """Trips left out, over all classes."""
        return float(sum(self.by_class))

    def arrays(self) -> Dict[str, NDArray[Any]]:
        """The left-out pairs as flat arrays: ``class_index`` (position), ``origin``,
        ``destination`` (node positions) and ``flow``."""
        return self._raw.unrouted()

    def to_pandas(self) -> Any:
        """One row per left-out origin-destination pair as a pandas DataFrame.

        Columns: ``class`` (when there are several), ``origin``, ``destination`` (node ids),
        ``flow``.
        """
        u = self.arrays()
        net = self._network
        columns: Dict[str, Any] = {
            "origin": net.node_ids[u["origin"]],
            "destination": net.node_ids[u["destination"]],
            "flow": u["flow"],
        }
        if len(self._class_names) > 1:
            columns = {"class": [self._class_names[k] for k in u["class_index"]], **columns}
        return _pandas().DataFrame(columns)

    def __len__(self) -> int:
        """The number of left-out origin-destination pairs."""
        return len(self.arrays()["flow"])

    def __repr__(self) -> str:
        return f"UnroutedDemand(pairs={len(self)}, flow={self.flow})"


@dataclass(frozen=True)
class WarmStartInfo:
    """What a warm start could reuse of the earlier result."""

    kept_paths: int
    """Paths taken over, over all classes."""
    reassigned_flow: float
    """Trips without a usable earlier path, because it was closed or the pair is new."""


@dataclass(frozen=True)
class Diagnostics:
    """How the solver got to the result."""

    sweep_gaps: NDArray[np.float64]
    """The relative gap after each sweep."""
    times: Dict[str, float]
    """Seconds per phase: ``initial_assignment``, ``shortest_paths``, ``flow_updates``,
    ``sweep_rebuild`` and ``gap_checks``."""
    objective: float
    """The Beckmann objective at the solution, or NaN when it is not defined: it needs
    a single class with PCE 1."""
    warm_start: Optional[WarmStartInfo] = None
    """What was reused of the ``warm_start`` result; None without one."""


class AssignResult:
    """The outcome of :func:`pytraf.assign`; build it with ``network.assign(...)``.

    Attributes:
        converged: Whether the relative gap reached the requested ``gap``.
        iterations: Sweeps over all origins that were run.
        relative_gap: The relative gap at the end.
        network: The network the result belongs to.
        class_names: One name per class: the ``TrafficClass`` name, or its position.
        links: Flows and times per link.
        turns: Flows and times per turn.
        paths: The paths and their flows.
        unrouted: Demand left out by ``unreachable="skip"``.
        unknown_zone_flow: Trips left out because a GMNS zone has no node in the network
            (only with ``Demand.from_gmns(..., skip_unknown_zones=True)``), else 0.
        diagnostics: Sweep gaps, phase times and the objective.
    """

    def __init__(self, raw: _RawResult, network: Network, unknown_zone_flow: float = 0.0) -> None:
        self._raw = raw
        self.converged: bool = raw.converged
        self.iterations: int = raw.iterations
        self.relative_gap: float = raw.relative_gap
        self.network: Network = network
        self.class_names: List[str] = list(raw.class_names)
        self.links = LinkResults(raw, self.class_names, network)
        self.turns = TurnResults(raw, self.class_names, network)
        self.paths = PathResults(raw, self.class_names, network)
        self.unrouted = UnroutedDemand(raw, self.class_names, network)
        self.unknown_zone_flow: float = float(unknown_zone_flow)
        objective = raw.objective
        self.diagnostics = Diagnostics(
            sweep_gaps=_fixed(raw.sweep_gaps),
            times=dict(raw.times),
            objective=float("nan") if objective is None else objective,
            warm_start=None if raw.warm_start is None else WarmStartInfo(*raw.warm_start),
        )

    def summary(self) -> str:
        """A short readable account of the run: convergence, trips per class, demand
        left out and the busiest link."""
        names = self.class_names
        state = "converged" if self.converged else "did not converge"
        lines = [f"{state} after {self.iterations} sweeps, relative gap {self.relative_gap:.3e}"]
        assigned = [float(np.sum(self.paths.arrays(k)["flow"])) for k in range(len(names))]
        noun = "class" if len(names) == 1 else "classes"
        lines.append(f"{sum(assigned):,.1f} trips assigned in {len(names)} {noun}")
        if len(names) > 1:
            width = max(len(n) for n in names)
            lines += [f"  {n:<{width}}  {trips:,.1f}" for n, trips in zip(names, assigned)]
        if self.unrouted.flow > 0:
            lines.append(
                f"{self.unrouted.flow:,.1f} trips left out: no allowed path "
                f"({len(self.unrouted)} origin-destination pairs)"
            )
        if self.unknown_zone_flow > 0:
            lines.append(f"{self.unknown_zone_flow:,.1f} trips left out: zone without a node")
        if len(self.links.voc) > 0:
            busiest = int(np.argmax(self.links.voc))
            link = self.network.link_ids[busiest]
            lines.append(f"busiest link: {link} (volume/capacity {self.links.voc[busiest]:.2f})")
        return "\n".join(lines)

    def __repr__(self) -> str:
        return (
            f"AssignResult(converged={self.converged}, iterations={self.iterations}, "
            f"relative_gap={self.relative_gap:.3e}, classes={len(self.class_names)})"
        )
