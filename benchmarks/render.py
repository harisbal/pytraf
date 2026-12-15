#!/usr/bin/env python3
"""Puts the numbers from docs/data/*.json into docs/benchmarks.md, so the text, the tables
and the charts (which read the same JSON) cannot drift apart.

    python benchmarks/render.py          # rewrite the generated parts of docs/benchmarks.md
    python benchmarks/render.py --check  # exit 1 if the page is out of date

The page marks what is generated:

    <!-- v:name -->1.8 s<!-- /v:name -->            a figure inside a sentence
    <!-- table:name -->...<!-- /table:name -->     a collapsible table

Everything between a pair of markers is replaced. Standard library only.
"""

import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"
PAGE = ROOT / "docs" / "benchmarks.md"


def load(name):
    return json.loads((DATA / name).read_text())


# ---------------------------------------------------------------- formatting


def secs(s):
    if s < 0.001:
        return f"{s * 1e6:.0f} µs"
    if s < 0.1:
        return f"{s * 1000:.0f} ms" if s >= 0.0095 else f"{s * 1000:.1f} ms"
    if s < 10:
        return f"{s:.2f} s"
    if s < 100:
        return f"{s:.1f} s"
    return f"{s:,.0f} s"


def num(x, digits=0):
    return f"{x:,.{digits}f}"


def gap(g):
    return f"{g:.0e}".replace("e-0", "e-").replace("e+0", "e")


def sci(x, d=1):
    m, e = f"{x:.{d}e}".split("e")
    return f"{m}e{int(e)}"


def mem(mb):
    return f"{mb / 1024:.2f} GB" if mb >= 1000 else f"{mb:.0f} MB"


def table(header, rows, align=None):
    align = align or ["l"] + ["r"] * (len(header) - 1)
    sep = ["---:" if a == "r" else "---" for a in align]
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(sep) + "|"]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def details(title, body, kind="note"):
    """A collapsed `???` block."""
    indented = "\n".join(("    " + line) if line else "" for line in body.split("\n"))
    return f'??? {kind} "{title}"\n\n{indented}'


def machine_line(meta):
    return (
        f"{meta['cpu']}, {meta['threads']} threads, {meta['ram_gb']:g} GB RAM"
        + (f", {meta['os']}" if meta.get("os") else "")
        + f", {meta['date']}"
    )


def solver_cell(v, unit):
    """'1.04 s (0.89 to 1.07), 11 sweeps' for one solver in one case; empty if it was not run."""
    if not v:
        return "not run"
    out = secs(v["median_s"])
    if v.get("min_s") is not None:
        out += f" ({secs(v['min_s'])} to {secs(v['max_s'])})"
    n = v.get("sweeps") if unit == "sweeps" else v.get("iterations")
    return out + (f", {n} {unit}" if n is not None else "")


