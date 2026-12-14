# Use cases

Each use case starts from a question, shows the code and the real output, and ends with what to take from it.
They use the Home → Work network of the [Python guide](python.md), and every code block runs in order on this page.

<div class="grid cards features lead" markdown>

-   :material-road-variant:{ .feature-icon } **[Close a road](#close-a-road)**

    What if part of the network is closed, and some trips can no longer be made?

-   :material-chart-timeline-variant:{ .feature-icon } **[Compare many scenarios](#many-scenarios)**

    How does the pattern change as demand grows?

-   :material-magnify:{ .feature-icon } **[Select-link analysis](#select-link)**

    Who uses a given link?

-   :material-bus:{ .feature-icon } **[Background traffic](#background-traffic)**

    What do buses on fixed routes do to everyone else?

-   :material-cash:{ .feature-icon } **[Tolls with two values of time](#tolls)**

    Who avoids a toll?

-   :material-lock-outline:{ .feature-icon } **[Restricted access](#restricted-access)**

    What if a link is for residents only?

-   :material-clock-outline:{ .feature-icon } **[Several time periods](#time-periods)**

    Peak against off-peak.

</div>

The setup is the network of the guide, with a few trips to the centre added:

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
trips = pd.DataFrame({
    "origin": ["home", "home"], "destination": ["work", "centre"],
    "flow": [3000.0, 150.0]})
net = pytraf.Network.from_tables(links)
demand = pytraf.Demand.from_table(trips)
base = net.assign(demand)
print(base)


def home_to_work(flow):
    """A demand of `flow` trips from home to work."""
    return pytraf.Demand.from_table({"origin": ["home"], "destination": ["work"],
                                     "flow": [flow]})
```

```text
AssignResult(converged=True, iterations=11, relative_gap=2.811e-07, classes=1)
```

## :material-road-variant: Close a road { #close-a-road }

**What happens if the town centre is closed to traffic?**

Closing the centre removes `centre-1`, `centre-2` and `shortcut`. Drivers to work must use the ring road. The
150 trips that end in the centre can no longer be made.

Build the closed network from the same table, without those rows:

```python
open_links = links[~links["link_id"].isin(["centre-1", "centre-2", "shortcut"])]
closed = pytraf.Network.from_tables(open_links)
closed.assign(demand)
```

```text
ValueError: demand: 1 node id(s) not in the network: 'centre'
```

The network no longer has a node `centre`, so the demand names a node that does not exist. This is an error
even with `unreachable="skip"`, because an unknown id is usually a typo. Say that the node still exists with a
`nodes` table:

```python
nodes = pd.DataFrame({"node_id": ["home", "ring", "centre", "work"]})
closed = pytraf.Network.from_tables(open_links, nodes=nodes)
closed.assign(demand)
```

```text
ValueError: no allowed path serves 1 origin-destination pair(s) carrying 150 trips: 'home' -> 'centre' (class 0, 150 trips). Pass unreachable='skip' to leave them out and report them in result.unrouted.
```

Now the node is known, but no allowed path reaches it. By default that is an error that names the pairs (the
first five, with the count and the trips they carry). Pass `unreachable="skip"` to leave those trips out and
assign the rest. Passing the base result as `warm_start` starts from the flows you already have:

```python
result = closed.assign(demand, unreachable="skip", warm_start=base)
print(result.summary())
result.unrouted.to_pandas()
```

```text
converged after 1 sweeps, relative gap 0.000e+00
3,000.0 trips assigned in 1 class
150.0 trips left out: no allowed path (1 origin-destination pairs)
busiest link: ring-1 (volume/capacity 1.50)
  origin destination   flow
0   home      centre 150.00
```

The warm start reports what it kept:

```python
result.diagnostics.warm_start
```

```text
WarmStartInfo(kept_paths=1, reassigned_flow=1631.559239316216)
```

The paths over the centre cannot be driven any more and were dropped. The 1,631 trips that were on them
(`reassigned_flow`) start on the cheapest path around the closure. Here only the ring road is left, so the
start is already the answer.

![Flows before the closure: the three routes share the 3,000 trips, centre-2 is over capacity](../assets/flows-base-wide-light.svg#only-light){ .fig-wide }
![Flows before the closure: the three routes share the 3,000 trips, centre-2 is over capacity](../assets/flows-base-wide-dark.svg#only-dark){ .fig-wide }
![Flows before the closure: the three routes share the 3,000 trips, centre-2 is over capacity](../assets/flows-base-narrow-light.svg#only-light){ .fig-narrow }
![Flows before the closure: the three routes share the 3,000 trips, centre-2 is over capacity](../assets/flows-base-narrow-dark.svg#only-dark){ .fig-narrow }
![Flows with the centre closed: all 3,000 trips use the ring road, at 1.5 times its capacity](../assets/flows-closed-wide-light.svg#only-light){ .fig-wide }
![Flows with the centre closed: all 3,000 trips use the ring road, at 1.5 times its capacity](../assets/flows-closed-wide-dark.svg#only-dark){ .fig-wide }
![Flows with the centre closed: all 3,000 trips use the ring road, at 1.5 times its capacity](../assets/flows-closed-narrow-light.svg#only-light){ .fig-narrow }
![Flows with the centre closed: all 3,000 trips use the ring road, at 1.5 times its capacity](../assets/flows-closed-narrow-dark.svg#only-dark){ .fig-narrow }

Compare the links before and after:

```python
before = base.links.to_pandas()[["flow", "voc", "time"]]
after = result.links.to_pandas()[["flow", "voc", "time"]]
before.join(after, rsuffix="_closed")
```

```text
             flow  voc  time  flow_closed  voc_closed  time_closed
link_id
ring-1   1,368.44 0.68  6.20     3,000.00        1.50        10.56
ring-2   1,753.60 0.88  6.53     3,000.00        1.50        10.56
centre-1 1,781.56 1.19  5.19          NaN         NaN          NaN
centre-2 1,246.40 1.56  7.54          NaN         NaN          NaN
shortcut   385.16 0.39  1.00          NaN         NaN          NaN
```

The time of a trip is in the path table. A link's time is only part of it: the trip from home to work takes
both ring links.

```python
def trip_time(r):
    paths = r.paths.to_pandas()
    return float(paths[paths["destination"] == "work"]["time"].iloc[0])

print(f"before: {trip_time(base):.1f} min, closed: {trip_time(result):.1f} min")
```

```text
before: 12.7 min, closed: 21.1 min
```

!!! tip "Takeaway"

    - Build a closed network by dropping rows, and keep the ids of nodes that lose all their links in a `nodes`
      table. Then their trips are unreachable, not unknown.
    - `unreachable="skip"` assigns the rest and reports what it left out in `result.unrouted`: `flow` (the
      total), `by_class`, `to_pandas()` and `arrays()` (with node positions). Link flows, paths and the gap
      cover only the routed demand.
    - With the centre closed all 3,000 trips use the ring road, which runs at 1.5 times its capacity. The trip
      to work, ring-1 and ring-2 together, takes about 21.1 minutes where it took 12.7.
    - Warm starts match links by id. See [warm starts](inputs-and-options.md#starting-from-an-earlier-result) for
      the rules.

## :material-chart-timeline-variant: Compare many scenarios { #many-scenarios }

**How do the routes change as demand grows from 80% to 120%?**

Solve the scenarios in order and start each one from the one before. Use a tight `gap` such as `1e-6` when you
compare scenarios link by link: at a loose gap, the flows still show where each run started.

```python
rows = []
previous = None
for scale in [0.8, 0.9, 1.0, 1.1, 1.2]:
    scaled = pytraf.Demand.from_table(trips.assign(flow=trips["flow"] * scale))
    cold = net.assign(scaled)
    if previous is None:
        warm = cold
    else:
        warm = net.assign(scaled, warm_start=previous)
    previous = warm
    rows.append({"scale": scale, "shortcut": warm.links.flow[4],
                 "centre-2 voc": warm.links.voc[3],
                 "sweeps cold": cold.iterations,
                 "sweeps warm": warm.iterations})
pd.DataFrame(rows)
```

```text
   scale  shortcut  centre-2 voc  sweeps cold  sweeps warm
0   0.80    385.25          1.51           12           12
1   0.90    379.46          1.53           14            7
2   1.00    385.16          1.56           11            6
3   1.10    402.00          1.60           13            5
4   1.20    427.15          1.66           13            5
```

Both runs stop at the same gap. The first scenario has no earlier result, so its two runs are the same. The warm
runs need fewer sweeps in the other four, but a warm start does not always help: see the
[benchmarks](../benchmarks.md#warm-starts).

!!! tip "Takeaway"

    Demand, classes, tolls, allowed links, turn bans and capacities may all differ between the earlier result and
    the new run, as long as the links can be matched. Classes are matched by name, or by position if they have
    none.

## :material-magnify: Select-link analysis { #select-link }

**Which trips use the shortcut, and by which paths?**

`paths.to_pandas()` keeps each path's links as a tuple. `explode` turns it into one row per path and link, which
makes select-link analysis a filter:

```python
paths = base.paths.to_pandas().explode("links")
on_shortcut = paths[paths["links"] == "shortcut"]
on_shortcut.groupby(["origin", "destination"])["flow"].sum()
```

```text
origin  destination
home    work          385.16
Name: flow, dtype: float64
```

To see the whole routes, filter the paths themselves:

```python
all_paths = base.paths.to_pandas()
all_paths[all_paths["links"].apply(lambda route: "shortcut" in route)]
```

```text
     origin destination   flow  time                         links
path
2      home        work 385.16 12.73  (centre-1, shortcut, ring-2)
```

!!! tip "Takeaway"

    The path table is the select-link result. With several classes it has a `class` column, so group by
    `["class", "origin", "destination"]` to split the flow by class. No extra run is needed.

## :material-bus: Background traffic { #background-traffic }

**What do 100 buses an hour through the centre do to everyone else?**

Some traffic is not part of the demand you assign: buses on fixed routes, through traffic taken from another
model, or a known volume you want to hold constant. Pass it as a **preload**, in car units per link. A car unit
is one passenger car; a bus counts as 3 of them (its passenger-car equivalent, PCE). The preload is not routed,
but travel times respond to it, and it is part of `volume`. A Series or dict keyed by link id works; links you
leave out get no preload.

```python
buses = {"centre-1": 300.0, "centre-2": 300.0}        # 100 buses x 3 car units
loaded = net.assign(demand, link_preload=buses)
loaded.paths.to_pandas()
```

```text
     origin destination     flow  time                         links
path
0      home        work   980.62 13.31          (centre-1, centre-2)
1      home        work 1,606.13 13.31              (ring-1, ring-2)
2      home        work   413.25 13.31  (centre-1, shortcut, ring-2)
3      home      centre   150.00  5.37                   (centre-1,)
```

The links show the preload in `volume`, but not in `flow`:

```python
loaded.links.to_pandas()
```

```text
         from_node to_node     flow   volume  preload  voc  time
link_id
ring-1        home    ring 1,606.13 1,606.13     0.00 0.80  6.37
ring-2        ring    work 2,019.38 2,019.38     0.00 1.01  6.94
centre-1      home  centre 1,543.87 1,843.87   300.00 1.23  5.37
centre-2    centre    work   980.62 1,280.62   300.00 1.60  7.94
shortcut    centre    ring   413.25   413.25     0.00 0.41  1.00
```

`turn_preload` does the same for turns, keyed by `(from_link, to_link)`: a dict, or a Series with a two-level
index.

!!! tip "Takeaway"

    Cars leave the centre route and every trip takes longer than without buses. `flow` is the assigned
    vehicles, `preload` the fixed part, `volume` both in car units. `voc` is `volume / capacity`.

## :material-cash: Tolls with two values of time { #tolls }

**A toll of 1.50 on `centre-2`: who pays it, and who avoids it?**

Drivers weigh a toll against time, and they do it differently. Make one class per value of time. The model
works in minutes, so the extra cost of a link for a class is the toll divided by its value of time, converted to
minutes:

```python
toll = 1.50                                    # currency units
value_of_time = {"low": 6.0, "high": 18.0}     # currency units per hour
share = {"low": 2000.0, "high": 1000.0}        # trips per hour

def toll_classes(toll):
    classes = []
    for name in ["low", "high"]:
        minutes = toll / value_of_time[name] * 60
        extra = {"centre-2": minutes}
        classes.append(pytraf.TrafficClass(home_to_work(share[name]), name=name,
                                           extra_link_cost=extra))
    return classes

free = net.assign(toll_classes(0.0))
tolled = net.assign(toll_classes(toll))
cols = ["flow_low", "flow_high"]
compare = pd.concat({"no toll": free.links.to_pandas()[cols],
                     "toll": tolled.links.to_pandas()[cols]}, axis=1)
print(compare.to_string(float_format="{:,.0f}".format))
```

```text
          no toll               toll
         flow_low flow_high flow_low flow_high
link_id
ring-1        612       633      988       330
ring-2      1,120       633    2,000       423
centre-1    1,388       367    1,012       670
centre-2      880       367        0       577
shortcut      508         0    1,012        93
```

The toll is 15 minutes of extra cost for the `low` class and 5 for the `high` class. Flows are vehicles per
hour.

!!! tip "Takeaway"

    - `extra_link_cost` is added to the link's time for that class only, in the same unit as the travel time
      (minutes). Divide the toll by the value of time, then convert hours to minutes.
    - The class with the low value of time leaves the tolled link, and the high-value class takes the space.

## :material-lock-outline: Restricted access { #restricted-access }

**What if `centre-2` is for residents only?**

Residents and other drivers are two classes. Only the residents may use `centre-2`. `allowed_links` can be a
Series keyed by link id; links you leave out stay allowed:

```python
residents = pytraf.TrafficClass(home_to_work(300.0), name="residents")
others = pytraf.TrafficClass(home_to_work(2700.0), name="others",
                             allowed_links=pd.Series({"centre-2": False}))
restricted = net.assign([residents, others])
table = restricted.links.to_pandas()
table[["flow_residents", "flow_others", "voc", "time"]]
```

```text
          flow_residents  flow_others  voc  time
link_id
ring-1              0.00     1,397.18 0.70  6.21
ring-2              0.00     2,700.00 1.35  8.99
centre-1          300.00     1,302.82 1.07  4.78
centre-2          300.00         0.00 0.38  4.01
shortcut            0.00     1,302.82 1.30  1.43
```

The same applies to any group that is kept off some links, such as trucks (see the
[cars and trucks example](python.md#cars-and-trucks)).

!!! warning "A class without a path is an error"

    If a restriction leaves a class with no allowed path between some origin and destination, `assign` raises an
    error that names the pairs. Use `unreachable="skip"` to leave those trips out, as in
    [close a road](#close-a-road).

## :material-clock-outline: Several time periods { #time-periods }

**How loaded is the network in the peak, compared with the rest of the day?**

Call `assign` once per period with that period's demand, and scale the capacities to the period's length.
Capacity is in vehicles per hour, so a 3-hour period has three times the capacity per period, and the trips are
the trips of the whole period:

```python
periods = {"AM peak": (3, 7200.0), "inter-peak": (6, 6000.0),
           "evening": (4, 2400.0)}
# name: (hours, trips in the period)

rows = []
for name, (hours, total) in periods.items():
    period_links = links.assign(capacity=links["capacity"] * hours)
    period_net = pytraf.Network.from_tables(period_links)
    r = period_net.assign(home_to_work(total))
    rows.append({"period": name, "trips per hour": total / hours,
                 "max voc": r.links.voc.max(),
                 "work trip, min": r.paths.to_pandas()["time"].iloc[0]})
pd.DataFrame(rows).set_index("period")
```

```text
            trips per hour  max voc  work trip, min
period
AM peak           2,400.00     1.51           12.13
inter-peak        1,000.00     1.25            9.58
evening             600.00     0.75            8.21
```

!!! tip "Takeaway"

    A period is just another assignment. Free-flow times stay in minutes. If the periods do not depend on each
    other, the runs can use threads: the solve releases the GIL, and the result does not depend on the number of
    threads.
