"""Regenerate the SVG figures of the user guide.

    python tools/make_figures.py

Needs pytraf and the standard library only. Every figure is written four times,
`docs/assets/<name>-<wide|narrow>-<light|dark>.svg`: the docs show the wide drawing on desktop and the narrow one on a
phone (CSS in `docs/stylesheets/guide.css`), and the light or dark one by theme (`#only-light` / `#only-dark`).
The flow figures run the assignments of the "Close the centre" use case, so their numbers are real.
"""

import math
from pathlib import Path

import pytraf

OUT = Path(__file__).resolve().parents[1] / "docs" / "assets"

THEMES = {
    "light": {
        "ink": "#191919",
        "muted": "#666666",
        "road": "#c2c2c2",
        "fill": "#ffffff",
        "closed": "#8a8a8a",
        "accent": "#257de0",
        "bad": "#dc3c3d",
        "ramp": ["#84b9f3", "#338ced", "#1b64be", "#0e3d7e"],
    },
    "dark": {
        "ink": "#efefef",
        "muted": "#9c9c9c",
        "road": "#474747",
        "fill": "#1e2129",
        "closed": "#8a8a8a",
        "accent": "#338ced",
        "bad": "#f06a6b",
        "ramp": ["#1757ac", "#338ced", "#84b9f3", "#cce3fd"],
    },
}
BINS = [0.5, 1.0, 1.5]  # volume/capacity: under 0.5, 0.5 to 1, 1 to 1.5, 1.5 or more
BIN_LABELS = ["under 0.5", "0.5 to 1", "1 to 1.5", "1.5+"]

LINKS = {  # id: (from, to)
    "ring-1": ("home", "ring"),
    "ring-2": ("ring", "work"),
    "centre-1": ("home", "centre"),
    "centre-2": ("centre", "work"),
    "shortcut": ("centre", "ring"),
}
SPEC = {
    "ring-1": (6, 2000),
    "ring-2": (6, 2000),
    "centre-1": (4, 1500),
    "centre-2": (4, 800),
    "shortcut": (1, 1000),
}  # free-flow minutes, capacity

# Two layouts per figure. "wide" fills a desktop text column (about 690 px), "narrow" a phone
# (about 360 px) with text at about the same size, so neither has to be shrunk.
LAYOUTS = {
    "wide": {
        "W": 690,
        "fs": 14,
        "small": 12.5,
        "pill": (74, 28),
        "nodes": {"home": (46, 150), "centre": (345, 52), "ring": (345, 248), "work": (644, 150)},
    },
    "narrow": {
        "W": 360,
        "fs": 13,
        "small": 12,
        "pill": (66, 26),
        "nodes": {"home": (40, 210), "centre": (180, 52), "ring": (180, 368), "work": (320, 210)},
    },
}


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;")


def clip(lay, a, b, margin=4):
    """Point on the pill around node `b` where a line from node `a` enters it."""
    (ax, ay), (bx, by) = a, b
    dx, dy = ax - bx, ay - by
    hw, hh = lay["pill"][0] / 2 + margin, lay["pill"][1] / 2 + margin
    t = min(hw / abs(dx) if dx else math.inf, hh / abs(dy) if dy else math.inf)
    return bx + dx * t, by + dy * t


def arrow(lay, a, b, width, colour, dash=None):
    """A link from node a to node b, with an arrow head sized to the line width."""
    N = lay["nodes"]
    p, q = clip(lay, N[b], N[a]), clip(lay, N[a], N[b])
    ux, uy = q[0] - p[0], q[1] - p[1]
    n = math.hypot(ux, uy)
    ux, uy = ux / n, uy / n
    head = max(10.0, width * 1.6)
    base = (q[0] - ux * head, q[1] - uy * head)
    half = max(5.5, width * 0.9)
    left = (base[0] - uy * half, base[1] + ux * half)
    right = (base[0] + uy * half, base[1] - ux * half)
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (
        f'<line x1="{p[0]:.1f}" y1="{p[1]:.1f}" x2="{base[0]:.1f}" y2="{base[1]:.1f}" '
        f'stroke="{colour}" stroke-width="{width:.1f}"{d}/>'
        f'<polygon points="{q[0]:.1f},{q[1]:.1f} {left[0]:.1f},{left[1]:.1f} {right[0]:.1f},{right[1]:.1f}" '
        f'fill="{colour}"/>'
    )


