#!/usr/bin/env python3
"""One AequilibraE solve, for `run.py run aequilibrae --python <interpreter>`.

NOT RUN YET: it was written for the planned rerun and has not been executed (AequilibraE was not installed
for the 0.4.0 documentation). Check it against the installed AequilibraE before trusting a number.

Run it only in its own virtual environment, never in the one that holds pytraf:

    python -m venv /tmp/aeq-venv && /tmp/aeq-venv/bin/pip install aequilibrae pandas
    python benchmarks/run.py run aequilibrae --python /tmp/aeq-venv/bin/python --tntp-copy /tmp/tntp-copy

AequilibraE's loaders write cache files next to the data, so `--tntp-copy` points at a copy of data/tntp
(the script copies it if it does not exist). Method: biconjugate Frank-Wolfe ("bfw"), BPR delays with the
network's b and power, max_iter 1000, stopping at the relative gap, the same number of cores as the pytraf
runs, solve time only. Both libraries report 1 - (sum of demand * shortest cost) / (sum of volume * cost).
The script prints one JSON line: seconds, iterations, gap and the Beckmann objective of the link flows, so
that run.py can check the objective against PyTraf's.
"""

import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run as common


def read_trips(path, zones):
    matrix = np.zeros((zones, zones))
    origin = None
    for line in Path(path).read_text().splitlines():
        if line.startswith("Origin"):
            origin = int(line.split()[1]) - 1
        elif origin is not None:
            for d, v in re.findall(r"(\d+)\s*:\s*([-\d.eE+]+)", line):
                matrix[origin, int(d) - 1] = float(v)
    return matrix


def main():
    from aequilibrae.matrix import AequilibraeMatrix
    from aequilibrae.paths import Graph, TrafficAssignment, TrafficClass

    spec = json.loads(sys.argv[1])
    name, gap, cores = spec["network"], spec["gap"], spec["cores"]
    common.TNTP = Path(spec["tntp"])
    n = common.read_net(name)
    nl = len(n["from"])
    links = pd.DataFrame(
        {
            "link_id": np.arange(1, nl + 1),
            "a_node": n["from"],
            "b_node": n["to"],
            "direction": 1,
            "free_flow_time": n["fft"],
            "capacity": n["capacity"],
            "b": n["b"],
            "power": n["power"],
        }
    )
    demand = read_trips(common.TNTP / name / f"{name}_trips.tntp", n["zones"])
    centroids = np.arange(1, n["zones"] + 1)

    graph = Graph()
    graph.network = links
    graph.prepare_graph(centroids)
    graph.set_graph("free_flow_time")
    graph.set_skimming("free_flow_time")
    # Zones may be passed through when the file's first through node is 1 (Chicago Sketch).
    graph.set_blocked_centroid_flows(n["first_thru"] > 1)

    matrix = AequilibraeMatrix()
    matrix.create_empty(zones=n["zones"], matrix_names=["car"], memory_only=True)
    matrix.index[:] = centroids
    matrix.matrix["car"][:, :] = demand
    matrix.computational_view(["car"])

    assignment = TrafficAssignment()
    assignment.add_class(TrafficClass("car", graph, matrix))
    assignment.set_vdf("BPR")
    assignment.set_vdf_parameters({"alpha": "b", "beta": "power"})
    assignment.set_capacity_field("capacity")
    assignment.set_time_field("free_flow_time")
    assignment.set_algorithm("bfw")
    assignment.max_iter = 1000
    assignment.rgap_target = gap
    assignment.set_cores(cores)
    t = time.perf_counter()
    assignment.execute()
    seconds = time.perf_counter() - t
    flows = assignment.results()
    column = next(c for c in range(flows.shape[1]) if "_ab" in str(flows.columns[c]))
    volume = np.asarray(flows.iloc[:, column])
    print(
        json.dumps(
            {
                "seconds": seconds,
                "sweeps": int(getattr(assignment.assignment, "iter", -1)),  # iterations, not sweeps
                "gap": float(assignment.assignment.rgap),
                "converged": bool(assignment.assignment.rgap <= gap),
                "objective": common.beckmann(
                    volume[:nl], n["capacity"], n["fft"], n["b"], n["power"]
                ),
                "peak_rss_mb": common.peak_rss_mb(),
                "version": __import__("aequilibrae").__version__,
            }
        )
    )


if __name__ == "__main__":
    main()
