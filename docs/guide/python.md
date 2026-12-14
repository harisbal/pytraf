# Python guide

This guide builds one small model, the Home → Work network from [Getting started](../getting-started.md), and
adds one idea per section. Each section can be read on its own, and every code block runs in order on this page.

<ol class="steps" markdown>
<li markdown>
<span class="step-icon">:material-table:</span>
<span class="step-body">**[Describe](#networks)**<br>Links and trips as tables, with your own ids.</span>
</li>
<li markdown>
<span class="step-icon">:material-vector-polyline:</span>
<span class="step-body">**[Build](#demand)**<br>`Network.from_tables`<br>`Demand.from_table`</span>
</li>
<li markdown>
<span class="step-icon">:material-play-circle-outline:</span>
<span class="step-body">**[Assign](#running)**<br>`net.assign(demand)`</span>
</li>
<li markdown>
<span class="step-icon">:material-table-search:</span>
<span class="step-body">**[Read](#results)**<br>`result.links`<br>`result.paths`</span>
</li>
</ol>

To give some trips their own vehicle size, costs or permitted links, wrap their demand in a `TrafficClass`
before the assignment; see [Traffic classes](#traffic-classes).

Worked scenarios (closing a road, tolls, several time periods) are on the [Use cases](use-cases.md) page. The column
tables, file formats and all solver options are in [Inputs and options](inputs-and-options.md).

## :material-vector-polyline: Networks { #networks }

A network is a table of **links**: one row per directed road, from one node to another.

```python
import pandas as pd
import pytraf

# print numbers with thousands separators
pd.options.display.float_format = "{:,.2f}".format

links = pd.DataFrame({
    "link_id":        ["ring-1", "ring-2", "centre-1", "centre-2", "shortcut"],
    "from_node":      ["home", "ring", "home", "centre", "centre"],
    "to_node":        ["ring", "work", "centre", "work", "ring"],
    "free_flow_time": [6.0, 6.0, 4.0, 4.0, 1.0],     # minutes on an empty road
    "capacity":       [2000, 2000, 1500, 800, 1000],  # vehicles per hour
})
net = pytraf.Network.from_tables(links)
net
```

```text
Network(nodes=4, links=5, turns=4)
```

![The Home to Work example network: five links between home, ring, centre and work](../assets/network-wide-light.svg#only-light){ .fig-wide }
![The Home to Work example network: five links between home, ring, centre and work](../assets/network-wide-dark.svg#only-dark){ .fig-wide }
![The Home to Work example network: five links between home, ring, centre and work](../assets/network-narrow-light.svg#only-light){ .fig-narrow }
![The Home to Work example network: five links between home, ring, centre and work](../assets/network-narrow-dark.svg#only-dark){ .fig-narrow }

A link gets slower as it fills up. The travel time at a volume is
`free_flow_time * (1 + b * (volume / capacity) ** power)`, with `b=0.15` and `power=4` unless the table has
columns of those names.

??? info "Network objects are immutable"

    `Network`, `Demand` and `TrafficClass` cannot be changed after they are built. To try a variation, build a
    new network from a changed table. There is no other way to build them than `from_tables`, `from_table`,
    `from_tntp` and `from_gmns`. `Network.from_tables` also accepts dicts of arrays instead of DataFrames.

### Ids { #ids }

Links and nodes are known by your ids everywhere in the API, in the tables you pass and in the results.

- **Links** take their id from the `link_id` column, which must be unique. Without the column, the ids are the
  row numbers.
- **Nodes** are whatever `from_node` and `to_node` contain. Integers do not have to start at 0 or be contiguous.
- **Ids are integers or strings** and are compared as given. `1` and `"1"` are different ids.

```python
print(net.link_ids)
print(net.node_ids)
```

```text
['ring-1' 'ring-2' 'centre-1' 'centre-2' 'shortcut']
['centre' 'home' 'ring' 'work']
```

`net.link_ids` and `net.node_ids` are always numpy arrays. The numpy arrays of a result follow the order of
`net.link_ids`; see [Results](#results).

??? note "More about ids"

    - **Any id column may be a pandas index level of that name**, such as a `link_id` index or the result of a
      `groupby(['origin', 'destination']).sum()`. If the column and the level both exist, they must hold the
      same ids.
    - A column that mixes integers and strings keeps both. The error for an unknown id names the first few and
      says so if they would match as the other type.
    - Floats that hold NaN or other non-integers, and missing values, are not ids and raise a `ValueError`.
    - A node the network does not have is an error, also with `unreachable="skip"`, since it is usually a typo.
      A node that lost all its links is still known if it is in the `nodes` table (below).

### Nodes and centroids { #nodes-and-centroids }

A **zone** is a node: the `origin` and `destination` of a trip are node ids. Most models need nothing more.

The optional `nodes` table, with a `node_id` column, lists the nodes explicitly. Use it for:

- a node without links, for example after a closure, so trips to it are *unreachable* rather than *unknown*
  (see [close a road](use-cases.md#close-a-road));
- a node order of your own;
- an `is_centroid` column that marks zone centroids. Routes can then start and end at a centroid but never pass
  through it.

If given, `nodes` must contain every node the links use. Without it, the nodes are the ids the links use, in
sorted order (integers first).

```python
nodes = pd.DataFrame({"node_id": ["home", "ring", "centre", "work"],
                      "is_centroid": [True, False, False, True]})
pytraf.Network.from_tables(links, nodes=nodes).is_centroid
```

```text
array([ True, False, False,  True])
```

## :material-account-multiple-outline: Demand { #demand }

Demand is a table of trips per hour from an origin node to a destination node.

=== "DataFrame"

    ```python
    trips = pd.DataFrame({"origin": ["home"], "destination": ["work"],
                          "flow": [3000.0]})
    demand = pytraf.Demand.from_table(trips)
    demand
    ```

    ```text
    Demand(rows=1, total=3000.0)
    ```

=== "Dict of arrays"

    ```python
    import numpy as np

    same = pytraf.Demand.from_table({"origin": np.array(["home"]),
                                     "destination": np.array(["work"]),
                                     "flow": np.array([3000.0])})
    same
    ```

    ```text
    Demand(rows=1, total=3000.0)
    ```

The demand does not need the network. It keeps the ids you gave it, and `assign` looks them up, so one demand
works on every variant of a network. Trips with `origin == destination` are skipped.

An origin or destination that the network does not have is an error that names it:

```python
typo = pytraf.Demand.from_table({"origin": ["hom"], "destination": ["work"],
                                 "flow": [1.0]})
net.assign(typo)
```

```text
ValueError: demand: 1 node id(s) not in the network: 'hom'
```

Run it once to see the starting point, the flow on every link:

```python
result = net.assign(demand)
result.links.to_pandas()["flow"]
```

```text
link_id
ring-1     1,244.73
ring-2     1,753.07
centre-1   1,755.27
centre-2   1,246.93
shortcut     508.33
Name: flow, dtype: float64
```

## :material-sign-direction-minus: Turns { #turns }

A **turn** is a move from one link, through a node, onto another link. It is written as the pair of
links: `centre-1` → `shortcut` is the turn at node `centre` from `centre-1` onto `shortcut`.

![A turn has a from link, a node and a to link. At centre, the turn from centre-1 onto centre-2 is allowed and the turn from centre-1 onto shortcut is banned.](../assets/turn-wide-light.svg#only-light){ .fig-wide }
![A turn has a from link, a node and a to link. At centre, the turn from centre-1 onto centre-2 is allowed and the turn from centre-1 onto shortcut is banned.](../assets/turn-wide-dark.svg#only-dark){ .fig-wide }
![A turn has a from link, a node and a to link. At centre, the turn from centre-1 onto centre-2 is allowed and the turn from centre-1 onto shortcut is banned.](../assets/turn-narrow-light.svg#only-light){ .fig-narrow }
![A turn has a from link, a node and a to link. At centre, the turn from centre-1 onto centre-2 is allowed and the turn from centre-1 onto shortcut is banned.](../assets/turn-narrow-dark.svg#only-dark){ .fig-narrow }

Every pair of links that meet at a node is a turn, allowed at no cost unless you say otherwise. U-turns are
banned. `net.turn_links()` lists them as two arrays, the from link and the to link of each turn:

```python
from_link, to_link = net.turn_links()
pd.DataFrame({"from_link": from_link, "to_link": to_link})
```

```text
  from_link   to_link
0    ring-1    ring-2
1  centre-1  centre-2
2  centre-1  shortcut
3  shortcut    ring-2
```

Turn 2, `centre-1` → `shortcut`, is the turn in the figure.

### Ban a turn { #ban-a-turn }

Give `turns` as a dict. The key is the pair of links, and the value says what happens on that turn. Ban the turn
from `centre-1` onto `shortcut`:

```python
turns = {("centre-1", "shortcut"): pytraf.BANNED}
banned = pytraf.Network.from_tables(links, turns).assign(demand)
pd.DataFrame({"before": result.links.to_pandas()["flow"],
              "banned": banned.links.to_pandas()["flow"]})
```

```text
           before   banned
link_id
ring-1   1,244.73 1,674.69
ring-2   1,753.07 1,674.69
centre-1 1,755.27 1,325.31
centre-2 1,246.93 1,325.31
shortcut   508.33     0.00
```

The 508 drivers who used the shortcut have moved to the other two routes, and the shortcut is empty.

### Penalties and delays { #turn-penalties }

A ban is the simplest case. A turn can also cost time. A number is a fixed penalty in minutes, so a 1-minute
penalty makes the shortcut less attractive without closing it:

```python
turns = {("centre-1", "shortcut"): 1.0}
slow = pytraf.Network.from_tables(links, turns).assign(demand)
pd.DataFrame({"before": result.links.to_pandas()["flow"],
              "penalty": slow.links.to_pandas()["flow"]})
```

```text
           before  penalty
link_id
ring-1   1,244.73 1,639.33
ring-2   1,753.07 1,679.94
centre-1 1,755.27 1,360.67
centre-2 1,246.93 1,320.06
shortcut   508.33    40.61
```

A `pytraf.Delay` is a delay that grows with the turn's own traffic, like the delay of a link. Here the turn
from `centre-1` onto `centre-2` takes 0.2 minutes when empty and more as it fills up towards 900 vehicles
per hour. A `Delay` can carry a fixed `penalty` too. The three kinds can be mixed in one dict:

```python
turns = {
    ("centre-1", "shortcut"): pytraf.BANNED,
    ("ring-1", "ring-2"): 0.5,
    ("centre-1", "centre-2"): pytraf.Delay(free_flow=0.2, capacity=900),
}
mixed_turns = pytraf.Network.from_tables(links, turns).assign(demand)
mixed_turns.turns.to_pandas()[["from_link", "to_link", "flow", "time"]]
```

```text
     from_link   to_link     flow  time
turn
0       ring-1    ring-2 1,665.56  0.50
1     centre-1  centre-2 1,334.44  0.34
2     shortcut    ring-2     0.00  0.00
```

The turn is still in the table, with no flow. The ring turn costs its 0.5 minutes, and the delay of the centre turn
has grown from 0.2 to 0.34 minutes under 1,334 vehicles.

### Many turns { #many-turns }

For a larger network, give a table with one row per turn you want to change, such as a DataFrame built from
a survey or a junction file. The ban from above, as a table:

```python
turns = pd.DataFrame({"from_link": ["centre-1"], "to_link": ["shortcut"],
                      "banned": [True]})
table_form = pytraf.Network.from_tables(links, turns).assign(demand)
bool((table_form.links.flow == banned.links.flow).all())
```

```text
True
```

A column that has the same value in every row can be a single value: `"penalty": 0.5` gives every turn in the
table a half-minute penalty. The columns for turns, including the flow-dependent delay, are in
[Inputs and options](inputs-and-options.md#turns). `Network.from_tables(..., allow_u_turns=True)` allows
U-turns; a penalty on one U-turn allows just that one.

## :material-car-multiple: Traffic classes { #traffic-classes }

A **traffic class** is a group of trips that share three things:

- **vehicle size**, as a passenger-car equivalent (PCE): how many cars of road space one vehicle takes;
- **costs** of their own, added to the travel time of chosen links;
- **permitted links**: the links the group may use.

Trips in the same class are alike in all three. If two groups differ in any of them, make two classes. The
equilibrium then treats each class as choosing its best route given the traffic of all classes together.

| Example | What differs | Set with |
|---|---|---|
| Cars and trucks | trucks are bigger, and may be kept out of the centre | `pce`, `allowed_links` |
| Drivers who value time differently | a toll weighs more for one group | `extra_link_cost` |
| Residents and others | only residents may use a street | `allowed_links` |

Passing a `Demand` to `assign` is one class that has PCE 1, no extra costs and every link allowed. A
`TrafficClass` wraps a demand to change that:

| `TrafficClass` argument | meaning |
|---|---|
| `demand` | the class's trips |
| `pce` | car units per vehicle (default 1) |
| `extra_link_cost` | cost per link added for this class only, in minutes. Divide a toll by the value of time first. A Series or dict keyed by link id (links left out cost nothing extra), or an array in link order. |
| `allowed_links` | bool per link; `False` closes the link to this class. Keyed or in link order like `extra_link_cost`. |
| `name` | label in the results (default: the class's position); names must be unique |

Values per link can be given as a dict or a pandas Series keyed by link id. Links you leave out keep the default.
An unknown link id is an error that names it. A `Demand` and a `TrafficClass` hold ids, not positions, and they
are looked up in `assign`, so one demand or class can be used on several networks.

### Example: cars and trucks { #cars-and-trucks }

Add 200 trucks from home to work. Each takes the road space of 2.5 cars, and trucks may not drive through the
centre:

```python
truck_trips = pd.DataFrame({"origin": ["home"], "destination": ["work"],
                            "flow": [200.0]})
truck_demand = pytraf.Demand.from_table(truck_trips)

cars   = pytraf.TrafficClass(demand, name="cars")
no_centre = {"centre-1": False, "centre-2": False, "shortcut": False}
trucks = pytraf.TrafficClass(truck_demand, pce=2.5, name="trucks",
                             allowed_links=no_centre)
mixed = net.assign([cars, trucks])
columns = ["flow", "flow_cars", "flow_trucks", "volume", "voc", "time"]
mixed.links.to_pandas()[columns]
```

```text
             flow  flow_cars  flow_trucks   volume  voc  time
link_id
ring-1   1,346.14   1,146.14       200.00 1,646.14 0.82  6.41
ring-2   1,890.44   1,690.44       200.00 2,190.44 1.10  7.29
centre-1 1,853.86   1,853.86         0.00 1,853.86 1.24  5.40
centre-2 1,309.56   1,309.56         0.00 1,309.56 1.64  8.31
shortcut   544.30     544.30         0.00   544.30 0.54  1.01
```

Each truck counts as 2.5 cars in `volume`, so the trucks take up room on the ring road and some cars move to the
centre. `flow_trucks` is zero on every centre link, as required.

!!! tip "More examples"

    Tolls for two values of time and a residents-only street are on the [Use cases](use-cases.md) page.

## :material-play-circle-outline: Running an assignment { #running }

`assign` takes a demand, a class or a list of classes, and returns a result. Most runs need one option at most:

```python
result = net.assign(demand, gap=1e-4)
print(result)
```

```text
AssignResult(converged=True, iterations=7, relative_gap=6.061e-05, classes=1)
```

- **`gap`** is when to stop. The relative gap measures how far the flows are from equilibrium and is zero
  exactly there ([how it works](../concepts/how-it-works.md#convergence)). `1e-4` is a rough answer, `1e-6` (the
  default) a good one.
- **`max_iter`** (default 200) caps the number of iterations.
- **`result.converged`** says whether the gap was reached. If not, the result is still returned, with the
  flows of the last iteration, and `result.relative_gap` says how close they are:

```python
short = net.assign(demand, max_iter=3)
short.converged, round(short.relative_gap, 3)
```

```text
(False, 0.141)
```

The other options each have a use case. Everything after the classes is keyword-only.

| Option | Use it to | See |
|---|---|---|
| `link_preload`, `turn_preload` | add traffic that is not routed, such as buses | [Background traffic](use-cases.md#background-traffic) |
| `unreachable="skip"` | leave out trips that no allowed path serves | [Close a road](use-cases.md#close-a-road) |
| `warm_start` | start from an earlier result | [Many scenarios](use-cases.md#many-scenarios) |
| `order`, `chunk_size`, `threads`, `seed` | tune speed on large networks | [Inputs and options](inputs-and-options.md#solver-options) |

## :material-table-search: Results { #results }

`net.assign(...)` returns an `AssignResult`. It groups what it holds by what it describes:

| group | holds |
|---|---|
| `result.links`, `result.turns` | one value per link or per turn, as numpy arrays, and `to_pandas()` for a DataFrame |
| `result.paths` | `to_pandas(classes=None)`: a DataFrame per path (class, origin, destination, flow, time, links); `flow`, `time`, `origin`, `destination`, `links`, `link_offsets` and `class_index`: the same as flat numpy arrays over all classes, faster for large models; `arrays(classes=None)`: the same for one class or all |
| `result.unrouted` | demand left out by `unreachable="skip"`: `flow` (the total), `by_class`, `to_pandas()`, `arrays()` |
| `result.unknown_zone_flow` | trips left out because a GMNS zone has no node in the network |
| `result.diagnostics` | `sweep_gaps`, `times` per phase, and the Beckmann `objective` (NaN unless a single class has PCE 1) |
| `result.converged`, `iterations`, `relative_gap` | whether and how well it converged |

### Links { #links }

`result.links.to_pandas()` has one row per link, indexed by `link_id`:

```python
result = net.assign(demand)
result.links.to_pandas()
```

```text
         from_node to_node     flow   volume  voc  time
link_id
ring-1        home    ring 1,244.73 1,244.73 0.62  6.14
ring-2        ring    work 1,753.07 1,753.07 0.88  6.53
centre-1      home  centre 1,755.27 1,755.27 1.17  5.13
centre-2    centre    work 1,246.93 1,246.93 1.56  7.54
shortcut    centre    ring   508.33   508.33 0.51  1.01
```

`flow` counts vehicles, `volume` counts them in car units (the same here, with only cars), `voc` is volume over
capacity, and `time` is the travel time in minutes. `result.turns` has the same arrays for turns.

??? info "Every attribute of `result.links` and `result.turns`"

    | attribute | meaning |
    |---|---|
    | `flow` | vehicles of all classes, preload excluded |
    | `by_class` | vehicles per class; `by_class[0]` or `by_class["trucks"]` |
    | `volume` | all classes in car units (vehicles times PCE) plus the preload; this drives the delays |
    | `preload` | the fixed volume passed to `assign`, or `None` |
    | `time` | travel time at the final volumes |
    | `voc` | (links only) `volume` over capacity |

### Paths { #paths }

PyTraf keeps the routes themselves, so you can see who goes where:

```python
result.paths.to_pandas()
```

```text
     origin destination     flow  time                         links
path
0      home        work 1,246.93 12.67          (centre-1, centre-2)
1      home        work 1,244.73 12.67              (ring-1, ring-2)
2      home        work   508.33 12.67  (centre-1, shortcut, ring-2)
```

Every route in use has the same time: this is the user equilibrium. Each path's links are a tuple, so
[select-link analysis](use-cases.md#select-link) is a filter on this table.

For large models, the paths are also flat numpy arrays on `result.paths`, over all classes. Entry `i` of
`flow`, `time`, `origin`, `destination` and `class_index` belongs to path `i`, and the links of path `i` are
`links[link_offsets[i]:link_offsets[i + 1]]`:

```python
paths = result.paths
print(len(paths), paths.flow.round(), paths.class_index)
i = 2
start, stop = paths.link_offsets[i:i + 2]
print(net.link_ids[paths.links[start:stop]])
```

```text
3 [1247. 1245.  508.] [0 0 0]
['centre-1' 'shortcut' 'ring-2']
```

Like `result.links.flow`, they are positional (`links` and `origin` hold positions in `net.link_ids` and
`net.node_ids`), read-only and computed once. `paths.arrays()` returns the same arrays under the same names
and takes a class: `paths.arrays("trucks")`.

### Tables and arrays { #tables-and-arrays }

**Arrays are positional, tables carry ids.** An array is in the order of `net.link_ids` (for turns, of
`net.turn_links()`), and `net.link_ids` is the same for every result of the network. `net.link_nodes()` and
`net.turn_links()` return ids, not positions. The link and node numbers
inside `paths` and `paths.arrays()` are positions too, and `unrouted.arrays()` uses node positions. Translate them when
you need ids. This is the same flow as a bare array, in the order of `net.link_ids`, and the ids of one class's path:

```python
print(result.links.flow.round())
p = mixed.paths.arrays("trucks")
net.link_ids[p["links"]], net.node_ids[p["origin"]]
```

```text
[1245. 1753. 1755. 1247.  508.]
(array(['ring-1', 'ring-2'], dtype='<U8'), array(['home'], dtype='<U6'))
```

The tables (`to_pandas()`) hold ids: the link table is indexed by `link_id`, and origins, destinations and the
links of a path are ids. pandas is needed only there; everything else works without it. The arrays are
read-only; copy one to change it.

`print(result.summary())` gives a short account: convergence, trips per class, demand left out and the busiest
link.

```python
print(mixed.summary())
```

```text
converged after 14 sweeps, relative gap 2.436e-07
3,200.0 trips assigned in 2 classes
  cars    3,000.0
  trucks  200.0
busiest link: centre-2 (volume/capacity 1.64)
```

### Choosing a class { #selecting-a-class }

Everywhere a class is chosen, use its name or its position. Without a choice you get all classes:

```python
print(mixed.links.by_class["trucks"])        # or by_class[1]
print(mixed.paths.to_pandas("trucks"))       # only the trucks
print(mixed.paths.arrays("trucks")["flow"])  # to_pandas() and arrays() have all
                                             # classes without an argument
```

```text
[200. 200.   0.   0.   0.]
       class origin destination   flow  time             links
path
0     trucks   home        work 200.00 13.71  (ring-1, ring-2)
[200.]
```

An unknown name raises `KeyError` and a position out of range `IndexError`. Two classes with the same name
are an error.

## Next

<div class="grid cards" markdown>

-   :material-lightbulb-on-outline: **[Use cases](use-cases.md)**

    ---

    Closures, scenarios, tolls, background traffic and time periods, with output.

-   :material-book-open-variant: **[Inputs and options](inputs-and-options.md)**

    ---

    Every column, file format and solver option.

</div>
