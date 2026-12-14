# 0014. Warm starts: keep the paths that still work, reassign the rest

*Amended by [0005](0005-python-api.md): `link_map` is removed; links of the two networks are matched by id.*

**Decision.** `assign(..., warm_start=result)` starts from the paths of an earlier result instead of from an
all-or-nothing assignment.

1. Every earlier path is checked against the current network. It is kept only if all its links exist, the class
   may use them and every turn between them is allowed.
2. The flows of each OD pair are scaled to its current demand.
3. The kept flows are loaded and the network is priced with them. The trips of dropped paths, and of new OD
   pairs, go all-or-nothing on the cheapest path at those costs.
4. The usual sweeps run until the gap is met.

When the links of the two networks differ, `link_map` gives the new id of each earlier link (-1 if removed).
Nodes need no map, because a path's ends follow from its links.

**Why.**

- The result cannot be wrong, only slower to reach. A kept path has been checked end to end, flows always add up to
  the current demand, and the gap is measured as before. Even a wrong `link_map` only costs sweeps.
- The check is cheap. Paths are a tree with parents stored before children ([0008](0008-path-tree.md)), so one
  pass over the steps decides every path: a step survives if its parent did and its link and turn are allowed.
- For the stranded trips, three rules were compared on Anaheim and Chicago Sketch: the cheapest path at loaded
  costs, the cheapest path at free-flow costs, and spreading them over the pair's remaining paths. They were within a
  few sweeps of each other and none won everywhere. Loaded costs need one extra pass over the kept paths, account for
  the traffic already there, and also serve pairs that lost every path.
- Without a `link_map`, networks whose links differ are an error: ids would silently mean other roads.

**Consequences.**

- A warm start saves most at moderate gaps and after local changes, and is not always faster: see the
  [benchmarks](../../benchmarks.md#warm-starts).
- The result depends on the start within the gap tolerance, so two runs that stop at `1e-4` from different starts
  differ a little on each link.
- `diagnostics.warm_start` reports how many paths were kept and how many trips were reassigned.
