# TNTP benchmark data

Files in this folder come from the public repository
https://github.com/bstabler/TransportationNetworks (Transportation Networks for Research).

- `SiouxFalls/SiouxFalls_net.tntp`   network (24 zones, 76 links)
- `SiouxFalls/SiouxFalls_trips.tntp` OD demand (total 360600)
- `SiouxFalls/SiouxFalls_flow.tntp`  published user-equilibrium flows, used later to validate the solvers
- `SiouxFalls/SiouxFalls_node.tntp`  node coordinates, used for the network map on the benchmarks page
- `Anaheim/`        38 zones, 416 nodes, 914 links; zones 1-38 are centroids (`FIRST THRU NODE 39`)
- `ChicagoSketch/`  larger sketch network; source folder is `Chicago-Sketch` in the upstream repository (with `_node.tntp` coordinates)

The data is for academic research purposes only, and you must cite the source.

Other networks are not stored in the repository. Fetch them with

```sh
python data/tntp/fetch.py ChicagoRegional Philadelphia
python data/tntp/fetch.py --list
```

The names, URLs and SHA-256 checksums are those of `pytraf.fetch_tntp` (`python/pytraf/_tntp_data.py`), pinned to
one upstream commit. `ChicagoRegional` is 1,790 zones, 12,982 nodes and 39,018 links; `Philadelphia` is 1,525
zones, 13,389 nodes and 40,003 links.

The upstream repository has `_node.tntp` coordinate files for Sioux Falls, Chicago Sketch, Chicago Regional
and Philadelphia (not for Anaheim); `fetch.py` downloads them with the rest. `benchmarks/run.py` uses them to
draw the map on the benchmarks page.
