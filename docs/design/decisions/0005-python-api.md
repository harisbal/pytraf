# 0005. Python API conventions: your ids in, your ids out

*Revised for 0.4.0. Amends [0009](0009-gmns-input.md) (demand no longer
needs the network), [0012](0012-skip-unreachable-demand.md) and [0013](0013-grouped-result-and-checked-options.md)
(class selection, `to_pandas()`) and [0014](0014-warm-starts.md) (no `link_map`).*

**Decision.** Links and nodes are known by the caller's ids everywhere in the Python API. The Python layer translates
them to positions on the way in and back on the way out. The Rust core keeps working on positions and does not change.

```python
net = pytraf.Network.from_tables(links, nodes=nodes)   # link_id, from_node, to_node: your ids
demand = pytraf.Demand.from_table(trips)               # origin, destination: your node ids
base = net.assign(demand)
base.links.to_pandas()                                 # indexed by link_id

closed = pytraf.Network.from_tables(links[links["link_id"] != "bridge"], nodes=nodes)
closed.assign(demand, warm_start=base)                 # same demand, links matched by id
```

**Why.** This record used to say that ids are positions and that mapping them is the caller's job. In practice every
caller with real data writes the same code: build a node index, map origins and destinations through it, and translate
links and paths back. A mistake there is silent, because any position in range is a valid link. Positions also change
when a row is removed, which is why warm starts needed a `link_map`.

## Ids

- **Links** take their id from the `link_id` column. It must be unique. Without the column, ids are the row numbers.
  Every id column (`link_id`, `node_id`, `from_node`, `origin`, ...) may instead be a pandas index level of that name, so a
  `groupby` result works as it is; if both exist they must agree.
- **Nodes** are whatever `from_node` and `to_node` contain. Integers no longer have to start at 0 or be contiguous.
- **`nodes` is an optional table** with `node_id` and, optionally, `is_centroid`. It replaces `num_nodes` and the
  `is_centroid` mask. If given, it must contain every node the links use.
- **Ids are integers or strings and are compared as given.** `1` and `"1"` are different ids. The error for an unknown
  id names the first few, and says so if they would match as the other type.
- **Turns** are keyed by link id: a dict from `(from_link, to_link)` to `BANNED`, a number of minutes or a `Delay`, or
  a table with `from_link` and `to_link` columns.
- **TNTP** nodes keep their 0-based ids: the number in the file minus 1, for networks and demand alike. File numbers
  would match the published solutions, but the switch would silently shift every node in existing code.
- **GMNS** ids are strings, as in the files. An undirected link becomes two links that share a `link_id`, so the reverse
  copy is named `<link_id>:reverse`. It is an error if the file already uses that id. For these networks the link table
  also has a `gmns_link_id` column with the id in the file, so results still join to `link.csv`.

## Demand and classes

- **Demand does not need a network.** `Demand.from_table(table)`, `Demand.from_tntp(path)` and `Demand.from_gmns(path)`
  keep the ids they read. `assign` looks them up, so one demand serves every variant of a network. Until now a demand
  stored only the node count, so one built for another network of the same size went unnoticed.
- **A node the network does not have is an error**, also with `unreachable="skip"`, since it is usually a typo. A node
  that lost all its links is still known if it is in `nodes`; its trips are then unreachable, not unknown.
- **GMNS zones** are split over their nodes in `assign`, where the network is known. `skip_unknown_zones` stays an option
  of the demand, and the trips it drops are reported in the result instead of on the demand.
- **Values per link** (`allowed_links`, `extra_link_cost`, `link_preload`) may be a Series or dict keyed by link id, or
  an array in link order. Links left out of a keyed input get the default (allowed, or 0); an unknown id is an error.
  `turn_preload` works the same, keyed by `(from_link, to_link)`.
- **Classes are selected by name or position** everywhere: `links.by_class["trucks"]`, `paths.to_pandas("trucks")`,
  `paths.arrays("trucks")`. Without a selection you get all classes. `paths.arrays()` used to return only the first.
  Two classes with the same name are an error.

## Results

- **Arrays are positional, tables carry ids.** `result.links.flow` is in link order and `net.link_ids` is in the same
  order. The same holds for link and node numbers inside `arrays()`, which stays the fast route for large models:
  `net.link_ids[p["links"]]` translates them.
- **Tables come from `to_pandas()`**, the name polars and pyarrow use. `table()` did not say which library it
  returns. The link table is indexed by `link_id`; origins, destinations and the links of a path are ids. pandas is
  needed only here.
- **`volume` includes the preload**, so `volume / capacity` is `voc` and `volume` is what the delay functions see.
  `preload` still gives the fixed part; `flow` and `by_class` count assigned vehicles only.
- **`unrouted` follows `links`:** `flow` is the sum over the classes and `by_class` splits it. `total` goes.

## Warm starts

Links of the two networks are matched by id, and `link_map` is removed. This needs a `link_id` column on both networks.
If either uses row numbers, their links must have the same ends in the same order, as today; otherwise it is an error
that asks for a `link_id` column, because a removed row would shift every id after it.

## Unchanged

- The extension takes numpy arrays; tables are turned into arrays in Python.
- Network, demand and class objects are immutable, and `assign` releases the GIL, so assignments can run in threads.
- Errors are `ValueError` with the reason. An unknown class is a `KeyError` by name and an `IndexError` by position.
- Wheels are built with maturin against the stable ABI (Python 3.9 and later).

## Consequences

- **This breaks the 0.3 API**, so it ships as 0.4.0.
- `assign` now looks up ids on every call. On Chicago Regional (2.3 M OD pairs) that takes about 0.07 s, with integer or
  string ids, against several seconds for one sweep, so the demand does not remember its lookup.

## Alternatives considered

- **Keep positions and add a mapping helper.** It leaves the silent mistakes in place for everyone who does not use it.
- **Ids in the Rust core.** The solver would pay for lookups it never needs, and Rust callers have their own types.
- **`df` instead of `to_pandas()`.** Shorter, but it does not name the library, and there would be no matching name for
  another one.
- **Results that are DataFrames.** pandas would become a required dependency, and large models would pay for tables
  nobody reads.

**Not done yet:** Arrow PyCapsule input and output (zero-copy to and from polars and pyarrow).
