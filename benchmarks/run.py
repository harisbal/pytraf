#!/usr/bin/env python3
"""Runs the benchmarks behind docs/benchmarks.md and writes small JSON files to docs/data/.

Needs pytraf (built into the active environment), numpy and the standard library, and the TNTP
files in data/tntp (`python data/tntp/fetch.py ChicagoRegional Philadelphia`).

    python benchmarks/run.py list                       # stages and number of cases
    python benchmarks/run.py run convergence            # time the solves (fresh process each)
    python benchmarks/run.py run accuracy warm threads order chunks
    python benchmarks/run.py run convergence --networks ChicagoRegional
    python benchmarks/run.py map                        # link flows of Chicago Sketch for the map
    python benchmarks/run.py write                      # JSON files from the cached results
    python benchmarks/render.py                         # tables and figures into docs/benchmarks.md

Every timed case runs in its own process (so peak memory is that case's own) and one at a time. The
raw result of each case is cached in benchmarks/_cache/, so an interrupted run resumes and
`write` can be run at any time. Use a quiet machine: close other programs, and check
`load_before` in the cache files. Timings depend on the machine; each JSON file records it.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
TNTP = ROOT / "data" / "tntp"
OUT = ROOT / "docs" / "data"
CACHE = Path(__file__).resolve().parent / "_cache"

NETWORKS = {
    "SiouxFalls": "Sioux Falls",
    "Anaheim": "Anaheim",
    "ChicagoSketch": "Chicago Sketch",
    "ChicagoRegional": "Chicago Regional",
    "Philadelphia": "Philadelphia",
}
SMALL = ["SiouxFalls", "Anaheim", "ChicagoSketch"]
SMALL_GAPS = [1e-2, 1e-3, 1e-4, 1e-5, 1e-6, 1e-7, 1e-8]
LARGE_GAPS = [1e-2, 1e-3, 1e-4, 1e-5]
REPEATS = {
    "SiouxFalls": 7,
    "Anaheim": 7,
    "ChicagoSketch": 5,
    "ChicagoRegional": 3,
    "Philadelphia": 3,
}
# The two gaps of the solve-time table.
HEADLINE = {n: [1e-4, 1e-6] for n in SMALL} | {
    n: [1e-4, 1e-5] for n in ("ChicagoRegional", "Philadelphia")
}
THREADS = [1, 2, 4, 8, 16]
MAX_ITER = 5000
ORDERS = ["fixed", "alternate", "largest_gap", "largest_demand", "smallest_demand"]
WARM_GAPS = [1e-4, 1e-5, 1e-7]
# The cases of the solve-time table and chart, in page order.
HEADLINE_ROWS = [
    ("SiouxFalls", 1e-4),
    ("SiouxFalls", 1e-6),
    ("Anaheim", 1e-4),
    ("Anaheim", 1e-6),
    ("ChicagoSketch", 1e-4),
    ("ChicagoSketch", 1e-6),
    ("ChicagoRegional", 1e-3),
    ("ChicagoRegional", 1e-4),
    ("ChicagoRegional", 1e-5),
    ("Philadelphia", 1e-4),
]
ACCURACY_GAP = {
    "SiouxFalls": 1e-10,
    "Anaheim": 1e-10,
    "ChicagoSketch": 1e-8,
    "ChicagoRegional": 1e-5,
}


# ---------------------------------------------------------------- reading TNTP files


def read_net(name):
    """Link arrays (1-based node numbers as in the file) and the metadata."""
    path = TNTP / name / f"{name}_net.tntp"
    meta, rows = {}, []
    for line in path.read_text().splitlines():
        line = line.strip()
        if m := re.match(r"<([^>]+)>\s*(.*)", line):
            meta[m.group(1)] = m.group(2).strip()
        elif line and not line.startswith("~"):
            rows.append(line.rstrip(";").split())
    a = np.array(rows, dtype=float)
    return {
        "zones": int(meta["NUMBER OF ZONES"]),
        "nodes": int(meta["NUMBER OF NODES"]),
        "first_thru": int(meta["FIRST THRU NODE"]),
        "from": a[:, 0].astype(np.int64),
        "to": a[:, 1].astype(np.int64),
        "capacity": a[:, 2],
        "fft": a[:, 4],
        "b": a[:, 5],
        "power": a[:, 6],
    }


def read_flows(name):
    """Published user-equilibrium flows: (from, to, volume) in file order."""
    path = TNTP / name / f"{name}_flow.tntp"
    rows = []
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
            rows.append(parts[:3])
    return (
        np.array([r[0] for r in rows], dtype=np.int64),
        np.array([r[1] for r in rows], dtype=np.int64),
        np.array([r[2] for r in rows], dtype=float),
    )


def read_nodes(name):
    lines = (TNTP / name / f"{name}_node.tntp").read_text().splitlines()[1:]
    rows = [line.split() for line in lines if line.strip()]
    return {int(r[0]): (float(r[1]), float(r[2])) for r in rows}


def beckmann(volume, capacity, fft, b, power):
    """Integral of the BPR delay up to the volume, summed over the links."""
    return float(np.sum(fft * (volume + b * volume * (volume / capacity) ** power / (power + 1.0))))


# ---------------------------------------------------------------- machine


def _first(pattern, text, default="unknown"):
    m = re.search(pattern, text, re.MULTILINE)
    return m.group(1).strip() if m else default


def machine_info():
    cpuinfo = Path("/proc/cpuinfo").read_text()
    meminfo = Path("/proc/meminfo").read_text()
    lscpu = subprocess.run(["lscpu"], capture_output=True, text=True, check=False).stdout
    os_name = _first(r'^PRETTY_NAME="?([^"\n]+)', Path("/etc/os-release").read_text())
    gov = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    try:
        import pytraf

        version = pytraf.__version__
    except (
        ImportError
    ):  # `write` and `render` do not need the package; take the version from the workspace
        version = re.search(
            r'\[workspace\.package\][^\[]*?version\s*=\s*"([^"]+)"',
            (ROOT / "Cargo.toml").read_text(),
            re.DOTALL,
        ).group(1)

    return {
        "cpu": _first(r"model name\s*:\s*(.+)", cpuinfo),
        "cores": int(_first(r"^Core\(s\) per socket:\s*(\d+)", lscpu, "0")) or None,
        "threads": os.cpu_count(),
        "ram_gb": round(int(_first(r"MemTotal:\s*(\d+)", meminfo, "0")) / 1024 / 1024, 1),
        "os": f"{os_name}, Linux {platform.release()}",
        "python": platform.python_version(),
        "numpy": np.__version__,
        "pytraf": version,
        "governor": gov.read_text().strip() if gov.exists() else None,
    }


# ---------------------------------------------------------------- the worker (one case, one process)


def peak_rss_mb():
    m = re.search(r"VmHWM:\s*(\d+) kB", Path("/proc/self/status").read_text())
    return int(m.group(1)) / 1024 if m else float("nan")


def _load(name):
    import pytraf

    d = TNTP / name / name
    t = time.perf_counter()
    net = pytraf.Network.from_tntp(f"{d}_net.tntp")
    q = pytraf.Demand.from_tntp(f"{d}_trips.tntp")
    return pytraf, net, q, time.perf_counter() - t


def case_solve(spec):
    _pytraf, net, q, load_s = _load(spec["network"])
    rss_loaded = peak_rss_mb()
    warmup_s = None
    if spec.get("warmup"):
        # The first solve in a process also pays for starting the thread pool and for the CPU leaving
        # its idle clock speed: up to 20 ms. For solves of milliseconds that is most of the time, so one
        # untimed solve (gap 1e-2) comes first; it is recorded.
        t = time.perf_counter()
        net.assign(
            q,
            gap=1e-2,
            max_iter=MAX_ITER,
            threads=spec.get("threads"),
            chunk_size=spec.get("chunk_size", 0),
        )
        warmup_s = time.perf_counter() - t
    t = time.perf_counter()
    r = net.assign(
        q,
        gap=spec["gap"],
        max_iter=MAX_ITER,
        threads=spec.get("threads"),
        chunk_size=spec.get("chunk_size", 0),
    )
    seconds = time.perf_counter() - t
    d = r.diagnostics
    out = {
        "seconds": seconds,
        "sweeps": int(r.iterations),
        "gap": float(r.relative_gap),
        "converged": bool(r.converged),
        "phases": {k: round(v, 4) for k, v in d.times.items()},
        "objective": float(d.objective),
        "peak_rss_mb": peak_rss_mb(),  # read before the paths are copied out
        "rss_after_load_mb": rss_loaded,
        "load_s": load_s,
        "warmup_s": warmup_s,
    }
    out["paths"] = len(r.paths.arrays()["flow"])
    if spec.get("keep_sweeps"):
        out["sweep_gaps"] = [float(g) for g in d.sweep_gaps]
    return out


def case_accuracy(spec):
    name = spec["network"]
    _pytraf, net, q, _ = _load(name)
    r = net.assign(q, gap=spec["gap"], max_iter=MAX_ITER)
    n = read_net(name)
    ff, ft, fv = read_flows(name)
    if not ((ff == n["from"]).all() and (ft == n["to"]).all()):
        raise SystemExit(f"{name}: the flow file is not in the order of the net file")
    ours = np.asarray(r.links.volume)
    c, f, b, p = n["capacity"], n["fft"], n["b"], n["power"]
    diff = ours - fv
    order = np.argsort(-np.abs(diff))
    worst = int(order[0])
    out = {
        "links": len(ours),
        "gap": float(r.relative_gap),
        "sweeps": int(r.iterations),
        "objective_ours": beckmann(ours, c, f, b, p),
        "objective_pytraf_reported": float(r.diagnostics.objective),
        "objective_published": beckmann(fv, c, f, b, p),
        "max_abs_diff": float(np.abs(diff).max()),
        "max_abs_diff_link": [int(n["from"][worst]), int(n["to"][worst])],
        "max_abs_diff_flows": [float(ours[worst]), float(fv[worst])],
        "rms_diff": float(np.sqrt(np.mean(diff**2))),
        "mean_flow": float(fv.mean()),
        "sum_abs_diff_over_sum_flow": float(np.abs(diff).sum() / fv.sum()),
        "r2": float(1 - np.sum(diff**2) / np.sum((fv - fv.mean()) ** 2)),
        "links_over_1_vehicle": int((np.abs(diff) > 1).sum()),
        "links_over_100_vehicles": int((np.abs(diff) > 100).sum()),
    }
    # Points for the scatter plot: all links, or for a big network the 800 largest differences
    # plus a seeded random sample of 3 200 others.
    keep = np.zeros(len(ours), dtype=bool)
    if len(ours) > 6000:
        keep[order[:800]] = True
        keep[np.random.default_rng(1).choice(len(ours), size=3200, replace=False)] = True
        out["thinned_to"] = int(keep.sum())
    else:
        keep[:] = True
    idx = np.flatnonzero(keep)
    out["scatter"] = {
        "from": n["from"][idx].tolist(),
        "to": n["to"][idx].tolist(),
        "ours": np.round(ours[idx], 1).tolist(),
        "published": np.round(fv[idx], 1).tolist(),
    }
    return out


def _tables(n, keep=None, capacity_factor=None):
    """Link and node tables (0-based node ids, link id = row in the file) for from_tables."""
    keep = np.ones(len(n["from"]), dtype=bool) if keep is None else keep
    cap = n["capacity"] * (1.0 if capacity_factor is None else capacity_factor)
    links = {
        "link_id": np.flatnonzero(keep),
        "from_node": n["from"][keep] - 1,
        "to_node": n["to"][keep] - 1,
        "free_flow_time": n["fft"][keep],
        "capacity": cap[keep],
        "b": n["b"][keep],
        "power": n["power"][keep],
    }
    ids = np.arange(n["nodes"])
    return links, {"node_id": ids, "is_centroid": ids < n["first_thru"] - 1}


def case_warm(spec):
    """The scenarios of crates/io/examples/warm_start.rs, through the Python API."""
    name, gap = spec["network"], spec["gap"]
    import pytraf

    n = read_net(name)
    trips = pytraf.Demand.from_tntp(str(TNTP / name / f"{name}_trips.tntp"))
    o, de, fl = trips.origins, trips.destinations, trips.flows
    nl = len(n["from"])
    centroid = np.arange(n["nodes"]) < n["first_thru"] - 1

    def solve(keep=None, cap=None, factor=1.0, base=None):
        links, nodes = _tables(n, keep, cap)
        net = pytraf.Network.from_tables(links, nodes=nodes)
        demand = pytraf.Demand.from_table({"origin": o, "destination": de, "flow": fl * factor})
        t = time.perf_counter()
        r = net.assign(demand, gap=gap, max_iter=MAX_ITER, unreachable="skip", warm_start=base)
        return r, time.perf_counter() - t

    open_ = np.ones(nl, dtype=bool)
    base, base_s = solve()
    vol = np.asarray(base.links.volume)
    # Only links between ordinary nodes: closing a zone's connector just strands the zone.
    ordinary = [
        i for i in range(nl) if not centroid[n["from"][i] - 1] and not centroid[n["to"][i] - 1]
    ]
    by_flow = sorted(ordinary, key=lambda i: -vol[i])

    def closed(links):
        k = open_.copy()
        k[list(links)] = False
        return k

    spread = by_flow[:: max(len(by_flow) // 20, 1)]
    reduced = np.ones(nl)
    reduced[by_flow[:20]] = 0.5
    cases = [
        ("nothing changed", open_, None, 1.0),
        ("demand +5%", open_, None, 1.05),
        ("demand +30%", open_, None, 1.3),
        ("20 busiest links at half capacity", open_, reduced, 1.0),
        ("one median link closed", closed([by_flow[len(by_flow) // 2]]), None, 1.0),
        ("busiest link closed", closed(by_flow[:1]), None, 1.0),
        ("5 busiest links closed", closed(by_flow[:5]), None, 1.0),
        ("20 links closed across the network", closed(spread), None, 1.0),
    ]
    rows = []
    for label, keep, cap, factor in cases:
        cold_t, warm_t = [], []
        for _ in range(spec["repeats"]):
            cold, s = solve(keep, cap, factor)
            cold_t.append(s)
            warm, s = solve(keep, cap, factor, base=base)
            warm_t.append(s)
        total = float(fl.sum()) * factor
        rows.append(
            {
                "change": label,
                "cold_sweeps": int(cold.iterations),
                "warm_sweeps": int(warm.iterations),
                "cold_s": cold_t,
                "warm_s": warm_t,
                "reassigned_pct": 100 * warm.diagnostics.warm_start.reassigned_flow / total,
                "unrouted_pct": 100 * cold.unrouted.flow / total,
                "objective_rel_diff": abs(
                    warm.diagnostics.objective / cold.diagnostics.objective - 1
                ),
                "max_flow_diff": float(
                    np.abs(np.asarray(cold.links.volume) - np.asarray(warm.links.volume)).max()
                ),
                "both_converged": bool(cold.converged and warm.converged),
            }
        )
    return {"base_sweeps": int(base.iterations), "base_s": base_s, "rows": rows}


def case_order(spec):
    _pytraf, net, q, _ = _load(spec["network"])
    out = {
        o: [int(net.assign(q, gap=spec["gap"], max_iter=MAX_ITER, order=o).iterations)]
        for o in ORDERS
    }
    out["shuffle"] = [
        int(net.assign(q, gap=spec["gap"], max_iter=MAX_ITER, order="shuffle", seed=s).iterations)
        for s in range(5)
    ]
    return out


AEQ = {"python": None, "tntp": None}  # set from --python and --tntp-copy for the aequilibrae stage
WORKERS = {"solve": case_solve, "accuracy": case_accuracy, "warm": case_warm, "order": case_order}


# ---------------------------------------------------------------- the driver


def key_of(spec):
    return "-".join(f"{k}={v}" for k, v in sorted(spec.items()) if k not in ("keep_sweeps", "tntp"))


def load1():
    return float(Path("/proc/loadavg").read_text().split()[0])


def cpu_times():
    """(busy, total) jiffies of the whole machine from /proc/stat."""
    f = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
    idle = f[3] + f[4]
    return sum(f) - idle, sum(f)


QUIET_BUSY = 0.02  # fraction of all CPUs that other programs may use while we wait to start
FOREIGN_MAX = 1.0  # cores of other work (the idle desktop uses 0.2 to 0.4), on average during a case, above which the case is redone
CLK = os.sysconf("SC_CLK_TCK")


def wait_quiet(limit=900):
    """Waits until the machine is idle: under 2% busy over a 3 s sample. Returns the busy fraction."""
    t0 = time.time()
    while True:
        b0, total0 = cpu_times()
        time.sleep(3)
        b1, total1 = cpu_times()
        busy = (b1 - b0) / max(total1 - total0, 1)
        if busy < QUIET_BUSY or time.time() - t0 > limit:
            return busy


def run_case(spec, force=False, timed=True):
    """Runs one case in a fresh process on an idle machine; redoes it if other programs used the CPU.

    The load average is not a good test here (it includes our own previous case), so the machine's CPU time is
    compared with the child's: whatever the child did not use is other programs' ("foreign" cores)."""
    import resource

    CACHE.mkdir(exist_ok=True)
    path = CACHE / (key_of(spec) + ".json")
    if path.exists() and not force:
        return
    for attempt in range(4):
        busy_before = wait_quiet() if timed else None
        load_before = load1()
        b0, _ = cpu_times()
        ru0 = resource.getrusage(resource.RUSAGE_CHILDREN)
        t0 = time.time()
        if spec["kind"] == "aequilibrae":  # a separate interpreter, with AequilibraE installed
            command = [
                AEQ["python"],
                str(Path(__file__).resolve().parent / "aequilibrae_case.py"),
                json.dumps(spec),
            ]
        else:
            command = [sys.executable, str(Path(__file__).resolve()), "case", json.dumps(spec)]
        proc = subprocess.run(command, capture_output=True, text=True, check=False)
        wall = time.time() - t0
        b1, _ = cpu_times()
        ru1 = resource.getrusage(resource.RUSAGE_CHILDREN)
        if proc.returncode != 0:
            sys.exit(f"case failed: {spec}\n{proc.stderr[-2000:]}")
        mine = (ru1.ru_utime - ru0.ru_utime) + (ru1.ru_stime - ru0.ru_stime)
        foreign = max((b1 - b0) / CLK - mine, 0.0) / max(wall, 1e-9)  # average cores used by others
        result = json.loads(proc.stdout.strip().splitlines()[-1])
        record = {
            "spec": spec,
            "busy_before": busy_before,
            "load_before": load_before,
            "load_after": load1(),
            "foreign_cores": round(foreign, 3),
            "attempt": attempt,
            "started": int(t0),
            "result": result,
        }
        flagged = timed and foreign > FOREIGN_MAX
        summary = (
            f"{result['seconds']:.2f}s {result['sweeps']} sweeps gap {result['gap']:.1e}"
            if "seconds" in result
            else "ok"
        )
        print(
            f"[{time.strftime('%H:%M:%S')}] idle-before {1 - (busy_before or 0):.3f} foreign {foreign:.2f} cores "
            f"{key_of(spec)}: {summary}{'  DISTURBED, redoing' if flagged else ''}",
            flush=True,
        )
        if not flagged or attempt == 3:
            record["disturbed"] = bool(flagged)
            path.write_text(json.dumps(record))
            return


def solve_specs(name):
    gaps = SMALL_GAPS if name in SMALL else LARGE_GAPS
    extra = {"warmup": True} if name in SMALL else {}
    return [
        {
            "kind": "solve",
            "network": name,
            "gap": gap,
            "rep": rep,
            "keep_sweeps": gap == gaps[-1] and rep == 0,
            **extra,
        }
        for gap in gaps
        for rep in range(REPEATS[name])
    ]


def stage_specs(stage, networks):
    names = networks or list(NETWORKS)
    if stage == "convergence":
        return [s for n in names for s in solve_specs(n)]
    if stage == "accuracy":
        return [
            {"kind": "accuracy", "network": n, "gap": g}
            for n, g in ACCURACY_GAP.items()
            if n in names
        ]
    if stage == "warm":
        return [
            {"kind": "warm", "network": "ChicagoSketch", "gap": g, "repeats": 3} for g in WARM_GAPS
        ]
    if stage == "threads":
        out = []
        for net, gap, reps in (("ChicagoSketch", 1e-6, 5), ("ChicagoRegional", 1e-3, 2)):
            if net in names:
                extra = {"warmup": True} if net in SMALL else {}
                out += [
                    {"kind": "solve", "network": net, "gap": gap, "threads": t, "rep": r, **extra}
                    for t in THREADS
                    for r in range(reps)
                ]
        return out
    if stage == "order":
        return [{"kind": "order", "network": n, "gap": 1e-6} for n in SMALL]
    if stage == "chunks":
        out = [
            {"kind": "solve", "network": "ChicagoRegional", "gap": 1e-3, "chunk_size": c, "rep": 0}
            for c in (1, 16, 64, 0)
        ]
        return out + [
            {
                "kind": "solve",
                "network": "SiouxFalls",
                "gap": 1e-6,
                "chunk_size": c,
                "rep": r,
                "warmup": True,
            }
            for c in (0, 1, 16)
            for r in range(3)
        ]
    if stage == "aequilibrae":
        # The cases of the comparison; AequilibraE runs 3 times (Regional at 1e-5: 1 to 3 as time allows).
        return [
            {
                "kind": "aequilibrae",
                "network": n,
                "gap": g,
                "cores": os.cpu_count(),
                "rep": r,
                "tntp": AEQ["tntp"],
            }
            for n, g in HEADLINE_ROWS
            if n != "Philadelphia"
            for r in range(3)
        ]
    sys.exit(f"unknown stage {stage}")


STAGES = ["convergence", "accuracy", "warm", "threads", "order", "chunks", "aequilibrae"]


def drift(times):
    """Flags a first repeat over 10% above the median, or later repeats over 10% above earlier ones."""
    if len(times) < 3:
        return None
    flags = []
    if times[0] > 1.1 * statistics.median(times):
        flags.append("first repeat slow")
    half = len(times) // 2
    if statistics.median(times[-half:]) > 1.1 * statistics.median(times[:half]):
        flags.append("later repeats slower")
    return ", ".join(flags) or None


def time_stats(results):
    times = [r["seconds"] for r in results]
    return {
        "times_s": [round(t, 4) for t in times],
        "median_s": round(statistics.median(times), 4),
        "min_s": round(min(times), 4),
        "max_s": round(max(times), 4),
        "drift": drift(times),
    }


def write_json(name, obj):
    OUT.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, separators=(",", ":"), allow_nan=False)
    (OUT / name).write_text(text + "\n")
    print(f"wrote docs/data/{name} ({len(text) / 1024:.1f} KB)")


def od_pairs(name):
    """Origin-destination pairs with positive demand, counted from the trips file."""
    text = (TNTP / name / f"{name}_trips.tntp").read_text()
    return sum(1 for v in re.findall(r":\s*([-\d.eE+]+)\s*;", text) if float(v) > 0)


def meta():
    m = machine_info()
    m["date"] = datetime.date.today().isoformat()
    return m


LEGACY = Path(__file__).resolve().parent / "legacy_timings.json"


def gkey(g):
    return f"{g:.0e}".replace("e-0", "e-")


def trusted(record):
    """A cached timing counts only if it was taken by this version of the script on a machine that was
    idle before and during the case (older cache files have no `foreign_cores`)."""
    return record is not None and "foreign_cores" in record and not record.get("disturbed")


def cached_record(spec):
    path = CACHE / (key_of(spec) + ".json")
    if not path.exists() and "warmup" in spec:  # the same case from before the warm-up was added
        path = CACHE / (key_of({k: v for k, v in spec.items() if k != "warmup"}) + ".json")
    return json.loads(path.read_text()) if path.exists() else None


def cached(spec):
    r = cached_record(spec)
    return r["result"] if r else None


def solve_specs_for(name, gap):
    extra = {"warmup": True} if name in SMALL else {}
    return [
        {"kind": "solve", "network": name, "gap": gap, "rep": r, **extra}
        for r in range(REPEATS[name])
    ]


def write_all():
    """Writes docs/data/*.json. Sweeps, gaps, flows and objectives come from the cache; timings and
    peak memory from clean cached runs where there are any, else from legacy_timings.json."""
    legacy = json.loads(LEGACY.read_text())
    m = meta()
    # ---- convergence: gap against sweeps (no timing)
    nets = []
    for name, title in NETWORKS.items():
        gaps = SMALL_GAPS if name in SMALL else LARGE_GAPS
        ladder, sweeps = [], None
        for gap in gaps:
            recs = [cached_record(sp) for sp in solve_specs_for(name, gap)]
            if any(r is None for r in recs):
                break
            res = [r["result"] for r in recs]
            if "sweep_gaps" in res[0]:
                sweeps = res[0]["sweep_gaps"]
            ladder.append(
                {
                    "target": gap,
                    "sweeps": res[0]["sweeps"],
                    "gap": max(r["gap"] for r in res),
                    "paths": res[0]["paths"],
                }
            )
        if len(ladder) < len(gaps) or sweeps is None:
            print(f"convergence: {name} incomplete ({len(ladder)}/{len(gaps)} targets), skipped")
            continue
        n = read_net(name)
        nets.append(
            {
                "id": name,
                "name": title,
                "zones": n["zones"],
                "nodes": n["nodes"],
                "links": len(n["from"]),
                "od_pairs": od_pairs(name),
                "ladder": ladder,
                "sweep_gaps": [float(f"{g:.3g}") for g in sweeps],
            }
        )
    if nets:
        write_json("convergence.json", {"meta": m, "networks": nets})
    # ---- solve times, both solvers
    rows, used_cache, timing_meta = [], False, dict(legacy["machine"])
    for name, gaps in HEADLINE_ROWS:
        row = {"id": name, "name": NETWORKS[name], "gap": gaps}
        recs = [cached_record(sp) for sp in solve_specs_for(name, gaps)]
        if all(trusted(r) for r in recs):
            res = [r["result"] for r in recs]
            t = time_stats(res)
            py = {
                "median_s": t["median_s"],
                "min_s": t["min_s"],
                "max_s": t["max_s"],
                "repeats": len(res),
                "peak_rss_mb": round(max(r["peak_rss_mb"] for r in res), 1),
            }
            used_cache = True
        else:
            py = dict(legacy["solve"][name][gkey(gaps)])
            py.setdefault("peak_rss_mb", None)
            py["repeats"] = None
        sw = cached(
            {
                "kind": "solve",
                "network": name,
                "gap": gaps,
                "rep": 0,
                **({"warmup": True} if name in SMALL else {}),
            }
        )
        py["sweeps"] = sw["sweeps"] if sw else None
        row["pytraf"] = py
        aeq = legacy["aequilibrae"].get(name, {}).get(gkey(gaps))
        arecs = (
            [
                cached_record(
                    {
                        "kind": "aequilibrae",
                        "network": name,
                        "gap": gaps,
                        "cores": os.cpu_count(),
                        "rep": r,
                    }
                )
                for r in range(3)
            ]
            if name != "Philadelphia"
            else []
        )
        if arecs and all(trusted(r) for r in arecs):
            ares = [r["result"] for r in arecs]
            aeq = {
                **{
                    k: v for k, v in time_stats(ares).items() if k in ("median_s", "min_s", "max_s")
                },
                "iterations": ares[0]["sweeps"],
                "repeats": len(ares),
                "version": ares[0].get("version"),
            }
        row["aequilibrae"] = aeq
        rows.append(row)
    if used_cache:
        timing_meta = m
        print(
            "solve: clean timings from the cache (cases without one still use legacy_timings.json)"
        )
    write_json(
        "solve.json",
        {
            "meta": {
                **timing_meta,
                "source": "legacy_timings.json" if not used_cache else "benchmarks/_cache",
            },
            "note": legacy["source"],
            "repeats": legacy["repeats"],
            "rows": rows,
        },
    )
    ph = legacy["phases"]
    write_json("phases.json", {"meta": legacy["machine"], "note": legacy["source"], **ph})
    # ---- accuracy
    acc = []
    for name, gap in ACCURACY_GAP.items():
        r = cached({"kind": "accuracy", "network": name, "gap": gap})
        if r:
            acc.append({"id": name, "name": NETWORKS[name], "target_gap": gap, **r})
    if acc:
        write_json("accuracy.json", {"meta": m, "networks": acc})
    # ---- warm starts: sweeps only (the timings of the cases are in the cache, not published until clean)
    warm = []
    for gap in WARM_GAPS:
        r = cached({"kind": "warm", "network": "ChicagoSketch", "gap": gap, "repeats": 3})
        if r:
            clean = trusted(
                cached_record(
                    {"kind": "warm", "network": "ChicagoSketch", "gap": gap, "repeats": 3}
                )
            )
            rws = []
            for x in r["rows"]:
                y = {k: v for k, v in x.items() if k not in ("cold_s", "warm_s")}
                if clean:
                    y["cold_s"], y["warm_s"] = x["cold_s"], x["warm_s"]
                rws.append(y)
            warm.append({"gap": gap, "base_sweeps": r["base_sweeps"], "rows": rws})
    if warm:
        write_json("warm.json", {"meta": m, "network": "Chicago Sketch", "gaps": warm})
    # ---- threads (only when clean)
    th = []
    for net, gap, reps in (("ChicagoSketch", 1e-6, 5), ("ChicagoRegional", 1e-3, 2)):
        rows_ = []
        for t in THREADS:
            extra = {"warmup": True} if net in SMALL else {}
            recs = [
                cached_record(
                    {"kind": "solve", "network": net, "gap": gap, "threads": t, "rep": r, **extra}
                )
                for r in range(reps)
            ]
            if all(trusted(r) for r in recs):
                res = [r["result"] for r in recs]
                rows_.append(
                    {
                        "threads": t,
                        **time_stats(res),
                        "sweeps": res[0]["sweeps"],
                        "phases": res[0]["phases"],
                    }
                )
        if rows_:
            th.append(
                {"id": net, "name": NETWORKS[net], "gap": gap, "repeats": reps, "rows": rows_}
            )
    if th:
        write_json("threads.json", {"meta": m, "networks": th})
    # ---- origin order (sweeps)
    orders = []
    for name in SMALL:
        r = cached({"kind": "order", "network": name, "gap": 1e-6})
        if r:
            orders.append({"id": name, "name": NETWORKS[name], "gap": 1e-6, "sweeps": r})
    if orders:
        write_json("order.json", {"meta": m, "networks": orders})
    # ---- chunk size: sweeps on Sioux Falls from the cache; the Regional timings from legacy unless clean
    rows_ = []
    for c in (1, 16, 64, 0):
        rec = cached_record(
            {"kind": "solve", "network": "ChicagoRegional", "gap": 1e-3, "chunk_size": c, "rep": 0}
        )
        if trusted(rec):
            r = rec["result"]
            rows_.append(
                {
                    "chunk_size": c,
                    "seconds": round(r["seconds"], 2),
                    "sweeps": r["sweeps"],
                    "phases": {k: r["phases"][k] for k in ("shortest_paths", "flow_updates")},
                }
            )
    chunk_meta = m if rows_ else legacy["machine"]
    if not rows_:
        rows_ = legacy["chunks"]
    sf = []
    for c in (0, 1, 16):
        r = cached(
            {
                "kind": "solve",
                "network": "SiouxFalls",
                "gap": 1e-6,
                "chunk_size": c,
                "rep": 0,
                "warmup": True,
            }
        )
        if r:
            sf.append({"chunk_size": c, "sweeps": r["sweeps"]})
    write_json(
        "chunks.json",
        {
            "meta": chunk_meta,
            "network": "Chicago Regional",
            "gap": 1e-3,
            "note": legacy["chunks_note"],
            "rows": rows_,
            "sioux_falls": sf,
        },
    )


def build_map():
    """Link geometry and flows of Chicago Sketch for the map on the page (one solve at gap 1e-6)."""
    name = "ChicagoSketch"
    _pytraf, net, q, _ = _load(name)
    r = net.assign(q, gap=1e-6, max_iter=MAX_ITER)
    n = read_net(name)
    xy = read_nodes(name)
    vol = np.asarray(r.links.volume)
    x = np.array([xy[i][0] for i in range(1, n["nodes"] + 1)])
    y = np.array([xy[i][1] for i in range(1, n["nodes"] + 1)])
    sx, sy = x - x.min(), y - y.min()
    scale = 1000.0 / max(sx.max(), sy.max())
    px, py = np.round(sx * scale, 1), np.round(sy * scale, 1)
    keep = vol > 0.5
    write_json(
        "map.json",
        {
            "meta": meta(),
            "network": "Chicago Sketch",
            "gap": float(r.relative_gap),
            "width": float(px.max()),
            "height": float(py.max()),
            "x": px.tolist(),
            "y": py.tolist(),
            "from": (n["from"][keep] - 1).tolist(),
            "to": (n["to"][keep] - 1).tolist(),
            "flow": np.round(vol[keep]).astype(int).tolist(),
            "capacity": np.round(n["capacity"][keep]).astype(int).tolist(),
            "links_total": len(vol),
            "links_drawn": int(keep.sum()),
        },
    )


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    runp = sub.add_parser("run")
    runp.add_argument("stages", nargs="+", choices=STAGES)
    runp.add_argument(
        "--networks", nargs="*", help="only these networks (convergence, accuracy, threads)"
    )
    runp.add_argument("--force", action="store_true", help="rerun cases that are cached")
    runp.add_argument(
        "--python", help="interpreter of a separate venv with AequilibraE (stage aequilibrae)"
    )
    runp.add_argument(
        "--tntp-copy",
        help="copy of data/tntp for AequilibraE, which writes cache files beside the data",
    )
    sub.add_parser("write")
    sub.add_parser("map")
    sub.add_parser("list")
    casep = sub.add_parser("case")
    casep.add_argument("spec")
    args = ap.parse_args()
    if args.cmd == "case":
        spec = json.loads(args.spec)
        print(json.dumps(WORKERS[spec["kind"]](spec)))
    elif args.cmd == "run":
        load = load1()
        if load > 1.0:
            print(
                f"WARNING: load average {load:.1f}. Timings need a quiet machine; each case waits for it to be idle "
                "and is redone if other programs used the CPU, but close other programs first.",
                flush=True,
            )
        if "aequilibrae" in args.stages:
            if not (args.python and args.tntp_copy):
                sys.exit(
                    "stage aequilibrae needs --python and --tntp-copy (see benchmarks/aequilibrae_case.py)"
                )
            import shutil

            AEQ.update(python=args.python, tntp=str(Path(args.tntp_copy).resolve()))
            if not Path(args.tntp_copy).exists():
                shutil.copytree(TNTP, args.tntp_copy)
        for stage in args.stages:
            specs = stage_specs(stage, args.networks)
            print(f"stage {stage}: {len(specs)} cases", flush=True)
            for spec in specs:
                run_case(spec, args.force, timed=spec["kind"] in ("solve", "warm", "aequilibrae"))
    elif args.cmd == "write":
        write_all()
    elif args.cmd == "map":
        build_map()
    else:
        for stage in STAGES:
            print(stage, len(stage_specs(stage, None)))


if __name__ == "__main__":
    main()
