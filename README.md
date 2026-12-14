# PyTraf

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/harisbal/pytraf/main/docs/assets/logo-caps-dark.svg">
  <img src="https://raw.githubusercontent.com/harisbal/pytraf/main/docs/assets/logo-caps-light.svg" alt="PyTraf logo" width="420">
</picture>

[![Release](https://img.shields.io/github/v/release/harisbal/pytraf)](https://github.com/harisbal/pytraf/releases)
[![Docs](https://img.shields.io/badge/docs-harisbal.github.io%2Fpytraf-blue)](https://harisbal.github.io/pytraf/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/harisbal/pytraf/blob/main/LICENSE)

Path-based traffic assignment with turn delays and multiple vehicle classes.

**Documentation: <https://harisbal.github.io/pytraf/>**

PyTraf does one thing: traffic assignment. We built it because we wanted a library that installs with a single command, takes a few lines to use, and keeps the paths behind the flows as well as the link volumes.

It reads [TNTP](https://harisbal.github.io/pytraf/guide/inputs-and-options/#from-a-tntp-file) and [GMNS](https://harisbal.github.io/pytraf/guide/inputs-and-options/#from-a-gmns-dataset) networks or your own tables, and returns link flows, travel times and the routes people take. Demand modelling, network editing and mapping are left to the tools that already do them well.

It computes **static user-equilibrium** flows (Wardrop's first principle), solving the problem in path
space with gradient projection.

What it offers:

- **Running in minutes**: one `pip install`, no compiler. Wheels for Linux, macOS and Windows.
- **Keeps the paths**: every result includes the route flows, so select-link analysis is a table filter.
- **Turns that count**: bans, fixed penalties, and delays that grow with the turn's own traffic.
- **Several kinds of traffic**: cars, trucks, tolls by value of time, and links closed to some classes.
- **Interoperable**: reads TNTP, GMNS, pandas and NumPy. Results keep your own ids, so they fit straight into your workflow.
- **Fast, and checked**: a multi-threaded Rust core, tested against published solutions of the standard networks.

## Install

```sh
pip install pytraf
pip install pandas        # optional: for the DataFrame inputs and tables
```

Wheels for Linux, macOS and Windows need Python 3.9 or newer and nothing else. To build from source you need
Rust ([rustup](https://rustup.rs)) and [maturin](https://www.maturin.rs):

```sh
uv venv .venv && source .venv/bin/activate        # or python -m venv
uv pip install numpy pandas pytest maturin
maturin develop --release                          # builds and installs `pytraf`
pytest                                             # optional: run the Python tests
```

## Python quick start

```python
import pytraf

sioux = pytraf.fetch_tntp("SiouxFalls")   # downloaded once, then cached
net, demand = sioux.network, sioux.demand

result = net.assign(demand, gap=1e-6)
result.converged, result.iterations, result.relative_gap
result.links.flow         # numpy array, in the order of net.link_ids
result.diagnostics.objective   # Beckmann objective (single class, PCE 1)
result.links.to_pandas()  # DataFrame: flow, volume/capacity, time per link
result.paths.to_pandas()  # DataFrame: every path, with flow and time
print(result.summary())   # a short account of the run
```

The test networks come from [TransportationNetworks](https://github.com/bstabler/TransportationNetworks). Their
data is for academic research purposes only, and you must cite the source.
`pytraf.fetch_tntp()` lists them; the data is not shipped with the package.

From your own tables (DataFrames or dicts of arrays). Links and nodes keep your ids, integers or strings:

```python
net = pytraf.Network.from_tables(links_df, turns_df, nodes=nodes_df)   # columns: docs/guide/inputs-and-options.md
demand = pytraf.Demand.from_table(trips_df)                            # origin, destination: your node ids
result = net.assign(demand, gap=1e-6)
```

A few turns can be a dict, keyed by the two link ids:

```python
turns = {("centre-1", "shortcut"): pytraf.BANNED,        # not allowed
         ("ring-1", "ring-2"): 0.5,                      # minutes of penalty
         ("centre-1", "centre-2"): pytraf.Delay(free_flow=0.2, capacity=900)}
net = pytraf.Network.from_tables(links_df, turns)
```

Several classes:

```python
cars   = pytraf.TrafficClass(car_demand)
trucks = pytraf.TrafficClass(truck_demand, pce=2.5, name="trucks",
                             extra_link_cost={"toll-road": 4.0},        # keyed by link id, same units as time
                             allowed_links={"city-centre": False})      # links left out stay allowed
result = net.assign([cars, trucks], gap=1e-6)
result.links.by_class["trucks"]   # vehicles of one class, by name or position
result.links.volume              # PCE-weighted volume (preload included) that drives travel times
```

A worked example is in [Getting started](https://harisbal.github.io/pytraf/getting-started/); the
[Python guide](https://harisbal.github.io/pytraf/guide/python/) and the
[use cases](https://harisbal.github.io/pytraf/guide/use-cases/) go further, and every table column is in
[inputs and options](https://harisbal.github.io/pytraf/guide/inputs-and-options/).

## Rust quick start

```rust
use pytraf_core::*;
use pytraf_io::tntp::{read_net, read_trips};

let net = read_net("data/tntp/SiouxFalls/SiouxFalls_net.tntp")?;
let trips = read_trips("data/tntp/SiouxFalls/SiouxFalls_trips.tntp")?;
let demand = OdDemand::from_triples(
    net.network.num_nodes(), &trips.origins, &trips.destinations, &trips.flows)?;
let turns = TurnTable::build(&net.network, &net.is_endpoint, &[], TurnOptions::default())?;
let vdf = Bpr::new(net.free_flow_time, net.capacity, net.b, net.power)?;

let result = gradient_projection(&net.network, &turns, &vdf, &demand,
                                 GradientProjectionOptions::default())?;
println!("{} sweeps, gap {:.2e}", result.iterations, result.relative_gap);
```

`gradient_projection_multiclass` takes a slice of `ClassSpec`s and a turn delay function.
The core crate does no file IO: it takes typed arrays, so Rust and Python users call the same code.

## Does it get the right answer?

It reproduces the published solutions of the standard benchmark networks (Sioux Falls, Anaheim) and is
checked against independent models; see [docs/benchmarks.md](https://harisbal.github.io/pytraf/benchmarks/).

## Layout

```
crates/core     algorithms, no IO: network, turns, shortest paths, solvers, path store
crates/io       TNTP reader (and the benchmark example)
crates/python   PyO3 bindings (the `pytraf._pytraf` extension)
python/pytraf     Python package: network, demand and result classes, id handling and type stubs
python/tests    pytest suite
data/tntp       benchmark networks from github.com/bstabler/TransportationNetworks
docs            the documentation site source (MkDocs): guides, concepts, design, benchmarks
```

## Documentation

The full documentation is a MkDocs site built from `docs/`:

```sh
uv pip install -e ".[docs]"
mkdocs serve                 # live preview at http://127.0.0.1:8000
mkdocs build --strict        # static site in site/
cargo doc --workspace --no-deps --open     # Rust API reference
```

## Limitations

PyTraf solves the static problem: no queue spillback, and delays depend only on a link's or turn's own
traffic. See [the roadmap](https://harisbal.github.io/pytraf/design/roadmap/).

## Next steps

Planned extensions, roughly in order:

- **Larger networks**: lower path memory and faster flow updates, for models with several thousand zones.
- **OpenStreetMap networks**, converted to GMNS or flat tables in the Python layer.
- **Link-direction optimisation**, built on the assignment engine.
- **Interacting junction models** for signalised and priority junctions.

**Stochastic user equilibrium** is deliberately deferred: PyTraf keeps the deterministic equilibrium for
now. When it is added, path-based logit SUE fits the existing solver best. The full list, with the
current limitations, is in the [roadmap](https://harisbal.github.io/pytraf/design/roadmap/).

## Contributing

Bug reports, questions and pull requests are welcome. See the
[contributing guide](https://harisbal.github.io/pytraf/contributing/).

## Citing PyTraf

If you use PyTraf in your research, please cite it as below (GitHub's "Cite this repository" button gives
the same from [`CITATION.cff`](https://github.com/harisbal/pytraf/blob/main/CITATION.cff)):

> Ballis, H. (2026). *PyTraf: Path-based static traffic assignment* (Version 0.4.0)
> [Computer software]. https://github.com/harisbal/pytraf

```bibtex
@software{ballis_pytraf_2026,
  author  = {Ballis, Haris},
  title   = {{PyTraf}: Path-based static traffic assignment},
  year    = {2026},
  version = {0.4.0},
  url     = {https://github.com/harisbal/pytraf}
}
```

## License

MIT. The benchmark networks in `data/tntp` come from
[TransportationNetworks](https://github.com/bstabler/TransportationNetworks) and keep their own terms:
they are for academic research purposes only, and you must cite the source. `pytraf.fetch_tntp` downloads them on demand.