def text_block(lay, th, lines, x, y, anchor="middle"):
    """Lines of text centred vertically on y: the first in ink, the rest smaller and muted."""
    fs, small = lay["fs"], lay["small"]
    step = small * 1.3
    total = fs * 0.9 + (len(lines) - 1) * step
    y0 = y - total / 2 + fs * 0.8
    out = []
    for i, line in enumerate(lines):
        colour, size = (th["ink"], fs) if i == 0 else (th["muted"], small)
        yy = y0 if i == 0 else y0 + fs * 0.25 + i * step
        out.append(
            f'<text x="{x:.1f}" y="{yy:.1f}" text-anchor="{anchor}" fill="{colour}" '
            f'font-size="{size}">{esc(line)}</text>'
        )
    return "".join(out)


def link_label(lay, th, lid, lines, width=10):
    """Put a label right next to its link, on the side facing away from the middle of the drawing."""
    N = lay["nodes"]
    (ax, ay), (bx, by) = N[LINKS[lid][0]], N[LINKS[lid][1]]
    mx, my = (ax + bx) / 2, (ay + by) / 2
    dx, dy = bx - ax, by - ay
    n = math.hypot(dx, dy)
    nx, ny = -dy / n, dx / n
    cx = sum(x for x, _ in N.values()) / len(N)
    cy = sum(y for _, y in N.values()) / len(N)
    if (mx - cx) * nx + (my - cy) * ny < 0 or (abs(mx - cx) < 1 and nx < 0):
        nx, ny = -nx, -ny
    fs, small = lay["fs"], lay["small"]
    hw = max(len(lines[0]) * fs * 0.56, *(len(line) * small * 0.54 for line in lines[1:])) / 2
    hh = (fs * 0.9 + (len(lines) - 1) * small * 1.3) / 2
    if abs(nx) > 0.95:  # a vertical link: the text sits beside it, not above
        x = mx + nx * (width / 2 + 8)
        return text_block(lay, th, lines, x, my, "start" if nx > 0 else "end")
    d = width / 2 + 5 + hw * abs(nx) + hh * abs(ny)
    return text_block(lay, th, lines, mx + nx * d, my + ny * d)


def pill(lay, th, name, note=None):
    x, y = lay["nodes"][name]
    w, h = lay["pill"]
    s = (
        f'<rect x="{x - w / 2}" y="{y - h / 2}" width="{w}" height="{h}" rx="{h / 2}" '
        f'fill="{th["fill"]}" stroke="{th["ink"]}" stroke-width="1.5"/>'
        f'<text x="{x}" y="{y + lay["fs"] * 0.33:.1f}" text-anchor="middle" fill="{th["ink"]}" '
        f'font-weight="600" font-size="{lay["fs"]}">{name}</text>'
    )
    if note:
        s += (
            f'<text x="{x}" y="{y - h / 2 - 7}" text-anchor="middle" fill="{th["muted"]}" '
            f'font-size="{lay["small"]}">{esc(note)}</text>'
        )
    return s


def svg(title, desc, w, h, body):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'role="img" aria-labelledby="t d" font-family="system-ui, -apple-system, Segoe UI, Roboto, sans-serif">\n'
        f'<title id="t">{esc(title)}</title><desc id="d">{esc(desc)}</desc>\n{body}\n</svg>\n'
    )


def network_figure(lay, th):
    narrow = lay["W"] < 400
    parts = [arrow(lay, a, b, 4, th["road"]) for a, b in LINKS.values()]
    for lid in LINKS:
        t, cap = SPEC[lid]
        lines = [lid, f"{t} min", f"{cap:,} veh/h"] if narrow else [lid, f"{t} min, {cap:,} veh/h"]
        parts.append(link_label(lay, th, lid, lines, 4))
    parts += [pill(lay, th, n) for n in lay["nodes"]]
    H = 420 if narrow else 306
    parts.append(
        f'<text x="{lay["W"] / 2}" y="{H - 8}" text-anchor="middle" fill="{th["muted"]}" '
        f'font-size="{lay["small"]}">3,000 trips from home to work in one hour</text>'
    )
    desc = (
        "Five one-way links. Home connects to ring by ring-1 and to centre by centre-1. Ring connects to "
        "work by ring-2. Centre connects to work by centre-2 and to ring by shortcut. Each link shows its "
        "free-flow time in minutes and its capacity in vehicles per hour."
    )
    return svg("The Home to Work example network", desc, lay["W"], H, "\n".join(parts))