def build():
    conv, acc, warm = load("convergence.json"), load("accuracy.json"), load("warm.json")
    solve, ph, chunks = load("solve.json"), load("phases.json"), load("chunks.json")
    order, mp = load("order.json"), load("map.json")
    V, T = {}, {}
    nets = {n["id"]: n for n in conv["networks"]}

    # ---- machines and versions
    V["sweeps_machine"] = machine_line(conv["meta"])
    V["pytraf_version"] = conv["meta"]["pytraf"]
    tm = solve["meta"]
    V["timing_machine"] = f"{tm['cpu']}, {tm['threads']} threads, {tm['ram_gb']:g} GB RAM"
    V["timing_date"] = {"2026-10": "October 2026"}.get(tm["date"], tm["date"])
    V["timing_pytraf"] = tm["pytraf"]
    V["aequilibrae_version"] = tm["aequilibrae"]

    # ---- convergence ladder: sweeps and exact gap
    for nid, n in nets.items():
        for r in n["ladder"]:
            V[f"sw_{nid}_{gap(r['target'])}"] = str(r["sweeps"])
    rows = []
    for n in conv["networks"]:
        for r in n["ladder"]:
            rows.append(
                [n["name"], gap(r["target"]), sci(r["gap"], 2), r["sweeps"], num(r["paths"])]
            )
    T["convergence"] = details(
        "Numbers for this chart",
        table(["network", "target gap", "exact gap reached", "sweeps", "paths"], rows)
        + "\n\nEach row is a separate solve to the target gap. The per-sweep estimates are in `docs/data/convergence.json`.",
    )
    rows = [
        [n["name"], num(n["zones"]), num(n["nodes"]), num(n["links"]), num(n["od_pairs"])]
        for n in conv["networks"]
    ]
    T["networks"] = table(["network", "zones", "nodes", "links", "OD pairs with demand"], rows)
    for nid, n in nets.items():
        V[f"est_ratio_{nid}"] = f"{n['sweep_gaps'][-1] / n['ladder'][-1]['gap']:.2f}"
    V["repeats_note"] = solve["repeats"]

    # ---- solve times, both solvers
    rows = []
    for r in solve["rows"]:
        py, aq = r["pytraf"], r["aequilibrae"]
        rows.append(
            [
                r["name"],
                gap(r["gap"]),
                solver_cell(py, "sweeps"),
                solver_cell(aq, "iterations"),
                mem(py["peak_rss_mb"]) if py.get("peak_rss_mb") else "not recorded",
            ]
        )
        k = f"{r['id']}_{gap(r['gap'])}"
        V[f"t_{k}"] = secs(py["median_s"])
        V[f"sw_{k}"] = str(py["sweeps"])
        if py.get("peak_rss_mb"):
            V[f"mem_{k}"] = mem(py["peak_rss_mb"])
        if aq:
            V[f"aeq_t_{k}"] = secs(aq["median_s"])
    T["solve"] = table(
        [
            "network",
            "gap",
            "PyTraf: time, median (range), sweeps",
            "AequilibraE: time, median (range), iterations",
            "PyTraf peak memory",
        ],
        rows,
        ["l", "r", "r", "r", "r"],
    )
    T["solve_chart"] = details("Numbers for this chart", "The same as the table above.")

    # ---- phases (one network)
    sec = ph["seconds"]
    total = sum(sec.values())
    names = {
        "initial_assignment": "initial assignment",
        "shortest_paths": "shortest-path searches",
        "flow_updates": "flow updates",
        "sweep_rebuild": "rebuilds between sweeps",
        "gap_checks": "exact gap checks",
    }
    T["phases"] = table(
        ["phase", "time", "share"],
        [[names[k], secs(v), f"{100 * v / total:.0f}%"] for k, v in sec.items()],
    )
    for k, v in sec.items():
        V[f"ph_{k}"] = f"{100 * v / total:.0f}%"
        V[f"phs_{k}"] = secs(v)

    # ---- accuracy
    a = {n["id"]: n for n in acc["networks"]}
    for nid, n in a.items():
        V[f"acc_maxdiff_{nid}"] = (
            f"{n['max_abs_diff']:.2g}" if n["max_abs_diff"] < 1 else num(n["max_abs_diff"])
        )
        V[f"acc_objours_{nid}"] = num(n["objective_ours"], 2)
        V[f"acc_objpub_{nid}"] = num(n["objective_published"], 2)
        V[f"acc_objdiff_{nid}"] = (
            f"{100 * (n['objective_published'] - n['objective_ours']) / n['objective_published']:.4f}%"
        )
        V[f"acc_gap_{nid}"] = gap(n["target_gap"])
        V[f"acc_sweeps_{nid}"] = str(n["sweeps"])
        V[f"acc_over100_{nid}"] = num(n["links_over_100_vehicles"])
        V[f"acc_over1_{nid}"] = num(n["links_over_1_vehicle"])
    rows = [
        [
            n["name"],
            num(n["links"]),
            gap(n["target_gap"]),
            num(n["objective_ours"], 2),
            num(n["objective_published"], 2),
            f"{n['objective_ours'] - n['objective_published']:+,.2f}",
            f"{n['max_abs_diff']:.3g}",
            f"{n['rms_diff']:.3g}",
            f"{num(n['links_over_1_vehicle'])} / {num(n['links_over_100_vehicles'])}",
        ]
        for n in acc["networks"]
    ]
    T["accuracy"] = details(
        "Numbers for this chart",
        table(
            [
                "network",
                "links",
                "gap solved to",
                "objective, PyTraf",
                "objective, published",
                "difference",
                "largest flow difference (veh/h)",
                "rms difference",
                "links over 1 / over 100 veh/h",
            ],
            rows,
        )
        + "\n\nObjective is the Beckmann objective, computed here with the same formula for both flow sets. "
        "Differences are PyTraf minus published.",
    )

    # ---- warm starts (sweeps)
    cols = ["change"]
    for g in warm["gaps"]:
        cols += [f"{gap(g['gap'])} cold", f"{gap(g['gap'])} warm"]
    rows = []
    for i, r in enumerate(warm["gaps"][0]["rows"]):
        row = [r["change"]]
        for g in warm["gaps"]:
            x = g["rows"][i]
            row += [
                x["cold_sweeps"],
                f"**{x['warm_sweeps']}**"
                if x["warm_sweeps"] > x["cold_sweeps"]
                else x["warm_sweeps"],
            ]
        rows.append(row)
    body = (
        "Sweeps to reach the gap. Bold: the warm start needed more sweeps than the cold one.\n\n"
        + table(cols, rows)
    )
    worst = {gap(g["gap"]): max(x["objective_rel_diff"] for x in g["rows"]) for g in warm["gaps"]}
    body += (
        "\n\nCold and warm runs both met the gap in every case. The relative difference between their objectives was at most "
        + ", ".join(f"{sci(v, 1)} at gap {k}" for k, v in worst.items())
        + "."
    )
    T["warm"] = details("Numbers for this chart", body)
    slower = [
        (gap(g["gap"]), x["change"], x["cold_sweeps"], x["warm_sweeps"])
        for g in warm["gaps"]
        for x in g["rows"]
        if x["warm_sweeps"] > x["cold_sweeps"]
    ]
    V["warm_slower"] = (
        "; ".join(f"{c} at {g} ({a} sweeps cold, {b} warm)" for g, c, a, b in slower) or "none"
    )
    V["warm_slower_count"] = str(len(slower))
    V["warm_cases"] = str(sum(len(g["rows"]) for g in warm["gaps"]))
    for g in warm["gaps"]:
        k = gap(g["gap"])
        rs = {x["change"]: x for x in g["rows"]}
        for key, label in (
            ("same", "nothing changed"),
            ("d5", "demand +5%"),
            ("d30", "demand +30%"),
            ("cap", "20 busiest links at half capacity"),
            ("close1", "busiest link closed"),
            ("median", "one median link closed"),
        ):
            x = rs[label]
            V[f"w_{key}_{k}"] = f"{x['cold_sweeps']} to {x['warm_sweeps']}"

    # ---- chunk size
    lab = {1: "1 (sequential sweep)", 0: "automatic (about 1/32 of the origins)"}
    rows = [
        [
            lab.get(r["chunk_size"], str(r["chunk_size"])),
            r["sweeps"],
            secs(r["seconds"]),
            secs(r["phases"]["shortest_paths"]),
            secs(r["phases"]["flow_updates"]),
        ]
        for r in chunks["rows"]
    ]
    T["chunks"] = table(["chunk size", "sweeps", "time", "shortest paths", "flow updates"], rows)
    for r in chunks["sioux_falls"]:
        V[f"chsf_{r['chunk_size']}_sw"] = str(r["sweeps"])

    # ---- origin order
    labels = {
        "fixed": "fixed",
        "alternate": "alternate",
        "largest_gap": "largest gap first",
        "largest_demand": "largest demand first",
        "smallest_demand": "smallest demand first",
        "shuffle": "shuffle",
    }
    rows = []
    for k, label in labels.items():
        row = [label]
        for n in order["networks"]:
            sw = n["sweeps"][k]
            row.append(
                str(sw[0])
                if len(sw) == 1
                else f"{min(sw)} / {int(statistics.median(sw))} / {max(sw)}"
            )
        rows.append(row)
    T["order"] = table(["order"] + [n["name"] for n in order["networks"]], rows)

    # ---- map
    top = sorted(range(len(mp["flow"])), key=lambda i: -mp["flow"][i] / mp["capacity"][i])[:8]
    rows = [
        [
            f"{mp['from'][i] + 1} to {mp['to'][i] + 1}",
            num(mp["flow"][i]),
            num(mp["capacity"][i]),
            f"{mp['flow'][i] / mp['capacity'][i]:.2f}",
        ]
        for i in top
    ]
    over = sum(1 for f, c in zip(mp["flow"], mp["capacity"]) if f > c)
    V["map_links_over"] = num(over)
    V["map_links_drawn"] = num(mp["links_drawn"])
    V["map_links_total"] = num(mp["links_total"])
    V["map_gap"] = gap(mp["gap"])
    T["map"] = details(
        "The eight links with the highest volume/capacity",
        table(["link (from to)", "flow (veh/h)", "capacity (veh/h)", "volume/capacity"], rows)
        + f"\n\n{num(over)} of the {num(mp['links_drawn'])} links with flow carry more than their capacity. "
        f"The solution is at gap {gap(mp['gap'])}.",
    )
    return V, T


