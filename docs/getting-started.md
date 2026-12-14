# Getting started

## Install

PyTraf needs Python 3.9 or newer and has prebuilt wheels for Linux, macOS and Windows:

```sh
pip install pytraf
pip install pandas        # optional: for DataFrames and tables
```

The same wheels are attached to each [release](https://github.com/harisbal/pytraf/releases/latest).

### Build from source

You need [Rust](https://rustup.rs), Python 3.9 or newer, and [maturin](https://www.maturin.rs):

```sh
git clone https://github.com/harisbal/pytraf pytraf && cd pytraf
uv venv .venv && source .venv/bin/activate        # or: python -m venv .venv
uv pip install numpy pandas maturin
maturin develop --release    # compile and install `pytraf`
```

To install into another environment without Rust there, build a wheel once and install it there:

```sh
maturin build --release --out dist   # writes a wheel to dist/
pip install dist/pytraf-{{ version }}-cp39-abi3-*.whl
```

The wheel targets the stable Python ABI (`abi3`), so a single wheel works on Python 3.9 and newer. It is
specific to the operating system and CPU it was built on.

## A small example

3,000 drivers travel from **Home** to **Work** in one hour. They can take the ring road, cut through the
town centre, or start through the centre and use a short link onto the ring road.

![The Home to Work example network: five links between home, ring, centre and work](assets/network-wide-light.svg#only-light){ .fig-wide }
![The Home to Work example network: five links between home, ring, centre and work](assets/network-wide-dark.svg#only-dark){ .fig-wide }
![The Home to Work example network: five links between home, ring, centre and work](assets/network-narrow-light.svg#only-light){ .fig-narrow }
![The Home to Work example network: five links between home, ring, centre and work](assets/network-narrow-dark.svg#only-dark){ .fig-narrow }

Describe the roads in one table and the trips in another. Each road has a `link_id` and joins two
nodes. Ids can be integers or strings, in any order; here they are names.

```python
import pandas as pd
import pytraf

# print numbers with thousands separators
pd.options.display.float_format = "{:,.2f}".format

links = pd.DataFrame({
    "link_id":        ["ring-1", "ring-2", "centre-1", "centre-2", "shortcut"],
    "from_node":      ["home", "ring", "home", "centre", "centre"],
    "to_node":        ["ring", "work", "centre", "work", "ring"],
    "free_flow_time": [6.0, 6.0, 4.0, 4.0, 1.0],   # minutes on an empty road
    "capacity":       [2000, 2000, 1500, 800, 1000],   # vehicles per hour
})
trips = pd.DataFrame({"origin": ["home"], "destination": ["work"],
                      "flow": [3000.0]})

net = pytraf.Network.from_tables(links)
demand = pytraf.Demand.from_table(trips)

result = net.assign(demand)
print(result)
```

```text
AssignResult(converged=True, iterations=13, relative_gap=2.071e-07, classes=1)
```

The demand does not need the network. It keeps the ids you gave it, and `assign` looks them up, so the
same demand works on every variant of the network. An origin or destination that the network does not
have is an error that names it.

## Reading the result

`result.links.to_pandas()` gives the result per link as a pandas DataFrame, indexed by `link_id`:

```python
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

`flow` counts vehicles, `volume` counts them in car units (the same here, with only cars) plus any
preload, `voc` is volume over capacity and `time` is the travel time in minutes.

PyTraf keeps the routes themselves, so you can also see who goes where:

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

The centre is the shortest route when the roads are empty, but its second link has little capacity, so
traffic spreads until all three routes take 12.67 minutes. This is the **user equilibrium** of
Wardrop's first principle: every route in use has the same travel time, and no driver can arrive
sooner by switching to another.

The same results are available as numpy arrays (`result.links.flow`, `result.links.time`, ...), which
are faster for large networks. Arrays are positional: they follow the order of `net.link_ids`, so
`result.links.flow[2]` belongs to `net.link_ids[2]`, which is `"centre-1"`. Only the tables carry ids.
`print(result.summary())` gives a short account of the run.

## Larger networks

Real networks come from files or larger tables, and the call stays the same. `fetch_tntp` downloads a test
network from the public [Transportation Networks](https://github.com/bstabler/TransportationNetworks) repository
the first time and keeps it, so this runs right after `pip install`:

```python
sioux = pytraf.fetch_tntp("SiouxFalls")
result = sioux.network.assign(sioux.demand)
result.converged, result.iterations
```

```text
(True, 56)
```

`fetch_tntp()` lists the other networks, from Braess to Chicago Regional. The data is for academic research only
and you must cite its source; see [test networks](guide/inputs-and-options.md#fetch-tntp). `sioux.flows` has
the published equilibrium flows to compare with, and TNTP node numbers are shifted to start at 0 (the file's
node 1 is node 0). To read your own TNTP files use `Network.from_tntp` and `Demand.from_tntp`. GMNS datasets work
too; see the [inputs and options](guide/inputs-and-options.md#from-a-gmns-dataset).

## Next steps

The [Python guide](guide/python.md) continues this example: networks, demand, turns, traffic classes and results.
The [use cases](guide/use-cases.md) close a road, compare scenarios, add tolls and background traffic, and analyse
who uses a link.
