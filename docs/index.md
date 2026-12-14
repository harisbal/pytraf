# PyTraf

<img src="assets/logo-caps-light.svg#only-light" alt="PyTraf logo" width="420">
<img src="assets/logo-caps-dark.svg#only-dark" alt="PyTraf logo" width="420">

**Path-based traffic assignment with turn delays and multiple vehicle classes.**

Version {{ version }} · [Release notes](https://github.com/harisbal/pytraf/releases) · [Source on GitHub](https://github.com/harisbal/pytraf)

PyTraf does one thing: traffic assignment. We built it because we wanted a library that installs with a single command, takes a few lines to use, and keeps the paths behind the flows as well as the link volumes.

It reads [TNTP](guide/inputs-and-options.md#from-a-tntp-file) and [GMNS](guide/inputs-and-options.md#from-a-gmns-dataset) networks or your own tables, and returns link flows, travel times and the routes people take. Demand modelling, network editing and mapping are left to the tools that already do them well.

It computes **static user-equilibrium** flows (Wardrop's first principle), solving the problem in path
space with gradient projection.

```sh
pip install pytraf
```

<div class="grid cards features" markdown>

-   :material-rocket-launch:{ .feature-icon } **[Running in minutes](getting-started.md#install)**

    One `pip install`, no compiler. Wheels for Linux, macOS and Windows.

-   :material-source-branch:{ .feature-icon } **[Keeps the paths](guide/use-cases.md#select-link)**

    Every result includes the route flows, so select-link analysis is a table filter.

-   :material-sign-direction:{ .feature-icon } **[Turns that count](guide/python.md#turns)**

    Bans, fixed penalties, and delays that grow with the turn's own traffic.

-   :material-car-multiple:{ .feature-icon } **[Several kinds of traffic](guide/python.md#traffic-classes)**

    Cars, trucks, tolls by value of time, and links closed to some classes.

-   :material-swap-horizontal:{ .feature-icon } **[Interoperable](guide/inputs-and-options.md#file-formats)**

    Reads TNTP, GMNS, pandas and NumPy. Results keep your own ids, so they fit straight into your workflow.

-   :material-speedometer:{ .feature-icon } **[Fast, and checked](benchmarks.md)**

    A multi-threaded Rust core, tested against published solutions of the standard networks.

</div>

## Example

```python
import pytraf

sioux = pytraf.fetch_tntp("SiouxFalls")   # downloads a test network once

result = sioux.network.assign(sioux.demand)
result.links.flow          # vehicles per link, in the order of net.link_ids
result.links.to_pandas()   # flow, volume/capacity and time per link
result.paths.to_pandas()   # equilibrium path flows and times
```

The test networks are for academic research only; cite their [source](guide/inputs-and-options.md#fetch-tntp).

**Read next:** [Getting started](getting-started.md) · [Python guide](guide/python.md) · [Use cases](guide/use-cases.md) · [How it works](concepts/how-it-works.md) · [Benchmarks](benchmarks.md)

## Next steps

Planned extensions, roughly in order:

- **Larger networks**: lower path memory and faster flow updates, for models with several thousand zones.
- **OpenStreetMap networks**, converted to GMNS or flat tables in the Python layer.
- **Link-direction optimisation**, built on the assignment engine.
- **Interacting junction models** for signalised and priority junctions.

**Stochastic user equilibrium** is deliberately deferred: PyTraf keeps the deterministic equilibrium for
now. When it is added, path-based logit SUE fits the existing solver best. The full list, with the
current limitations, is in the [roadmap](design/roadmap.md).

## Contributing

Bug reports, questions and pull requests are welcome. The [contributing guide](contributing.md) covers how to
report a problem, set up the code and open a pull request.

## Citing PyTraf

If you use PyTraf in your research, please cite it as:

> Ballis, H. (2026). *PyTraf: Path-based static traffic assignment* (Version {{ version }})
> [Computer software]. https://github.com/harisbal/pytraf

```bibtex
@software{ballis_pytraf_2026,
  author  = {Ballis, Haris},
  title   = {{PyTraf}: Path-based static traffic assignment},
  year    = {2026},
  version = {{{ version }}},
  url     = {https://github.com/harisbal/pytraf}
}
```