def flow_figure(lay, th, result, title, closed=(), notes=None):
    narrow = lay["W"] < 400
    ids = list(result.links.to_pandas().index)
    flow = dict(zip(ids, result.links.flow))
    voc = dict(zip(ids, result.links.voc))
    scale = 16 / 3000  # px per vehicle
    parts = []
    for lid, (a, b) in LINKS.items():
        if lid in closed:
            parts.append(arrow(lay, a, b, 2, th["closed"], dash="5 4"))
        else:
            k = sum(voc[lid] >= t for t in BINS)
            parts.append(arrow(lay, a, b, max(2.0, flow[lid] * scale), th["ramp"][k]))
    for lid in LINKS:
        if lid in closed:
            lines, w = [lid, "closed"], 2
        else:
            veh = f"{flow[lid]:,.0f} veh"
            lines = (
                [lid, veh, f"v/c {voc[lid]:.2f}"] if narrow else [lid, f"{veh}, v/c {voc[lid]:.2f}"]
            )
            w = max(2.0, flow[lid] * scale)
        parts.append(link_label(lay, th, lid, lines, w))
    notes = notes or {}
    parts += [pill(lay, th, n, notes.get(n)) for n in lay["nodes"]]
    # legend
    W, small = lay["W"], lay["small"]
    ly = 396 if narrow else 292
    parts.append(
        f'<text x="8" y="{ly}" fill="{th["muted"]}" font-size="{small}">volume / capacity</text>'
    )
    x = 8 + (0 if narrow else 124)
    if narrow:
        ly += 22
    for colour, label in zip(th["ramp"], BIN_LABELS):
        parts.append(
            f'<rect x="{x}" y="{ly - 10}" width="16" height="11" rx="2" fill="{colour}"/>'
            f'<text x="{x + 21}" y="{ly}" fill="{th["muted"]}" font-size="{small}">{label}</text>'
        )
        x += 21 + small * 0.56 * len(label) + 14
    ky = ly + 24
    parts.append(
        f'<text x="8" y="{ky}" fill="{th["muted"]}" font-size="{small}">line width = vehicles per hour</text>'
        f'<line x1="{8 + small * 0.56 * 31}" y1="{ky - 4}" x2="{8 + small * 0.56 * 31 + 60}" y2="{ky - 4}" '
        f'stroke="{th["muted"]}" stroke-width="{1000 * scale:.1f}"/>'
        f'<text x="{8 + small * 0.56 * 31 + 68}" y="{ky}" fill="{th["muted"]}" font-size="{small}">1,000</text>'
    )
    H = ky + 12
    desc = (
        title
        + ". Line width shows the flow on each link and colour shows volume over capacity. "
        + " ".join(
            f"{lid}: {flow[lid]:,.0f} vehicles per hour, volume over capacity {voc[lid]:.2f}."
            if lid not in closed
            else f"{lid}: closed."
            for lid in LINKS
        )
    )
    return svg(title, desc, W, H, "\n".join(parts))


