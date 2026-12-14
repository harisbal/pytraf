# Inputs and options

The reference for what goes into `Network`, `Demand`, `TrafficClass` and `assign`. For a gentler introduction,
start with the [Python guide](python.md).

??? example "Setup for the examples on this page"

    ```python
    import pandas as pd
    import pytraf

    # print numbers with thousands separators
    pd.options.display.float_format = "{:,.2f}".format

    links = pd.DataFrame({
        "link_id":        ["ring-1", "ring-2", "centre-1", "centre-2", "shortcut"],
        "from_node":      ["home", "ring", "home", "centre", "centre"],
        "to_node":        ["ring", "work", "centre", "work", "ring"],
        "free_flow_time": [6.0, 6.0, 4.0, 4.0, 1.0],
        "capacity":       [2000, 2000, 1500, 800, 1000],
    })
    trips = pd.DataFrame({"origin": ["home"], "destination": ["work"], "flow": [3000.0]})
    net = pytraf.Network.from_tables(links)
    demand = pytraf.Demand.from_table(trips)
    ```

## :material-table-column: Tables { #tables }

`Network.from_tables(links, turns=None, *, nodes=None, allow_u_turns=False)` and `Demand.from_table(table)` take
DataFrames or dicts of arrays. Any id column may also be a pandas index level of that name; see [ids](python.md#ids).

**Scalars.** A value column may be a single value, which applies to every row: `capacity`, `free_flow_time`, `b`,
`power`, `is_centroid`, `banned`, `penalty`, the `delay_*` columns and the `flow` of a demand. Id columns
(`link_id`, `from_node`, `to_node`, `node_id`, `from_link`, `to_link`, `origin`, `destination`) must have one id
per row, and a single value there is an error.

```python
uniform = pytraf.Network.from_tables({
    "from_node": [0, 1], "to_node": [1, 2],
    "free_flow_time": [5.0, 7.0],
    "capacity": 1800.0})   # 1800 on both links
uniform.capacity
```

```text
array([1800., 1800.])
```

Any other column must have one entry per row. A column of the wrong length is an error that names the table,
the column and both lengths. An array of one entry is not a scalar, so it is an error for a table of several rows:

```python
pytraf.Network.from_tables({
    "from_node": [0, 1], "to_node": [1, 2],
    "free_flow_time": [5.0, 7.0], "capacity": [1800.0]})
```

```text
ValueError: links['capacity'] has 1 entries, but links has 2 rows
```

### Links { #links }

| column | meaning |
|---|---|
| `link_id` | optional; unique. Without it, the ids are the row numbers |
| `from_node`, `to_node` | node ids: integers or strings |
| `free_flow_time` | minutes on an empty road |
| `capacity` | vehicles per hour, positive |
| `b`, `power` | optional; the travel time is `free_flow_time * (1 + b * (volume / capacity) ** power)`, default `b=0.15`, `power=4` |

### Nodes { #nodes }

The optional `nodes` table. Without it the nodes are the ids the links use, in sorted order (integers first).

| column | meaning |
|---|---|
| `node_id` | the node id. If the table is given, it must contain every node the links use |
| `is_centroid` | optional bool. Routes can start and end at a centroid but never pass through it |

A zone is a node: `origin` and `destination` are node ids. Trips with `origin == destination` are skipped. Give
`nodes` for nodes without links, for a node order of your own, or to mark centroids.

### Turns { #turns }

Every pair of links that meet at a node is a turn, allowed at no cost, and U-turns are banned. `turns` changes
some of them. The two links of a turn must meet at a node. See [turns](python.md#turns) for the idea. There are two
forms.

**A dict**, for a few turns. The key is `(from_link, to_link)` and the value is one of:

| value | meaning |
|---|---|
| `pytraf.BANNED` | the turn is not allowed |
| a number | a fixed penalty in minutes, at least 0 |
| `pytraf.Delay(free_flow, capacity, b=0.15, power=4, penalty=None)` | a BPR delay on the turn's own volume, `free_flow * (1 + b * (volume / capacity) ** power)`, plus a fixed `penalty` if given |

```python
turns = {("centre-1", "shortcut"): pytraf.BANNED,
         ("ring-1", "ring-2"): 0.5,
         ("centre-1", "centre-2"): pytraf.Delay(0.2, 900, penalty=0.1)}
pytraf.Network.from_tables(links, turns)
```

```text
Network(nodes=4, links=5, turns=3)
```

An empty dict means no turns. All keys must be pairs: a dict that mixes pairs and column names, a key of another
type, and a value that is none of the three (a bool or NaN included) are errors that name the entry. A banned
turn cannot also have a delay.

**A table**, for many turns: a DataFrame or a dict of arrays, with one row per turn. The columns are:

| column | meaning |
|---|---|
| `from_link`, `to_link` | the two link ids, which must meet at a node |
| `banned` | the turn is not allowed |
| `penalty` | fixed extra time in minutes; NaN for none |
| `delay_free_flow`, `delay_capacity`, `delay_b`, `delay_power` | a BPR delay on the turn's own volume; all four or none |

`allow_u_turns=True` allows U-turns; a penalty on one U-turn allows just that one.

### Demand { #demand }

| column | meaning |
|---|---|
| `origin`, `destination` | node ids |
| `flow` | trips per hour (or per period, if the capacities are per period) |

`Demand` does not need the network: ids are looked up in `assign`.

### Traffic classes { #traffic-classes }

`TrafficClass(demand, *, pce=1, extra_link_cost=None, allowed_links=None, name=None)`. The arguments are in the
[table in the guide](python.md#traffic-classes). `extra_link_cost`, `allowed_links`, `link_preload` and
`turn_preload` accept a Series or dict keyed by link id (turns by `(from_link, to_link)`, as a dict or a Series
with a two-level index), or an array in link order.

## :material-file-import-outline: File formats { #file-formats }

### From a TNTP file { #from-a-tntp-file }

```python
tntp_net = pytraf.Network.from_tntp("data/tntp/SiouxFalls/SiouxFalls_net.tntp")
tntp_demand = pytraf.Demand.from_tntp(
    "data/tntp/SiouxFalls/SiouxFalls_trips.tntp")
tntp_net, tntp_demand
```

```text
(Network(nodes=24, links=76, turns=178), Demand(rows=528, total=360600.0))
```

Node ids are the numbers in the file minus 1, for the network and the trips alike, so they start at 0. Links
are numbered by their row in the file, and centroids are marked automatically.

### Test networks: fetch_tntp { #fetch-tntp }

`pytraf.fetch_tntp(name)` downloads a test network from the
[Transportation Networks for Research](https://github.com/bstabler/TransportationNetworks) repository and
loads it. Nothing needs to be installed beyond PyTraf. Without a name it lists the networks:

```python
print(*pytraf.fetch_tntp(), sep="\n")
```

```text
Anaheim
Austin
BerlinCenter
BerlinFriedrichshain
BerlinMitteCenter
BerlinMittePrenzlauerbergFriedrichshainCenter
BerlinPrenzlauerbergCenter
BerlinTiergarten
Birmingham
Braess
ChicagoRegional
ChicagoSketch
EasternMassachusetts
Philadelphia
SiouxFalls
```

```python
sioux = pytraf.fetch_tntp("SiouxFalls")
sioux
```

```text
TntpData(name='SiouxFalls', network=Network(nodes=24, links=76, turns=178), demand=Demand(rows=528, total=360600.0), flows=76 links, nodes=24 nodes)
```

The result is a frozen object with these attributes:

| attribute | meaning |
|---|---|
| `name` | the name it was fetched by |
| `network`, `demand` | as from `Network.from_tntp` and `Demand.from_tntp`: node ids start at 0 |
| `flows` | the published link flows, in the order of `network.link_ids`, or `None` if the repository has none |
| `nodes` | node coordinates, a dict of arrays `node_id` (from 0, as in the network), `x` and `y`, or `None` |
| `path` | the folder that holds the files |

`flows` is matched to the links by their end nodes. The published cost column is not returned: it is the
travel time for Sioux Falls and Anaheim, but a generalised cost with toll and distance for the Chicago networks.
Those two networks also differ from a solve by up to a few percent of the largest flow, for the same reason.

```python
solved = sioux.network.assign(sioux.demand, gap=1e-8)
bool(abs(solved.links.flow - sioux.flows).max() < 0.1)
```

```text
True
```

The files are downloaded once and kept in `folder=` if you give one, else in the folder named by the environment
variable `PYTRAF_DATA`, else in the user cache folder (`$XDG_CACHE_HOME` or `~/.cache/pytraf/tntp` on Linux,
`~/Library/Caches/pytraf/tntp` on macOS, `%LOCALAPPDATA%\pytraf\tntp` on Windows). A download goes to a
temporary file first, so an interrupted one leaves nothing broken, and it waits `timeout` seconds (default 30)
for the server. Offline, the error says so. The files are pinned to one upstream commit, and each has a SHA-256
in PyTraf; a download that does not match is an error. The data is not part of the PyTraf package.

!!! warning "Terms of the data"

    The upstream data is **for academic research purposes only**, and you must **cite the source**: the
    repository above and, for the network you use, the source named in its README (in `sioux.path`). PyTraf only
    downloads the files. Their terms are the upstream's.

The names, with the size of the download (all files of a network):

| name | zones | nodes | links | download | published flows | note |
|---|---:|---:|---:|---:|:---:|---|
| `Anaheim` | 38 | 416 | 914 | 0.1 MB | yes | |
| `Austin` | 7,388 | 7,388 | 18,961 | 22.6 MB | | units are not documented upstream; converges slowly |
| `BerlinCenter` | 865 | 12,981 | 28,376 | 4.9 MB | | |
| `BerlinFriedrichshain` | 23 | 224 | 523 | 0.1 MB | | |
| `BerlinMitteCenter` | 36 | 398 | 871 | 0.1 MB | | |
| `BerlinMittePrenzlauerbergFriedrichshainCenter` | 98 | 975 | 2,184 | 0.5 MB | | |
| `BerlinPrenzlauerbergCenter` | 38 | 352 | 749 | 0.1 MB | | |
| `BerlinTiergarten` | 26 | 361 | 766 | 0.1 MB | | |
| `Birmingham` | 898 | 14,639 | 33,937 | 10.8 MB | | units are not documented upstream |
| `Braess` | 2 | 4 | 5 | under 0.1 MB | | the Braess paradox, 6 trips |
| `ChicagoRegional` | 1,790 | 12,982 | 39,018 | 70.5 MB | yes | published flows use a generalised cost |
| `ChicagoSketch` | 387 | 933 | 2,950 | 3.3 MB | yes | published flows use a generalised cost |
| `EasternMassachusetts` | 74 | 74 | 258 | 0.1 MB | | |
| `Philadelphia` | 1,525 | 13,389 | 40,003 | 28.9 MB | | |
| `SiouxFalls` | 24 | 24 | 76 | under 0.1 MB | yes | |

Only networks that load and solve with PyTraf are listed. Of the other folders in the repository, `Barcelona` and
`Winnipeg` have links with `power = 0`, which the delay function rejects (`b` is 0 there, so it would not matter);
`Munich` has no `<FIRST THRU NODE>`; `GoldCoast` has a trip total that does not match its header, per-lane
capacities and a lane count in the column for the link type; `Hessen-Asymmetric`, `Terrassa-Asymmetric` and
`Winnipeg-Asymmetric` need asymmetric cost functions (the last two also have trip totals that do not match);
`Sydney` ships its trips only as a zip file; `SymmetricaTestCase` is not in TNTP format.

`python data/tntp/fetch.py <Name>` downloads the same files into `data/tntp/<Name>/` of a checkout.

### From a GMNS dataset { #from-a-gmns-dataset }

<!-- norun -->
```python
net = pytraf.Network.from_gmns("path/to/gmns", length_unit="foot",
                              speed_unit="mph")
demand = pytraf.Demand.from_gmns("path/to/demand.csv",
                                 origin="orig_taz", destination="dest_taz",
                                 flow="total", skip_unknown_zones=True)
```

The directory needs `node.csv` and `link.csv`; `movement.csv` and `config.csv` are optional. Pass the
units when there is no `config.csv`.

Node and link ids are the strings in the files. An undirected link becomes two links that share a `link_id` in
the file, so the reverse copy is named `<link_id>:reverse`; it is an error if the file already uses that id.
`net.gmns_link_ids` has the id in the file for every link, and the link table has it as a `gmns_link_id`
column, so results still join to `link.csv`.

The demand keeps the zone ids and needs no network. `assign` splits a zone's trips equally over its nodes. A
zone without a node is an error there, unless the demand was read with `skip_unknown_zones=True`; those trips
are left out and their total is `result.unknown_zone_flow`.

## :material-tune: Solver options { #solver-options }

<!-- norun -->
```python
net.assign(classes, *, gap=1e-6, max_iter=200, order=Order.FIXED, seed=0,
           chunk_size=0, threads=None, link_preload=None, turn_preload=None,
           unreachable=Unreachable.ERROR, warm_start=None)
```

Everything after `classes` is keyword-only, so a stray positional number cannot be mistaken for another
option. `pytraf.assign(net, classes, ...)` is the same call.

| argument | meaning |
|---|---|
| `gap` | stop at this relative gap. `1e-4` is a rough answer, `1e-6` a good one. |
| `max_iter` | maximum number of iterations |
| `order` | an `Order`: `FIXED`, `SHUFFLE`, `ALTERNATE`, `LARGEST_GAP`, `LARGEST_DEMAND` or `SMALLEST_DEMAND`. `SHUFFLE` or `LARGEST_GAP` can be faster on large networks. |
| `seed` | seed for the orders that shuffle |
| `chunk_size`, `threads` | parallelism; the defaults use all cores |
| `link_preload`, `turn_preload` | fixed background volume in car units (see [background traffic](use-cases.md#background-traffic)) |
| `unreachable` | an `Unreachable`: `ERROR` (default) or `SKIP`; see [below](#unreachable-demand) |
| `warm_start` | start from an earlier result; see [below](#starting-from-an-earlier-result) |

`order` and `unreachable` are string enums: `pytraf.Order.SHUFFLE` and `"shuffle"` are the same, and a misspelt
value raises a `ValueError` that lists the valid ones.

### Demand that cannot be routed { #unreachable-demand }

By default a trip between nodes that no allowed path joins is an error, and the message names the pairs (the
first five, with the count and the trips they carry). On networks that change (closures, class restrictions)
this can be expected; pass `unreachable="skip"` to leave those trips out and assign the rest:

```python
# no link leaves "work", so the trips back from work to home cannot be routed
both_ways = pytraf.Demand.from_table({
    "origin": ["home", "work"], "destination": ["work", "home"], "flow": [3000.0, 100.0]})
result = net.assign(both_ways, unreachable="skip")
print(result.unrouted.flow)          # trips left out, over all classes
print(result.unrouted.by_class[0])   # ... and per class (by name or position)
print(result.unrouted.to_pandas())   # DataFrame: origin, destination, flow
print(result.unrouted.arrays())      # the same as numpy arrays, with node positions
```

```text
100.0
100.0
  origin destination   flow
0   work        home 100.00
{'class_index': array([0]), 'origin': array([3]), 'destination': array([1]), 'flow': array([100.])}
```

`unrouted.to_pandas()` has a `class` column when there are several classes. Nothing else changes: link flows, paths and the gap cover only the routed demand. A node that the network
does not have is not unreachable but unknown, and is an error either way. A worked example, with the node kept
in a `nodes` table, is [close a road](use-cases.md#close-a-road).

### Starting from an earlier result { #starting-from-an-earlier-result }

When you solve many variations of one problem, start each from a result you already have:

```python
base = net.assign(demand)
busier = pytraf.Demand.from_table(trips.assign(flow=3300.0))
more = net.assign(busier, warm_start=base)
more.converged
```

```text
True
```

Demand, classes, tolls, allowed links, turn bans and capacities may all differ. Classes are matched by name, or by
position if they have none. Paths that can no longer be driven are dropped, and their trips start on the cheapest
path around the closure.

Links of the two networks are matched by id, so removing, adding or reordering links needs nothing more. Close
the shortcut and start from the result above:

```python
closed = pytraf.Network.from_tables(links[links["link_id"] != "shortcut"])
warm = closed.assign(demand, warm_start=base)
warm.diagnostics.warm_start      # kept_paths and reassigned_flow
```

```text
WarmStartInfo(kept_paths=2, reassigned_flow=508.33486263880536)
```

The same demand serves both networks. This needs a `link_id` column on both. If either network uses row
numbers, their links must have the same ends (the same node ids) in the same order; otherwise `assign` raises
a `ValueError` that asks for a `link_id` column, because a removed row would shift every id after it.

The result meets the same `gap` as without a warm start. It usually gets there in fewer sweeps after a small
change, but [not always](../benchmarks.md#warm-starts). To compare scenarios link by link, use a tight gap such as
`1e-6`: at a loose one, the flows still show where each run started. A scenario loop is in
[compare many scenarios](use-cases.md#many-scenarios).

## :material-alert-circle-outline: Errors { #errors }

Bad input raises `ValueError` with the reason, such as a missing column or an unreachable destination.
The checks:

- a missing column, a duplicate `link_id` or non-integer, NaN or missing ids;
- a node id in the demand that the network does not have, also with `unreachable="skip"`. The message names the
  first few ids and says so if they would match as the other type (`1` against `"1"`);
- an unknown link id in `allowed_links`, `extra_link_cost`, `link_preload` or a turns table;
- a column whose length is not the number of rows, or a single value in an id column;
- a turn dict that mixes pairs and column names, or a value that is not `BANNED`, a number or a `Delay`;
- two classes with the same name;
- a trip between nodes that no allowed path joins, unless `unreachable="skip"`;
- a `warm_start` whose links cannot be matched, or that shares no class with the new assignment;
- a misspelt `order` or `unreachable`, which lists the valid values.

```python
net.assign(demand, order="shufle")
```

```text
ValueError: unknown order 'shufle': use one of 'fixed', 'shuffle', 'alternate', 'largest_gap', 'largest_demand', 'smallest_demand'
```

An unknown class name raises `KeyError` and a position out of range `IndexError`.

## :material-speedometer: Performance { #performance }

The ids of the demand and the classes are looked up in the network on every call. On Chicago Regional (2.3
million trips, 12,982 nodes) that takes about 0.04 s with integer ids and 0.05 s with strings, against a solve of
about a minute; building the demand, which sorts its ids once, takes 0.3 s and 1 s. The solve releases the GIL,
so assignments can run in threads, and the result does not depend on the number of threads.

The numpy arrays (`result.links.flow`, `paths.arrays()`) are faster than the tables for large models. For the
run times on the standard networks, see the [benchmarks](../benchmarks.md).