def render(text, V, T):
    def v(m):
        key = m.group(1)
        if key not in V:
            sys.exit(f"render.py: no value named {key}")
        return f"<!-- v:{key} -->{V[key]}<!-- /v:{key} -->"

    def t(m):
        key = m.group(1)
        if key not in T:
            sys.exit(f"render.py: no table named {key}")
        return f"<!-- table:{key} -->\n\n{T[key]}\n\n<!-- /table:{key} -->"

    text = re.sub(r"<!-- v:(\w+) -->.*?<!-- /v:\1 -->", v, text)
    return re.sub(r"<!-- table:(\w+) -->.*?<!-- /table:\1 -->", t, text, flags=re.DOTALL)


def main():
    V, T = build()
    old = PAGE.read_text()
    new = render(old, V, T)
    if "--check" in sys.argv:
        sys.exit(
            0
            if old == new
            else "docs/benchmarks.md is out of date: run python benchmarks/render.py"
        )
    if "--list" in sys.argv:
        print("\n".join(f"{k} = {v}" for k, v in sorted(V.items())))
        return
    PAGE.write_text(new)
    print(
        f"updated {PAGE.relative_to(ROOT)}: {len(re.findall('<!-- v:', old))} figures, {len(re.findall('<!-- table:', old))} tables"
    )


if __name__ == "__main__":
    main()
