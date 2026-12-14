# Changelog

PyTraf is still in development, so names can change between versions.

## 0.4.0

This release breaks the 0.3 API.

- Links and nodes keep your ids, integers or strings, in tables, results and errors.
- `Demand` no longer needs the network: `Demand.from_table`, `from_tntp` and `from_gmns` take no `net`.
- `volume` includes the preload, so `voc` is `volume / capacity`.
- Results are tables from `to_pandas()`. Classes are chosen by name or position, and `paths` cover all classes by
  default.
- `allowed_links`, `extra_link_cost`, `link_preload` and `turn_preload` accept a Series or dict keyed by link id.
- `turns` can be a dict keyed by `(from_link, to_link)`, with `pytraf.BANNED`, a number of minutes or a `pytraf.Delay`.
- A value column of a table can be a single value, which applies to every row.
- `result.paths` has its arrays as attributes: `flow`, `time`, `origin`, `destination`, `links` and `link_offsets`.
- `pytraf.fetch_tntp` downloads a public test network and loads it.
- `warm_start` starts an assignment from an earlier result and matches links by id. In Rust:
  `gradient_projection_multiclass_from`.
- `Network`, `Demand` and `TrafficClass` are immutable and built with `from_tables`, `from_table`, `from_tntp` and
  `from_gmns`.
- The user guide is split into the Python guide, use cases and inputs and options.

## 0.3.1

- The source distribution includes the license file, so it can be uploaded to PyPI.

## 0.3.0

- The package is now **PyTraf**: `import pytraf`, `pip install pytraf`. Earlier versions were called PyTA.
- First release on PyPI.

## 0.2.0

- The result is grouped (`result.links`, `result.turns`, `result.paths`, `result.unrouted`,
  `result.diagnostics`) and has a `summary()`.
- `network.assign(classes, ...)`; options after `classes` are keyword-only, and `order` and `unreachable`
  are checked string enums.
- `is_endpoint` is `is_centroid` and `Demand.skipped_flow` is `Demand.unknown_zone_flow`. The old names still
  work with a `DeprecationWarning`.

## 0.1.1

- `unreachable="skip"` leaves out demand that no allowed path serves and reports it.
- Prebuilt wheels for Linux, macOS and Windows.

## 0.1.0

First public release.
