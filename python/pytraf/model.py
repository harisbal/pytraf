"""The model objects: `Network`, `Demand` and `TrafficClass`, and `assign`.

All three are immutable. They know links and nodes by the caller's ids; `assign` translates the
ids to positions, which is all the Rust extension knows, and the results translate them back.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray

from . import _pytraf
from ._ids import Lookup, as_ids, concat_ids, factorize, same_ids, show
from .options import Order, Unreachable
from .results import AssignResult
from .turns import columns_from_pairs, is_pair_dict

__all__ = ["Demand", "Network", "TrafficClass", "assign"]


def _column(
    table: Any, name: str, dtype: Any, rows: int, what: str, *, required: bool = True
) -> np.ndarray | None:
    """One value column of a DataFrame or mapping as a contiguous numpy array of `dtype`, with
    `rows` entries. A scalar applies to every row; any other length is an error that names
    the table (`what`), the column and both lengths. A length-1 array is not a scalar."""
    if name not in table:
        if required:
            raise ValueError(f"missing column '{name}' in {what}")
        return None
    given = table[name]
    where = f"{what}['{name}']"
    if np.ndim(given) == 0:
        try:
            value = np.asarray(given, dtype=dtype)
        except (TypeError, ValueError):
            raise ValueError(f"{where}: cannot read {given!r} as {np.dtype(dtype).name}") from None
        return np.full(rows, value, dtype=dtype)
    try:
        array = np.asarray(given, dtype=dtype)
    except (TypeError, ValueError):
        raise ValueError(f"{where}: cannot read the values as {np.dtype(dtype).name}") from None
    if array.ndim != 1:
        raise ValueError(f"{where} must be one value per row, not an array of shape {array.shape}")
    _same_rows(where, len(array), rows, what)
    return np.ascontiguousarray(array)


def _same_rows(where: str, length: int, rows: int, what: str) -> None:
    if length != rows:
        raise ValueError(f"{where} has {length} entries, but {what} has {rows} rows")


def _id_column(table: Any, name: str, what: str, *, required: bool = True) -> np.ndarray | None:
    """One column of ids; see `as_ids`. If there is no such column but a level of the table's
    pandas index has that name, the level is used. If both exist they must hold the same ids.
    An id column is never a scalar: it needs one id per row."""
    if name in table and np.ndim(table[name]) == 0:
        raise ValueError(
            f"{what}['{name}'] must be a column with one id per row, not the single value "
            f"{table[name]!r}"
        )
    column = as_ids(table[name], f"{what}['{name}']") if name in table else None
    index = getattr(table, "index", None)  # duck-typed: dicts have none
    if name in (getattr(index, "names", None) or []):
        level = as_ids(index.get_level_values(name), f"{what} index level '{name}'")
        if column is not None and not same_ids(column, level):
            raise ValueError(f"{what}: the column and the index level '{name}' hold different ids")
        return level
    if column is None and required:
        raise ValueError(f"missing column '{name}'")
    return column


def _frozen(array: NDArray[Any]) -> NDArray[Any]:
    array = np.array(array)
    array.flags.writeable = False
    return array


# ------------------------------------------------------------------ values per link


class _Keyed:
    """Values per link or per turn as the caller gave them: keyed by id (`keys` is the array of
    link ids, or a pair of arrays for turns) or in network order (`keys` is None)."""

    __slots__ = ("keys", "values")

    def __init__(self, keys: Any, values: NDArray[Any]) -> None:
        self.keys = keys
        self.values = _frozen(values)


def _keyed(spec: Any, dtype: Any, what: str, pairs: bool = False) -> _Keyed | None:
    """Reads a Series, a dict or an array-like of per-link (or per-turn) values."""
    if spec is None:
        return None
    if isinstance(spec, Mapping):
        values = np.asarray(list(spec.values()), dtype=dtype)
        keys: Any = list(spec.keys())
        if pairs:
            if any(not (isinstance(k, tuple) and len(k) == 2) for k in keys):
                raise ValueError(f"{what}: keys must be (from_link, to_link) pairs")
            return _Keyed(
                (as_ids([k[0] for k in keys], what), as_ids([k[1] for k in keys], what)), values
            )
        return _Keyed(as_ids(keys, what), values)
    if getattr(spec, "ndim", 1) != 1:  # a DataFrame or a 2-D array
        raise ValueError(f"{what} must be one-dimensional: a Series, a dict or one column")
    if hasattr(spec, "index") and hasattr(spec, "to_numpy"):  # a pandas Series
        values = spec.to_numpy(dtype=dtype)
        index = spec.index
        if pairs:
            if getattr(index, "nlevels", 1) != 2:
                raise ValueError(f"{what}: the index must hold (from_link, to_link) pairs")
            return _Keyed(
                (as_ids(index.get_level_values(0), what), as_ids(index.get_level_values(1), what)),
                values,
            )
        return _Keyed(as_ids(index, what), values)
    array = np.asarray(spec, dtype=dtype)
    if array.ndim != 1:
        raise ValueError(f"{what} must be one-dimensional")
    return _Keyed(None, array)


def _per_position(
    given: _Keyed | None,
    positions: Any,
    size: int,
    default: Any,
    dtype: Any,
    what: str,
) -> NDArray[Any] | None:
    """Values for every link (or turn) in network order. `positions` maps the keys to
    positions; links left out of a keyed input get `default`."""
    if given is None:
        return None
    if given.keys is None:
        if len(given.values) != size:
            raise ValueError(f"{what} has {len(given.values)} entries, expected {size}")
        return np.ascontiguousarray(given.values, dtype=dtype)
    at = positions(given.keys)
    if len(np.unique(at)) != len(at):
        raise ValueError(f"{what}: the same id appears more than once")
    out = np.full(size, default, dtype=dtype)
    out[at] = given.values
    return out


# ------------------------------------------------------------------ Network


class Network:
    """A road network with its link delay functions and turn table.

    Build one with `from_tables`, `from_tntp` or `from_gmns`. Links and nodes are known by
    their ids: the ``link_id`` column (row numbers without one), and whatever ``from_node`` and
    ``to_node`` contain. Ids are integers or strings, compared as given, so ``1`` and ``"1"`` are
    different ids. Link delay is the BPR function
    ``free_flow_time * (1 + b * (volume / capacity) ** power)``.

    The network is immutable. Per-link and per-node arrays (``capacity``, ``is_centroid``, and
    the arrays of a result) are in the order of ``link_ids`` and ``node_ids``.
    """

    __slots__ = (
        "_explicit",
        "_from",
        "_gmns_link_ids",
        "_link_ids",
        "_links",
        "_node_ids",
        "_node_list",
        "_nodes",
        "_raw",
        "_to",
        "_turn_keys",
        "_turn_order",
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise TypeError(
            "use Network.from_tables, Network.from_tntp or Network.from_gmns to build a network"
        )

    @classmethod
    def _new(
        cls,
        raw: Any,
        link_ids: NDArray[Any],
        node_ids: NDArray[Any],
        explicit: bool,
        gmns_link_ids: NDArray[Any] | None = None,
    ) -> Network:
        self = object.__new__(cls)
        self._raw = raw
        self._link_ids = _frozen(link_ids)
        self._node_ids = _frozen(node_ids)
        self._explicit = explicit
        self._gmns_link_ids = None if gmns_link_ids is None else _frozen(gmns_link_ids)
        self._from, self._to = (_frozen(a.astype(np.int64)) for a in raw.link_nodes())
        self._links = Lookup(self._link_ids, "link")
        self._nodes = Lookup(self._node_ids, "node")
        from_link, to_link = (a.astype(np.int64) for a in raw.turn_links())
        keys = from_link * max(len(link_ids), 1) + to_link
        self._turn_order = np.argsort(keys)
        self._turn_keys = keys[self._turn_order]
        self._node_list = None
        return self

    # ------------------------------------------------------------ constructors

    @staticmethod
    def from_tables(
        links: Any,
        turns: Any | None = None,
        *,
        nodes: Any | None = None,
        allow_u_turns: bool = False,
    ) -> Network:
        """Builds a network from flat tables (pandas DataFrames or dicts of arrays).

        ``links`` needs the columns ``from_node``, ``to_node``, ``free_flow_time`` and
        ``capacity``; ``b`` (default 0.15), ``power`` (default 4) and ``link_id`` are optional.
        The link ids must be unique. Without a ``link_id`` column they are the row numbers. A
        pandas index level named ``link_id`` counts as the column, and the same holds for every
        id column of the tables (``node_id``, ``from_node``, ``from_link``, ...).

        Node ids are whatever ``from_node`` and ``to_node`` contain: integers or strings, in
        any order and with gaps. Without ``nodes`` the nodes are the ids the links use, in sorted
        order (integers first).

        ``nodes`` is an optional table with ``node_id`` and, optionally, ``is_centroid``. Give
        it for nodes without links, for the node order, or to mark zone centroids: paths may
        start or end at a centroid but never pass through it. It must contain every node the
        links use.

        ``turns`` is optional and lists exceptions and delays by link ids. It is a dict
        keyed by ``(from_link, to_link)`` whose values are `BANNED`, a number (a fixed
        penalty in minutes) or a `Delay`::

            {("centre-1", "shortcut"): pytraf.BANNED,
             ("ring-1", "ring-2"): 0.5,
             ("centre-1", "centre-2"): pytraf.Delay(free_flow=0.2, capacity=900)}

        An empty dict means no turns. For many turns, give a table instead (a DataFrame or
        a dict of arrays) with the columns ``from_link`` and ``to_link`` (required),
        ``banned`` (bool), ``penalty`` (fixed delay, NaN = none) and ``delay_free_flow``,
        ``delay_capacity``, ``delay_b``, ``delay_power`` (a BPR delay on the turn's own flow;
        give all four or none). Turns not listed are allowed at zero cost, except U-turns
        unless ``allow_u_turns``. Use `turn_links` to see which turns exist.

        In ``links``, ``nodes`` and ``turns``, a value column (``capacity``,
        ``free_flow_time``, ``b``, ``power``, ``is_centroid``, ``banned``, ``penalty``,
        ``delay_*``) may be a single value, which applies to every row. Id columns may not.

        Raises:
            ValueError: For a missing column, a column whose length is not the number of rows,
                duplicate link ids, a node or link that is not in its table, a turn rule that is
                not `BANNED`, a number or a `Delay`, or invalid values.
        """
        from_ids = _id_column(links, "from_node", "links")
        to_ids = _id_column(links, "to_node", "links")
        n = len(from_ids)
        _same_rows("links['to_node']", len(to_ids), n, "links")
        link_ids = _id_column(links, "link_id", "links", required=False)
        explicit = link_ids is not None
        if not explicit:
            link_ids = np.arange(n, dtype=np.int64)
        _same_rows("links['link_id']", len(link_ids), n, "links")
        link_lookup = Lookup(link_ids, "link")

        centroid = None
        if nodes is None:
            node_ids, _ = factorize(concat_ids(from_ids, to_ids))
            source = "the network"
        else:
            node_ids = _id_column(nodes, "node_id", "nodes")
            centroid = _column(
                nodes, "is_centroid", np.bool_, len(node_ids), "nodes", required=False
            )
            source = "`nodes`"
        node_lookup = Lookup(node_ids, "node")
        from_pos = node_lookup.resolve(from_ids, "links['from_node']", "node", source)
        to_pos = node_lookup.resolve(to_ids, "links['to_node']", "node", source)

        turn_arrays = None
        if isinstance(turns, Mapping) and not turns:
            turns = None  # an empty dict: no turns
        elif isinstance(turns, Mapping) and is_pair_dict(turns):
            turns = columns_from_pairs(turns)
        if turns is not None:
            from_link = _id_column(turns, "from_link", "turns")
            to_link = _id_column(turns, "to_link", "turns")
            m = len(from_link)
            _same_rows("turns['to_link']", len(to_link), m, "turns")
            turn_arrays = {
                "from_link": link_lookup.resolve(from_link, "turns['from_link']", "link"),
                "to_link": link_lookup.resolve(to_link, "turns['to_link']", "link"),
            }
            for name, dtype in [
                ("banned", np.bool_),
                ("penalty", np.float64),
                ("delay_free_flow", np.float64),
                ("delay_capacity", np.float64),
                ("delay_b", np.float64),
                ("delay_power", np.float64),
            ]:
                column = _column(turns, name, dtype, m, "turns", required=False)
                if column is not None:
                    turn_arrays[name] = column
        raw = _pytraf._Network(
            len(node_ids),
            np.ascontiguousarray(from_pos),
            np.ascontiguousarray(to_pos),
            _column(links, "free_flow_time", np.float64, n, "links"),
            _column(links, "capacity", np.float64, n, "links"),
            _column(links, "b", np.float64, n, "links", required=False),
            _column(links, "power", np.float64, n, "links", required=False),
            centroid,
            turn_arrays,
            allow_u_turns,
        )
        return Network._new(raw, link_ids, node_ids, explicit)

    @staticmethod
    def from_tntp(path: str) -> Network:
        """Reads a TNTP ``*_net.tntp`` file.

        Node ids are the numbers in the file minus 1, so they start at 0, and the same holds
        for `Demand.from_tntp`. Link ids are the row numbers, in file order, and
        ``<FIRST THRU NODE>`` becomes the centroid mask.
        """
        raw = _pytraf._Network.from_tntp(str(path))
        return Network._new(
            raw,
            np.arange(raw.num_links, dtype=np.int64),
            np.arange(raw.num_nodes, dtype=np.int64),
            False,
        )

    @staticmethod
    def from_gmns(
        path: str,
        length_unit: str | None = None,
        speed_unit: str | None = None,
        zone_nodes_are_centroids: bool = False,
    ) -> Network:
        """Reads a GMNS dataset directory (``node.csv``, ``link.csv``, optional
        ``movement.csv`` and ``config.csv``). Times are in minutes; capacity is per
        link (per-lane capacity times lanes).

        Node and link ids are the strings in the files. An undirected link becomes two
        links: the second, which runs the other way, is named ``<link_id>:reverse``, and it
        is an error if the file already has that id. `gmns_link_ids` holds the id in the file
        for every link, so results still join to ``link.csv``.

        ``length_unit`` (e.g. ``"mile"``, ``"foot"``, ``"km"``) and ``speed_unit``
        (``"mph"``, ``"kph"``) override ``config.csv`` and are required without it. A
        movement table restricts an inbound link only if it lists a movement for it.
        With ``zone_nodes_are_centroids`` zone nodes cannot be passed through.
        """
        raw = _pytraf._Network.from_gmns(
            str(path), length_unit, speed_unit, zone_nodes_are_centroids
        )
        file_ids = np.array(raw.link_ids, dtype=str)
        reverse = np.array(raw.is_reverse_copy, dtype=bool)
        link_ids = file_ids.copy()
        if reverse.any():
            link_ids = np.array(
                [f"{i}:reverse" if r else i for i, r in zip(file_ids.tolist(), reverse.tolist())],
                dtype=str,
            )
            taken = set(file_ids[~reverse].tolist())
            clash = [i for i in link_ids[reverse].tolist() if i in taken]
            if clash:
                raise ValueError(
                    f"link.csv already has the link id(s) {show(clash)}, which would name the "
                    "reverse copy of an undirected link; rename them"
                )
        return Network._new(raw, link_ids, np.array(raw.node_ids, dtype=str), True, file_ids)

    # ------------------------------------------------------------ properties

    @property
    def link_ids(self) -> NDArray[Any]:
        """The id of every link, in link order. The ``link_id`` column, or the row numbers."""
        return self._link_ids

    @property
    def node_ids(self) -> NDArray[Any]:
        """The id of every node, in node order."""
        return self._node_ids

    @property
    def gmns_link_ids(self) -> NDArray[Any] | None:
        """For GMNS networks: the ``link_id`` in the file for every link (an undirected
        link's two copies share one). ``None`` for other networks."""
        return self._gmns_link_ids

    @property
    def num_nodes(self) -> int:
        """Number of nodes."""
        return len(self._node_ids)

    @property
    def num_links(self) -> int:
        """Number of links."""
        return len(self._link_ids)

    @property
    def num_turns(self) -> int:
        """Number of allowed turns in the turn table."""
        return self._raw.num_turns

    @property
    def capacity(self) -> NDArray[np.float64]:
        """Capacity per link."""
        return self._raw.capacity

    @property
    def is_centroid(self) -> NDArray[np.bool_]:
        """Per node: True if paths may only start or end there."""
        return self._raw.is_centroid

    def link_nodes(self) -> tuple[NDArray[Any], NDArray[Any]]:
        """Returns the from-node id and to-node id of every link, in link order."""
        return self._node_ids[self._from], self._node_ids[self._to]

    def turn_links(self) -> tuple[NDArray[Any], NDArray[Any]]:
        """Returns the incoming and outgoing link id of every turn, in turn order."""
        from_link, to_link = self._raw.turn_links()
        return self._link_ids[from_link], self._link_ids[to_link]

    def assign(
        self,
        classes: Demand | TrafficClass | Sequence[Demand | TrafficClass],
        *,
        gap: float = 1e-6,
        max_iter: int = 200,
        order: Order | str = Order.FIXED,
        seed: int = 0,
        chunk_size: int = 0,
        threads: int | None = None,
        link_preload: Any | None = None,
        turn_preload: Any | None = None,
        unreachable: Unreachable | str = Unreachable.ERROR,
        warm_start: AssignResult | None = None,
    ) -> AssignResult:
        """Finds the user equilibrium on this network by path-based gradient projection.

        The same as ``pytraf.assign(self, classes, ...)``, where all the options are
        described. Everything after ``classes`` is keyword-only."""
        return assign(
            self,
            classes,
            gap=gap,
            max_iter=max_iter,
            order=order,
            seed=seed,
            chunk_size=chunk_size,
            threads=threads,
            link_preload=link_preload,
            turn_preload=turn_preload,
            unreachable=unreachable,
            warm_start=warm_start,
        )

    # ------------------------------------------------------------ internals

    def _turn_positions(
        self, keys: tuple[NDArray[Any], NDArray[Any]], what: str
    ) -> NDArray[np.int64]:
        """The turn id of each (from_link, to_link) pair of ids."""
        from_link = self._links.resolve(keys[0], f"{what} from_link", "link")
        to_link = self._links.resolve(keys[1], f"{what} to_link", "link")
        wanted = from_link * max(self.num_links, 1) + to_link
        at = np.minimum(np.searchsorted(self._turn_keys, wanted), max(len(self._turn_keys) - 1, 0))
        hit = self._turn_keys[at] == wanted if len(self._turn_keys) else np.zeros(len(wanted), bool)
        if not hit.all():
            bad = [(a, b) for a, b in zip(keys[0][~hit].tolist(), keys[1][~hit].tolist())]
            raise ValueError(f"{what}: not an allowed turn: {show(bad)}")
        return self._turn_order[at]

    def _node_labels(self) -> list[Any]:
        """The node ids as a list, for error messages."""
        if self._node_list is None:
            self._node_list = self._node_ids.tolist()
        return self._node_list

    def __repr__(self) -> str:
        return f"Network(nodes={self.num_nodes}, links={self.num_links}, turns={self.num_turns})"


# ------------------------------------------------------------------ Demand


class Demand:
    """Trips between nodes in long format (a zone is a node).

    Build one with `from_table`, `from_tntp` or `from_gmns`. A demand keeps the ids it was
    given and does not need a network: `assign` looks them up, so one demand serves every
    variant of a network. Repeated origin-destination pairs add up, and trips with the same
    origin and destination use no network and are skipped. The demand is immutable.
    """

    __slots__ = (
        "_destination_codes",
        "_destinations",
        "_flows",
        "_origin_codes",
        "_origins",
        "_skip_unknown_zones",
        "_zones",
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise TypeError(
            "use Demand.from_table, Demand.from_tntp or Demand.from_gmns to build a demand"
        )

    @classmethod
    def _new(
        cls,
        origins: NDArray[Any],
        destinations: NDArray[Any],
        flows: NDArray[np.float64],
        zones: bool = False,
        skip_unknown_zones: bool = False,
    ) -> Demand:
        if not (len(origins) == len(destinations) == len(flows)):
            raise ValueError("origin, destination and flow differ in length")
        self = object.__new__(cls)
        # Only the distinct ids and a code per row are kept: lookups then cost one search per
        # distinct id, not per row.
        origin_ids, origin_codes = factorize(origins)
        destination_ids, destination_codes = factorize(destinations)
        self._origins = _frozen(origin_ids)
        self._origin_codes = _frozen(origin_codes)
        self._destinations = _frozen(destination_ids)
        self._destination_codes = _frozen(destination_codes)
        self._flows = _frozen(np.ascontiguousarray(flows, dtype=np.float64))
        self._zones = zones
        self._skip_unknown_zones = skip_unknown_zones
        return self

    @staticmethod
    def from_table(table: Any) -> Demand:
        """Builds a demand from a long-format table (a pandas DataFrame or a dict of
        arrays) with columns ``origin``, ``destination`` and ``flow``. Origins and destinations
        are node ids, as in the network, and may be index levels of that name (as after a
        ``groupby``); ``flow`` is non-negative and may be a single value for every row."""
        origins = _id_column(table, "origin", "trips")
        destinations = _id_column(table, "destination", "trips")
        _same_rows("trips['destination']", len(destinations), len(origins), "trips")
        return Demand._new(
            origins, destinations, _column(table, "flow", np.float64, len(origins), "trips")
        )

    @staticmethod
    def from_tntp(path: str) -> Demand:
        """Reads a TNTP ``*_trips.tntp`` file. Node ids are the numbers in the file minus 1,
        as in `Network.from_tntp`."""
        origins, destinations, flows = _pytraf.read_tntp_trips(str(path))
        return Demand._new(origins, destinations, flows)

    @staticmethod
    def from_gmns(
        path: str,
        origin: str = "o_zone_id",
        destination: str = "d_zone_id",
        flow: str = "volume",
        skip_unknown_zones: bool = False,
    ) -> Demand:
        """Reads a zone-to-zone demand CSV for use with a network read by
        `Network.from_gmns`. ``origin``, ``destination`` and ``flow`` name the columns.

        The demand keeps the zone ids. `assign` splits a zone's trips equally over its nodes.
        A zone without a node is an error then, unless ``skip_unknown_zones``, in which case
        those trips are left out and summed in ``result.unknown_zone_flow``.
        """
        origins, destinations, flows = _pytraf.read_gmns_zone_rows(
            str(path), origin, destination, flow
        )
        return Demand._new(
            np.array(origins, dtype=str),
            np.array(destinations, dtype=str),
            flows,
            zones=True,
            skip_unknown_zones=skip_unknown_zones,
        )

    @property
    def origins(self) -> NDArray[Any]:
        """The origin id of every row: node ids, or zone ids for `from_gmns`."""
        return self._origins[self._origin_codes]

    @property
    def destinations(self) -> NDArray[Any]:
        """The destination id of every row."""
        return self._destinations[self._destination_codes]

    @property
    def flows(self) -> NDArray[np.float64]:
        """The trips of every row."""
        return self._flows

    def total(self) -> float:
        """Total number of trips."""
        return float(self._flows.sum())

    def __len__(self) -> int:
        """The number of rows."""
        return len(self._flows)

    def __repr__(self) -> str:
        return f"Demand(rows={len(self)}, total={self.total()})"

    def _resolve(self, network: Network) -> tuple[Any, float]:
        """The demand on the positions of `network`, and the trips of unknown GMNS zones."""
        if self._zones:
            if network._raw.link_ids is None:
                raise ValueError(
                    "this demand holds GMNS zones; read the network with Network.from_gmns"
                )
            o, d, q, skipped = network._raw.expand_zones(
                self._origins.tolist(),
                self._destinations.tolist(),
                self._origin_codes,
                self._destination_codes,
                self._flows,
                self._skip_unknown_zones,
            )
            return _pytraf._Demand(network.num_nodes, o, d, q), skipped
        # One lookup for both, so an error names the unknown origins and destinations together.
        known = network._nodes.resolve(
            concat_ids(self._origins, self._destinations), "demand", "node"
        )
        origins, destinations = known[: len(self._origins)], known[len(self._origins) :]
        raw = _pytraf._Demand(
            network.num_nodes,
            origins[self._origin_codes],
            destinations[self._destination_codes],
            self._flows,
        )
        return raw, 0.0


# ------------------------------------------------------------------ TrafficClass


class TrafficClass:
    """One traffic class: demand plus how its vehicles load and move on the network.

    The class is immutable. ``extra_link_cost`` and ``allowed_links`` are looked up in `assign`,
    so one class can be used on several networks.

    Args:
        demand: The class's trips.
        pce: Passenger-car units one vehicle loads on the network (cars 1.0,
            trucks 2.5). Link delays depend on the PCE-weighted volume.
        extra_link_cost: Extra cost per link in the same units as travel time, for
            example a toll divided by the class's value of time. A pandas Series or dict
            keyed by link id (links left out cost nothing extra), or an array in link order.
        allowed_links: Bool per link, keyed or in link order like ``extra_link_cost``; links
            left out of a keyed input are allowed. A turn is usable only if both its links are.
        name: Label for the class in results (default: its position). Names must be unique.
    """

    __slots__ = ("_allowed_links", "_demand", "_extra_link_cost", "_name", "_pce")

    def __init__(
        self,
        demand: Demand,
        pce: float = 1.0,
        extra_link_cost: Any | None = None,
        allowed_links: Any | None = None,
        name: str | None = None,
    ) -> None:
        if not isinstance(demand, Demand):
            raise TypeError(f"demand must be a Demand, not {type(demand).__name__}")
        if name is not None and not isinstance(name, str):
            raise TypeError("name must be a string")
        self._demand = demand
        self._pce = float(pce)
        self._extra_link_cost = _keyed(extra_link_cost, np.float64, "extra_link_cost")
        self._allowed_links = _keyed(allowed_links, np.bool_, "allowed_links")
        self._name = name

    @property
    def demand(self) -> Demand:
        """The class's trips."""
        return self._demand

    @property
    def pce(self) -> float:
        """Passenger-car units per vehicle."""
        return self._pce

    @property
    def name(self) -> str | None:
        """The label, or ``None`` for the class's position."""
        return self._name

    def __repr__(self) -> str:
        return f"TrafficClass(name={self._name!r}, pce={self._pce}, demand={self._demand!r})"


# ------------------------------------------------------------------ assign


def _classes(classes: Any) -> list[TrafficClass]:
    items = list(classes) if isinstance(classes, (list, tuple)) else [classes]
    if not items:
        raise ValueError("assign needs at least one class")
    out = []
    for item in items:
        if isinstance(item, Demand):
            item = TrafficClass(item)
        elif not isinstance(item, TrafficClass):
            raise ValueError("classes must be a Demand, a TrafficClass or a list of them")
        out.append(item)
    return out


def _warm_link_map(network: Network, earlier: Network) -> NDArray[np.int64]:
    """For each link of the earlier network, its position in this one, or -1."""
    if network._explicit and earlier._explicit:
        link_map = network._links.find(earlier.link_ids)
        if not (link_map >= 0).any() and earlier.num_links:
            raise ValueError(
                "warm_start shares no link id with this network; ids are compared as given, "
                "so 1 and '1' differ"
            )
        return link_map
    same = (
        earlier.num_links == network.num_links
        and same_ids(earlier.link_nodes()[0], network.link_nodes()[0])
        and same_ids(earlier.link_nodes()[1], network.link_nodes()[1])
    )
    if not same:
        raise ValueError(
            "warm_start is for a network with different links, and at least one of the two has "
            "no link_id column, so links can only be matched by row number. Give both networks "
            "a link_id column, or use the same links in the same order"
        )
    return np.arange(network.num_links, dtype=np.int64)


def assign(
    network: Network,
    classes: Demand | TrafficClass | Sequence[Demand | TrafficClass],
    *,
    gap: float = 1e-6,
    max_iter: int = 200,
    order: Order | str = Order.FIXED,
    seed: int = 0,
    chunk_size: int = 0,
    threads: int | None = None,
    link_preload: Any | None = None,
    turn_preload: Any | None = None,
    unreachable: Unreachable | str = Unreachable.ERROR,
    warm_start: AssignResult | None = None,
) -> AssignResult:
    """Finds the user equilibrium by path-based gradient projection.

    This is also a method of the network: ``network.assign(classes, ...)`` is
    ``pytraf.assign(network, classes, ...)``. Everything after ``classes`` is keyword-only.

    The ids in the demand and classes are looked up in the network here, on every call. An
    origin or destination that is not a node of the network is an error, also with
    ``unreachable="skip"``; a node of the network without links is known, and its trips are
    unreachable.

    Args:
        network: The network.
        classes: A `Demand`, a `TrafficClass`, or a list of them. Classes are named by their
            ``name`` or their position, and the names must be unique.
        gap: Stop when the relative gap is at or below this.
        max_iter: Maximum number of sweeps over all origins.
        order: Origin order per sweep, an `Order` or its string value.
        seed: Seed for `Order.SHUFFLE`.
        chunk_size: Origins whose shortest paths are searched in parallel before their
            flow shifts are applied one at a time. `0` picks about 1/32 of the origins
            (between 1 and 64); `1` is the plain sequential sweep. Results do not
            depend on the number of threads.
        threads: Number of threads for the parallel parts (default: all cores, or
            `RAYON_NUM_THREADS`).
        link_preload: Fixed volume per link in car units, such as buses or through
            traffic, that is not assigned but adds to the volume the delays see. A pandas
            Series or dict keyed by link id (links left out get 0), or an array in link order.
        turn_preload: The same per turn, keyed by ``(from_link, to_link)`` (a dict, or a
            Series with a two-level index), or an array in turn order.
        unreachable: What to do with demand between nodes that no allowed path joins, an
            `Unreachable` or its string value. `Unreachable.ERROR` raises and names the
            pairs; `Unreachable.SKIP` leaves those trips out, assigns the rest and
            reports them in `AssignResult.unrouted`.
        warm_start: An earlier result to start from, instead of from scratch. Its paths
            are reused where they can still be driven, scaled to the current demand, and
            the trips of closed paths start on the cheapest path around the closure. The
            solution still meets ``gap``; after a small change it usually takes fewer
            sweeps. Classes are matched by name, and links by link id. If either network has
            no ``link_id`` column, the two must have the same links in the same order.

    Returns:
        The flows, paths and convergence information.

    Raises:
        ValueError: For malformed input, an unknown id, an unknown `order` or `unreachable`,
            duplicate class names, a `warm_start` whose links cannot be matched or that shares
            no class with this assignment, or demand that cannot be routed while `unreachable`
            is `Unreachable.ERROR`.
    """
    if not isinstance(network, Network):
        raise TypeError(f"network must be a Network, not {type(network).__name__}")
    order = str(Order(order))
    unreachable = str(Unreachable(unreachable))
    items = _classes(classes)
    names = [c.name if c.name is not None else str(k) for k, c in enumerate(items)]
    for k, name in enumerate(names):
        if name in names[:k]:
            raise ValueError(f"two classes are named {name!r}; class names must be unique")

    def per_link(given: _Keyed | None, default: Any, dtype: Any, what: str) -> Any:
        return _per_position(
            given,
            lambda keys: network._links.resolve(keys, what, "link"),
            network.num_links,
            default,
            dtype,
            what,
        )

    resolved: dict[int, tuple[Any, float]] = {}
    raw_classes = []
    for item, name in zip(items, names):
        if id(item.demand) not in resolved:
            resolved[id(item.demand)] = item.demand._resolve(network)
        raw_classes.append(
            _pytraf._TrafficClass(
                resolved[id(item.demand)][0],
                item.pce,
                per_link(item._extra_link_cost, 0.0, np.float64, "extra_link_cost"),
                per_link(item._allowed_links, True, np.bool_, "allowed_links"),
                name,
            )
        )
    # Per class, so two classes that share one demand count its unknown zones twice.
    unknown_zone_flow = sum(resolved[id(item.demand)][1] for item in items)

    link_preload_array = per_link(
        _keyed(link_preload, np.float64, "link_preload"), 0.0, np.float64, "link_preload"
    )
    turn_preload_array = _per_position(
        _keyed(turn_preload, np.float64, "turn_preload", pairs=True),
        lambda keys: network._turn_positions(keys, "turn_preload"),
        network.num_turns,
        0.0,
        np.float64,
        "turn_preload",
    )

    link_map = None
    if warm_start is not None:
        if not isinstance(warm_start, AssignResult):
            raise TypeError("warm_start must be an AssignResult")
        link_map = _warm_link_map(network, warm_start.network)

    raw = _pytraf.assign(
        network._raw,
        raw_classes,
        gap=gap,
        max_iter=max_iter,
        order=order,
        seed=seed,
        chunk_size=chunk_size,
        threads=threads,
        link_preload=link_preload_array,
        turn_preload=turn_preload_array,
        unreachable=unreachable,
        warm_start=None if warm_start is None else warm_start._raw,
        link_map=link_map,
        node_labels=network._node_labels(),
    )
    return AssignResult(raw, network, unknown_zone_flow)