def turn_figure(lay, th):
    W, fs, small = lay["W"], lay["fs"], lay["small"]
    narrow = W < 400
    cx, r = W / 2, (52 if narrow else 66)
    cy = 128 if narrow else 120
    m = 12  # margin
    link, ink, muted, acc, bad = th["road"], th["ink"], th["muted"], th["accent"], th["bad"]
    lw = 10
    p = []
    p.append(
        f'<line x1="{m}" y1="{cy}" x2="{cx - r - 14}" y2="{cy}" stroke="{link}" stroke-width="{lw}"/>'
        f'<polygon points="{cx - r},{cy} {cx - r - 18},{cy - 11} {cx - r - 18},{cy + 11}" fill="{link}"/>'
    )
    p.append(
        f'<line x1="{cx + r}" y1="{cy}" x2="{W - m - 18}" y2="{cy}" stroke="{link}" stroke-width="{lw}"/>'
        f'<polygon points="{W - m},{cy} {W - m - 18},{cy - 11} {W - m - 18},{cy + 11}" fill="{link}"/>'
    )
    p.append(
        f'<line x1="{cx}" y1="{cy + r}" x2="{cx}" y2="{cy + r + 30}" stroke="{link}" stroke-width="{lw}"/>'
        f'<polygon points="{cx},{cy + r + 50} {cx - 11},{cy + r + 32} {cx + 11},{cy + r + 32}" fill="{link}"/>'
    )
    p.append(
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{th["fill"]}" stroke="{ink}" stroke-width="1.5"/>'
    )
    p.append(
        f'<text x="{cx}" y="{cy - r - 10}" text-anchor="middle" fill="{muted}" font-size="{small}">node centre</text>'
    )
    p.append(
        f'<path d="M{cx - r + 8} {cy - 12} L{cx + r - 22} {cy - 12}" stroke="{acc}" stroke-width="4" fill="none"/>'
        f'<polygon points="{cx + r - 8},{cy - 12} {cx + r - 24},{cy - 20} {cx + r - 24},{cy - 4}" fill="{acc}"/>'
    )
    p.append(
        f'<path d="M{cx - r + 8} {cy + 12} Q{cx - 8} {cy + 20} {cx} {cy + r - 12}" stroke="{bad}" '
        f'stroke-width="4" stroke-dasharray="6 4" fill="none"/>'
        f'<g stroke="{bad}" stroke-width="4" stroke-linecap="round">'
        f'<line x1="{cx - 30}" y1="{cy + 22}" x2="{cx - 14}" y2="{cy + 38}"/>'
        f'<line x1="{cx - 14}" y1="{cy + 22}" x2="{cx - 30}" y2="{cy + 38}"/></g>'
    )
    p.append(
        f'<text x="{m}" y="{cy - 20}" fill="{ink}" font-size="{fs}">centre-1</text>'
        f'<text x="{m}" y="{cy + 34}" fill="{muted}" font-size="{small}">from link</text>'
    )
    p.append(
        f'<text x="{W - m}" y="{cy - 20}" text-anchor="end" fill="{ink}" font-size="{fs}">centre-2</text>'
        f'<text x="{W - m}" y="{cy + 34}" text-anchor="end" fill="{muted}" font-size="{small}">to link</text>'
    )
    p.append(
        f'<text x="{cx + 22}" y="{cy + r + 22}" fill="{ink}" font-size="{fs}">shortcut</text>'
        f'<text x="{cx + 22}" y="{cy + r + 40}" fill="{muted}" font-size="{small}">to link</text>'
    )
    ky = cy + r + 76
    p.append(
        f'<line x1="{m}" y1="{ky}" x2="{m + 28}" y2="{ky}" stroke="{acc}" stroke-width="4"/>'
        f'<text x="{m + 38}" y="{ky + 5}" fill="{ink}" font-size="{fs}">centre-1 to centre-2 at centre: allowed</text>'
    )
    p.append(
        f'<line x1="{m}" y1="{ky + 28}" x2="{m + 28}" y2="{ky + 28}" stroke="{bad}" stroke-width="4" '
        f'stroke-dasharray="6 4"/>'
        f'<text x="{m + 38}" y="{ky + 33}" fill="{ink}" font-size="{fs}">centre-1 to shortcut at centre: banned</text>'
    )
    desc = (
        "A turn is a from link, a node and a to link. At the node centre, link centre-1 arrives. The turn "
        "onto centre-2 is allowed. The turn onto shortcut is banned, drawn as a dashed red line with a cross."
    )
    return svg("Anatomy of a turn", desc, W, ky + 52, "\n".join(p))


def main():
    import pandas as pd

    links = pd.DataFrame(
        {
            "link_id": list(LINKS),
            "from_node": [a for a, b in LINKS.values()],
            "to_node": [b for a, b in LINKS.values()],
            "free_flow_time": [6.0, 6.0, 4.0, 4.0, 1.0],
            "capacity": [2000, 2000, 1500, 800, 1000],
        }
    )
    trips = pd.DataFrame(
        {"origin": ["home", "home"], "destination": ["work", "centre"], "flow": [3000.0, 150.0]}
    )
    demand = pytraf.Demand.from_table(trips)
    base = pytraf.Network.from_tables(links).assign(demand)
    open_links = links[~links["link_id"].isin(["centre-1", "centre-2", "shortcut"])]
    nodes = pd.DataFrame({"node_id": ["home", "ring", "centre", "work"]})
    closed = pytraf.Network.from_tables(open_links, nodes=nodes).assign(
        demand, unreachable="skip", warm_start=base
    )

    count = 0
    for mode, th in THEMES.items():
        for size, lay in LAYOUTS.items():
            figs = {
                "network": network_figure(lay, th),
                "turn": turn_figure(lay, th),
                "flows-base": flow_figure(lay, th, base, "Flows before the closure"),
                "flows-closed": flow_figure(
                    lay,
                    th,
                    closed,
                    "Flows with the centre closed",
                    closed=("centre-1", "centre-2", "shortcut"),
                    notes={"centre": "150 trips unrouted"},
                ),
            }
            for name, text in figs.items():
                (OUT / f"{name}-{size}-{mode}.svg").write_text(text, encoding="utf-8")
                count += 1
    print("wrote", count, "figures to", OUT)


if __name__ == "__main__":
    main()
