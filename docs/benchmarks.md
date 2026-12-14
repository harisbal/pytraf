# Benchmarks

PyTraf is tested on five public networks from the
[Transportation Networks for Research](https://github.com/bstabler/TransportationNetworks) repository (files in
`data/tntp`). This page answers the questions a user asks first: are the flows right, how long does a solve take, how does
the gap fall, what do warm starts save, and how does it compare with AequilibraE.

Two kinds of numbers are on the page, from two measurements.

- **Counts and results**: sweeps, gaps, flows, objectives, warm-start sweeps and the map. They do not depend on the
  machine. They come from one run of `benchmarks/run.py` with PyTraf <!-- v:pytraf_version -->0.4.0<!-- /v:pytraf_version -->
  on <!-- v:sweeps_machine -->Intel(R) Core(TM) Ultra 7 255H, 16 threads, 30.3 GB RAM, Ubuntu 26.04.1 LTS, Linux 7.0.0-48-generic, 2026-12-14<!-- /v:sweeps_machine -->.
- **Timings and memory**: from an earlier measurement on <!-- v:timing_machine -->Intel Core i7-7700HQ, 8 threads, 15 GB RAM<!-- /v:timing_machine -->
  (<!-- v:timing_date -->October 2026<!-- /v:timing_date -->, the <!-- v:timing_pytraf -->0.3 solver (path tree)<!-- /v:timing_pytraf -->),
  where PyTraf and AequilibraE were timed together. They are not comparable with timings from another machine, and they
  will be repeated for 0.4.0 (`benchmarks/run.py` does it and rewrites the data; see [Reproduce](#reproduce)).

Release builds, default settings (all threads, automatic chunk size), solve time only: the files are read before the
clock starts. [Method](#method) and [Reproduce](#reproduce) are at the end.

<div id="bench-root" markdown="1">

<div class="grid cards bench-stats" markdown>

-   **<!-- v:t_ChicagoSketch_1e-6 -->1.72 s<!-- /v:t_ChicagoSketch_1e-6 -->**

    Chicago Sketch (2,950 links) to gap 1e-6, <!-- v:sw_ChicagoSketch_1e-6 -->22<!-- /v:sw_ChicagoSketch_1e-6 --> sweeps

-   **<!-- v:t_ChicagoRegional_1e-4 -->125 s<!-- /v:t_ChicagoRegional_1e-4 -->**

    Chicago Regional (39,018 links, 2.3 M OD pairs) to gap 1e-4, <!-- v:sw_ChicagoRegional_1e-4 -->31<!-- /v:sw_ChicagoRegional_1e-4 --> sweeps

-   **<!-- v:acc_maxdiff_Anaheim -->0.0001<!-- /v:acc_maxdiff_Anaheim --> veh/h**

    largest link flow difference to the published Anaheim solution

-   **<!-- v:w_median_1e-4 -->11 to 1<!-- /v:w_median_1e-4 --> sweeps**

    on Chicago Sketch to 1e-4 after closing one link: from scratch, then warm

</div>

<figure class="bench-fig" data-chart="map">
<div class="bench-plot" role="img" aria-label="Map of the Chicago Sketch network. Each link is a line whose width follows its flow and whose colour follows its volume over capacity. The busiest links are listed in the table below."><p class="bench-nojs">The map needs JavaScript. The busiest links are listed in the table below.</p></div>
<div class="bench-legend"></div>
<figcaption>Chicago Sketch (933 nodes, <!-- v:map_links_total -->2,950<!-- /v:map_links_total --> links) at its user equilibrium, gap <!-- v:map_gap -->1e-6<!-- /v:map_gap -->. Node coordinates come from the upstream <code>ChicagoSketch_node.tntp</code>. <!-- v:map_links_over -->338<!-- /v:map_links_over --> of the <!-- v:map_links_drawn -->2,921<!-- /v:map_links_drawn --> links with flow carry more than their capacity. Hover a link for its flow.</figcaption>
</figure>

<!-- table:map -->

??? note "The eight links with the highest volume/capacity"

    | link (from to) | flow (veh/h) | capacity (veh/h) | volume/capacity |
    |---|---:|---:|---:|
    | 400 to 587 | 1,211 | 500 | 2.42 |
    | 540 to 583 | 7,137 | 3,000 | 2.38 |
    | 587 to 400 | 1,188 | 500 | 2.38 |
    | 443 to 897 | 1,038 | 500 | 2.08 |
    | 423 to 764 | 1,976 | 1,000 | 1.98 |
    | 764 to 423 | 1,861 | 1,000 | 1.86 |
    | 502 to 632 | 2,591 | 1,500 | 1.73 |
    | 606 to 403 | 2,588 | 1,500 | 1.73 |

    338 of the 2,921 links with flow carry more than their capacity. The solution is at gap 1e-6.

<!-- /table:map -->

## Correctness

*Does it find the published equilibrium?* The test is the link flows and the Beckmann objective against the
`*_flow.tntp` solutions in the TNTP repository, for the four networks that have one. Philadelphia has no
published flow file.

<figure class="bench-fig" data-chart="accuracy">
<div class="bench-controls"></div>
<div class="bench-plot" role="img" aria-label="Scatter plot of PyTraf link flows against the published link flows, one point per link, for the selected network. Points on the diagonal agree. The numbers are in the table below."><p class="bench-nojs">This chart needs JavaScript. The numbers are in the table below.</p></div>
<p class="bench-note"></p>
<figcaption>Each point is one link; a point on the diagonal means the two flows are equal. Select a network above the chart.</figcaption>
</figure>

<!-- table:accuracy -->

??? note "Numbers for this chart"

    | network | links | gap solved to | objective, PyTraf | objective, published | difference | largest flow difference (veh/h) | rms difference | links over 1 / over 100 veh/h |
    |---|---:|---:|---:|---:|---:|---:|---:|---:|
    | Sioux Falls | 76 | 1e-10 | 4,231,335.29 | 4,231,335.29 | +0.00 | 0.000133 | 3.49e-05 | 0 / 0 |
    | Anaheim | 914 | 1e-10 | 1,286,032.17 | 1,286,032.17 | -0.00 | 0.0001 | 7.89e-06 | 0 / 0 |
    | Chicago Sketch | 2,950 | 1e-8 | 16,748,438.60 | 16,748,596.20 | -157.60 | 343 | 23.3 | 1,307 / 29 |
    | Chicago Regional | 39,018 | 1e-5 | 25,845,697.73 | 25,859,850.56 | -14,152.83 | 760 | 48.5 | 27,841 / 1,502 |

    Objective is the Beckmann objective, computed here with the same formula for both flow sets. Differences are PyTraf minus published.

<!-- /table:accuracy -->

| network | zones / nodes / links | result |
|---|---|---|
| Sioux Falls | 24 / 24 / 76 | objective <!-- v:acc_objours_SiouxFalls -->4,231,335.29<!-- /v:acc_objours_SiouxFalls --> against the published <!-- v:acc_objpub_SiouxFalls -->4,231,335.29<!-- /v:acc_objpub_SiouxFalls -->; largest link flow difference <!-- v:acc_maxdiff_SiouxFalls -->0.00013<!-- /v:acc_maxdiff_SiouxFalls --> vehicles/h at gap <!-- v:acc_gap_SiouxFalls -->1e-10<!-- /v:acc_gap_SiouxFalls --> |
| Anaheim | 38 / 416 / 914 | objective <!-- v:acc_objours_Anaheim -->1,286,032.17<!-- /v:acc_objours_Anaheim --> against <!-- v:acc_objpub_Anaheim -->1,286,032.17<!-- /v:acc_objpub_Anaheim -->; largest difference <!-- v:acc_maxdiff_Anaheim -->0.0001<!-- /v:acc_maxdiff_Anaheim --> vehicles/h at gap <!-- v:acc_gap_Anaheim -->1e-10<!-- /v:acc_gap_Anaheim -->. Zones 1-38 are endpoint-only centroids |
| Chicago Sketch | 387 / 933 / 2,950 | our objective <!-- v:acc_objours_ChicagoSketch -->16,748,438.60<!-- /v:acc_objours_ChicagoSketch --> is *lower* than the published <!-- v:acc_objpub_ChicagoSketch -->16,748,596.20<!-- /v:acc_objpub_ChicagoSketch --> (<!-- v:acc_objdiff_ChicagoSketch -->0.0009%<!-- /v:acc_objdiff_ChicagoSketch --> lower): the published file is not fully converged |
| Chicago Regional | 1,790 / 12,982 / 39,018 | our objective <!-- v:acc_objours_ChicagoRegional -->25,845,697.73<!-- /v:acc_objours_ChicagoRegional --> at gap <!-- v:acc_gap_ChicagoRegional -->1e-5<!-- /v:acc_gap_ChicagoRegional --> is *lower* than the published <!-- v:acc_objpub_ChicagoRegional -->25,859,850.56<!-- /v:acc_objpub_ChicagoRegional --> (<!-- v:acc_objdiff_ChicagoRegional -->0.0547%<!-- /v:acc_objdiff_ChicagoRegional --> lower); the largest link flow difference is <!-- v:acc_maxdiff_ChicagoRegional -->760<!-- /v:acc_maxdiff_ChicagoRegional --> vehicles/h |

On Sioux Falls and Anaheim the two solutions are the same to the precision of the published files. On the two Chicago
networks they are not, and the difference is on the published side: a Beckmann objective that is lower at a gap
below 1e-5 means PyTraf is closer to the optimum, and the objective of the published flows is higher than ours at
every gap we tried. We have no independent proof of that beyond the objective. The published Chicago files were
produced by older solvers that stopped at looser gaps, so the *link flows* differ on a few links by hundreds of vehicles
(<!-- v:acc_over100_ChicagoSketch -->29<!-- /v:acc_over100_ChicagoSketch --> of 2,950 links on Chicago Sketch differ by more than 100 vehicles/h). Do not read the
scatter as PyTraf's error on those networks.

Other checks, in the test suite: turn costs against a turn-free model on an expanded graph, two identical classes
against the single-class equilibrium, and closed-form equilibria for tolls, bans, PCE and turn delays.

## Solve times

*How long does a solve take, and how does that compare with AequilibraE?* Median solve times of PyTraf and AequilibraE
at two gaps per network (three on Chicago Regional). The two solvers were timed on the same machine, one after the
other, so each pair is comparable; the times are not comparable with those of another machine.

<figure class="bench-fig" data-chart="solve">
<div class="bench-plot" role="img" aria-label="Dot plot of the median solve time on a log scale for PyTraf and AequilibraE, one row per network and gap. The numbers are in the table below."><p class="bench-nojs">This chart needs JavaScript. The numbers are in the table below.</p></div>
<figcaption>Median solve time per case, PyTraf and AequilibraE, on <!-- v:timing_machine -->Intel Core i7-7700HQ, 8 threads, 15 GB RAM<!-- /v:timing_machine -->. A row without an AequilibraE marker was not run with it.</figcaption>
</figure>

<!-- table:solve -->

| network | gap | PyTraf: time, median (range), sweeps | AequilibraE: time, median (range), iterations | PyTraf peak memory |
|---|---:|---:|---:|---:|
| Sioux Falls | 1e-4 | 10 ms, 14 sweeps | 1.30 s, 118 iterations | not recorded |
| Sioux Falls | 1e-6 | 30 ms, 56 sweeps | 12.5 s, 976 iterations | not recorded |
| Anaheim | 1e-4 | 30 ms, 4 sweeps | 0.30 s, 14 iterations | not recorded |
| Anaheim | 1e-6 | 50 ms, 9 sweeps | 1.40 s, 81 iterations | not recorded |
| Chicago Sketch | 1e-4 | 1.04 s (0.89 s to 1.07 s), 11 sweeps | 10.6 s (10.5 s to 11.1 s), 48 iterations | not recorded |
| Chicago Sketch | 1e-6 | 1.72 s (1.33 s to 1.88 s), 22 sweeps | 115 s (114 s to 117 s), 518 iterations | 36 MB |
| Chicago Regional | 1e-3 | 78.0 s (78.0 s to 79.0 s), 15 sweeps | 61.0 s (60.0 s to 97.0 s), 56 iterations | 1.25 GB |
| Chicago Regional | 1e-4 | 125 s (124 s to 126 s), 31 sweeps | 211 s (207 s to 303 s), 192 iterations | 1.28 GB |
| Chicago Regional | 1e-5 | 287 s (287 s to 289 s), 83 sweeps | 753 s (749 s to 945 s), 697 iterations | 1.38 GB |
| Philadelphia | 1e-4 | 73.0 s, 24 sweeps | not run | 891 MB |

<!-- /table:solve -->

<!-- table:networks -->

| network | zones | nodes | links | OD pairs with demand |
|---|---:|---:|---:|---:|
| Sioux Falls | 24 | 24 | 76 | 528 |
| Anaheim | 38 | 416 | 914 | 1,406 |
| Chicago Sketch | 387 | 933 | 2,950 | 93,513 |
| Chicago Regional | 1,790 | 12,982 | 39,018 | 2,297,945 |
| Philadelphia | 1,525 | 13,389 | 40,003 | 1,151,166 |

<!-- /table:networks -->

### Large networks { #large-networks }

Chicago Regional takes <!-- v:t_ChicagoRegional_1e-5 -->287 s<!-- /v:t_ChicagoRegional_1e-5 --> to reach 1e-5 and
<!-- v:mem_ChicagoRegional_1e-5 -->1.38 GB<!-- /v:mem_ChicagoRegional_1e-5 --> at its peak, because PyTraf keeps the paths, as a
path tree per origin ([decision 0008](design/decisions/0008-path-tree.md)). Philadelphia (1,525 zones, 13,389 nodes, 40,003
links, 1.2 M OD pairs) takes <!-- v:t_Philadelphia_1e-4 -->73 s<!-- /v:t_Philadelphia_1e-4 --> to 1e-4 with
<!-- v:mem_Philadelphia_1e-4 -->0.87 GB<!-- /v:mem_Philadelphia_1e-4 -->. Memory is the peak resident size of the process. Loading is fast:
Chicago Regional's 66 MB trip table is read in under a second. AequilibraE's memory was not measured.

## Convergence

*How does the gap fall?* Gradient projection has a fast start and a tail: each extra digit costs more sweeps than the one
before, though far fewer than Frank-Wolfe needs ([below](#other-experiments)).

<figure class="bench-fig" data-chart="convergence">
<div class="bench-plot" role="img" aria-label="Line chart of the relative gap, on a log scale, against sweeps, with one line per network. Every line falls steadily. The numbers are in the table below."><p class="bench-nojs">This chart needs JavaScript. The numbers are in the table below.</p></div>
<p class="bench-note"></p>
<figcaption>Relative gap against sweeps, five networks. Small networks are solved to 1e-8 and the two large ones to 1e-5.</figcaption>
</figure>

<!-- table:convergence -->

??? note "Numbers for this chart"

    | network | target gap | exact gap reached | sweeps | paths |
    |---|---:|---:|---:|---:|
    | Sioux Falls | 1e-2 | 4.38e-3 | 6 | 605 |
    | Sioux Falls | 1e-3 | 5.54e-4 | 9 | 621 |
    | Sioux Falls | 1e-4 | 8.38e-5 | 14 | 631 |
    | Sioux Falls | 1e-5 | 9.07e-6 | 34 | 639 |
    | Sioux Falls | 1e-6 | 9.49e-7 | 56 | 640 |
    | Sioux Falls | 1e-7 | 9.90e-8 | 78 | 641 |
    | Sioux Falls | 1e-8 | 9.28e-9 | 101 | 647 |
    | Anaheim | 1e-2 | 2.58e-3 | 1 | 1,443 |
    | Anaheim | 1e-3 | 6.68e-5 | 3 | 1,473 |
    | Anaheim | 1e-4 | 1.10e-5 | 4 | 1,471 |
    | Anaheim | 1e-5 | 5.37e-6 | 5 | 1,475 |
    | Anaheim | 1e-6 | 9.12e-7 | 9 | 1,485 |
    | Anaheim | 1e-7 | 6.84e-8 | 22 | 1,507 |
    | Anaheim | 1e-8 | 4.75e-9 | 136 | 1,535 |
    | Chicago Sketch | 1e-2 | 3.14e-3 | 3 | 94,073 |
    | Chicago Sketch | 1e-3 | 7.94e-4 | 5 | 94,465 |
    | Chicago Sketch | 1e-4 | 5.50e-5 | 11 | 95,501 |
    | Chicago Sketch | 1e-5 | 9.57e-6 | 15 | 95,981 |
    | Chicago Sketch | 1e-6 | 9.95e-7 | 22 | 96,675 |
    | Chicago Sketch | 1e-7 | 9.16e-8 | 42 | 97,560 |
    | Chicago Sketch | 1e-8 | 9.15e-9 | 66 | 98,346 |
    | Chicago Regional | 1e-2 | 7.48e-3 | 7 | 2,317,924 |
    | Chicago Regional | 1e-3 | 9.03e-4 | 15 | 2,348,476 |
    | Chicago Regional | 1e-4 | 9.01e-5 | 31 | 2,427,951 |
    | Chicago Regional | 1e-5 | 3.85e-6 | 83 | 2,674,873 |
    | Philadelphia | 1e-2 | 8.80e-3 | 4 | 1,163,154 |
    | Philadelphia | 1e-3 | 8.73e-4 | 11 | 1,184,905 |
    | Philadelphia | 1e-4 | 9.87e-5 | 24 | 1,231,213 |
    | Philadelphia | 1e-5 | 6.68e-6 | 51 | 1,327,835 |

    Each row is a separate solve to the target gap. The per-sweep estimates are in `docs/data/convergence.json`.

<!-- /table:convergence -->

**What the gap is.** `result.diagnostics.sweep_gaps` is a cheap *estimate* made while sweeping: it adds up the excess cost of
each origin at the costs of that moment, so it mixes cost snapshots and is not the exact gap. At the end of the tightest run the last estimate was
<!-- v:est_ratio_ChicagoRegional -->0.19<!-- /v:est_ratio_ChicagoRegional --> of the exact gap on Chicago Regional,
<!-- v:est_ratio_ChicagoSketch -->0.25<!-- /v:est_ratio_ChicagoSketch --> on Chicago Sketch and
<!-- v:est_ratio_Anaheim -->1.21<!-- /v:est_ratio_Anaheim --> on Anaheim, so it can understate or overstate. The exact
gap needs a full set of shortest-path searches, so the solver computes it only once the estimate says it could pass, and stops
on the exact value. The markers are the exact gaps of separate solves, each to its own target; they sit at or just below it,
because the solver stops at the first sweep whose exact gap passes. The result does not record the time of each sweep, so the
chart has no time axis: the early sweeps are much more expensive than the later ones, and time is not proportional to sweeps.

## Warm starts

*What does starting from an earlier solution save?* Sweeps to reach the gap after a change, from scratch (cold) and from
the equilibrium before the change (warm), on Chicago Sketch, through the Python API
(`network.assign(demand, warm_start=earlier_result)`). The earlier equilibrium is solved to the same gap. Pairs that a closure
disconnects are left out (`unreachable="skip"`).

<figure class="bench-fig" data-chart="warm">
<div class="bench-controls"></div>
<div class="bench-plot" role="img" aria-label="Grouped bar chart of the sweeps needed from scratch and from a warm start for eight changes to Chicago Sketch, at the selected gap. The warm start usually needs fewer sweeps; in a few cases it needs more. The numbers are in the table below."><p class="bench-nojs">This chart needs JavaScript. The numbers are in the table below.</p></div>
<p class="bench-note"></p>
<figcaption>Sweeps to reach the gap, cold against warm. Where the warm start is slower the label says so.</figcaption>
</figure>

<!-- table:warm -->

??? note "Numbers for this chart"

    Sweeps to reach the gap. Bold: the warm start needed more sweeps than the cold one.

    | change | 1e-4 cold | 1e-4 warm | 1e-5 cold | 1e-5 warm | 1e-7 cold | 1e-7 warm |
    |---|---:|---:|---:|---:|---:|---:|
    | nothing changed | 11 | 1 | 15 | 1 | 42 | 1 |
    | demand +5% | 12 | 2 | 17 | 5 | 50 | 30 |
    | demand +30% | 15 | 8 | 27 | 19 | 101 | 94 |
    | 20 busiest links at half capacity | 12 | 8 | 22 | 21 | 58 | **103** |
    | one median link closed | 11 | 1 | 14 | 5 | 47 | 20 |
    | busiest link closed | 11 | 3 | 16 | 7 | 48 | 28 |
    | 5 busiest links closed | 13 | 7 | 16 | 15 | 44 | 30 |
    | 20 links closed across the network | 11 | 3 | 14 | 10 | 32 | 24 |

    Cold and warm runs both met the gap in every case. The relative difference between their objectives was at most 1.7e-5 at gap 1e-4, 1.2e-6 at gap 1e-5, 1.3e-8 at gap 1e-7.

<!-- /table:warm -->

A warm start saves most at moderate gaps and after local changes: closing one link takes
<!-- v:w_median_1e-4 -->11 to 1<!-- /v:w_median_1e-4 --> sweeps (cold to warm) at 1e-4. After a large change at a tight gap it can be
slower: with the 20 busiest links at half capacity it needed <!-- v:w_cap_1e-7 -->58 to 103<!-- /v:w_cap_1e-7 --> sweeps at 1e-7. In all,
<!-- v:warm_slower_count -->1<!-- /v:warm_slower_count --> of the <!-- v:warm_cases -->24<!-- /v:warm_cases --> cases (8 changes, 3 gaps)
needed more sweeps warm than cold: <!-- v:warm_slower -->20 busiest links at half capacity at 1e-7 (58 sweeps cold, 103 warm)<!-- /v:warm_slower -->. Time follows the sweeps (on the earlier
measurement). A check on Anaheim at a gap of 1e-9, made earlier with the Rust example and not repeated for this page, found
the Beckmann objectives of cold and warm runs equal to 1e-11 (relative) in every case.

## Where the time goes

*Which part of a sweep is expensive?* Phase times from `result.diagnostics.times` for Chicago Regional at gap 1e-4
(<!-- v:sw_ChicagoRegional_1e-4 -->31<!-- /v:sw_ChicagoRegional_1e-4 --> sweeps), from the earlier measurement. Other networks and
thread counts were not recorded then.

<!-- table:phases -->

| phase | time | share |
|---|---:|---:|
| initial assignment | 2.00 s | 2% |
| shortest-path searches | 58.0 s | 45% |
| flow updates | 59.0 s | 46% |
| rebuilds between sweeps | 4.00 s | 3% |
| exact gap checks | 5.00 s | 4% |

<!-- /table:phases -->

Shortest-path searches (<!-- v:ph_shortest_paths -->45%<!-- /v:ph_shortest_paths -->) and flow updates
(<!-- v:ph_flow_updates -->46%<!-- /v:ph_flow_updates -->) take almost all of it. The searches run in parallel over chunks of origins; the
flow updates are the sequential part of Gauss-Seidel and are the remaining bottleneck.

## Other experiments

These were not rerun for this version unless a line says so. Timings are from the earlier measurement.

### Gradient projection against Frank-Wolfe { #frank-wolfe }

Sioux Falls, sweeps (gradient projection) or iterations (Frank-Wolfe) to reach a relative gap. Not rerun (the Python API has no
Frank-Wolfe option; it is in the Rust API).

| gap | gradient projection | Frank-Wolfe |
|---|---|---|
| 1e-4 | 15 sweeps, 4 ms | 1,063 iterations, 0.46 s |
| 1e-5 | about 30 sweeps | 9,825 iterations, 2.1 s |
| 1e-6 | 54 sweeps, 20 ms | not run |
| 1e-8 | 98 sweeps, 32 ms | not run |

Frank-Wolfe needs about ten times more iterations for every extra digit. Gradient projection's cost grows much more slowly, but
it also has a tail: Anaheim needs <!-- v:sw_Anaheim_1e-6 -->9<!-- /v:sw_Anaheim_1e-6 --> sweeps for 1e-6 and
<!-- v:sw_Anaheim_1e-8 -->136<!-- /v:sw_Anaheim_1e-8 --> for 1e-8 (sweeps measured now).

### Path tree against full paths { #path-tree }

Same machine as the timings above (3 runs for Regional, 5 for Sketch). The full-path storage no longer exists in the code, so
this cannot be repeated.

| case | memory, full paths | memory, path tree | time, full paths | time, path tree |
|---|---|---|---|---|
| Chicago Sketch, 1e-6 | 56 MB | 36 MB | 1.77 s | 1.72 s |
| Chicago Regional, 1e-4 | 3.1 GB | 1.28 GB | 115 s | 125 s |
| Chicago Regional, 1e-5 | 3.2 GB | 1.38 GB | 253 s | 287 s |
| Philadelphia, 1e-4 | 1.87 GB | 0.87 GB | 66 s | 73 s |

The tree uses 35 to 60% less memory. It is up to 14% slower on the large networks and unchanged on Chicago Sketch: walking up
parent links costs more than comparing slices. On Chicago Regional at 1e-5 it also took 83 sweeps against 78, because sums are
now formed in a different order, which changes the rounding and the sweep at which the exact gap check happens to pass; both
end below the target and the objectives agree to 7 digits.

### Chunk size { #chunk-size }

Chicago Regional, gap 1e-3, 8 threads, one run each (earlier measurement).

<!-- table:chunks -->

| chunk size | sweeps | time | shortest paths | flow updates |
|---|---:|---:|---:|---:|
| 1 (sequential sweep) | 13 | 162 s | 115 s | 30.0 s |
| 16 | 15 | 99.0 s | 38.0 s | 39.0 s |
| 64 | 15 | 82.0 s | 27.0 s | 34.0 s |

<!-- /table:chunks -->

Larger chunks need about two more sweeps, because the candidate paths found early are staler, but run about twice as fast. On
small networks the same relative staleness hurts more: Sioux Falls at gap 1e-6 needs <!-- v:chsf_16_sw -->89<!-- /v:chsf_16_sw -->
sweeps with chunk 16 instead of <!-- v:chsf_0_sw -->56<!-- /v:chsf_0_sw --> (sweeps measured now), which is why the default chunk
size is about 1/32 of the number of origins, between 1 and 64.

### Origin order { #origin-order }

Sweeps to reach a gap of 1e-6, measured now; for shuffle, the minimum / median / maximum over five seeds.

<!-- table:order -->

| order | Sioux Falls | Anaheim | Chicago Sketch |
|---|---:|---:|---:|
| fixed | 56 | 9 | 22 |
| alternate | 58 | 21 | 65 |
| largest gap first | 77 | 10 | 17 |
| largest demand first | 35 | 8 | 26 |
| smallest demand first | 92 | 8 | 23 |
| shuffle | 68 / 90 / 126 | 9 / 11 / 18 | 16 / 18 / 27 |

<!-- /table:order -->

No order wins everywhere. Which one is best depends on the network, and the counts depend on exactly when the exact gap check
passes. `alternate` was clearly worst on the two larger networks and `smallest_demand` on Sioux Falls. The default stays `fixed`
until more networks are tested.

### Speed-up from the performance work { #speed-up }

Chicago Regional, per sweep, early sweeps where most OD pairs change, on the earlier machine: about 32 s per sweep at the start,
down to about 12 s with the sequential code improvements and a further 2 to 3 times from parallel shortest paths. Reaching gap
1e-3 took an estimated eight minutes originally and under 90 seconds afterwards.

## Method

- **Two measurements.** *Counts and results* (sweeps, gaps, flows, objectives, the map): one run of `benchmarks/run.py` with
  PyTraf <!-- v:pytraf_version -->0.4.0<!-- /v:pytraf_version --> on <!-- v:sweeps_machine -->Intel(R) Core(TM) Ultra 7 255H, 16 threads, 30.3 GB RAM, Ubuntu 26.04.1 LTS, Linux 7.0.0-48-generic, 2026-12-14<!-- /v:sweeps_machine -->; the
  data files record the machine. *Timings and peak memory*: an earlier measurement on
  <!-- v:timing_machine -->Intel Core i7-7700HQ, 8 threads, 15 GB RAM<!-- /v:timing_machine -->, <!-- v:timing_date -->October 2026<!-- /v:timing_date -->, with the
  <!-- v:timing_pytraf -->0.3 solver (path tree)<!-- /v:timing_pytraf -->, copied into `benchmarks/legacy_timings.json` and from there into
  `docs/data`. `run.py` replaces them when it has clean timings of its own.
- **AequilibraE** <!-- v:aequilibrae_version -->1.7.0, biconjugate Frank-Wolfe (bfw)<!-- /v:aequilibrae_version -->, run one case after another with 8 cores, like
  PyTraf, using its own benchmark loaders (`tests/aeq/benchmarks/conftest.py` in its repository), `max_iter` 1000 and the
  relative gap as the stopping rule. Both report a relative gap. Times are solve times only. Entries are medians and the range
  is the shortest and longest run. Repeats: <!-- v:repeats_note -->PyTraf: 5 for Sioux Falls, Anaheim and Chicago Sketch, 3 for Chicago Regional and Philadelphia. AequilibraE: 1 for Sioux Falls and Anaheim, 4 to 5 for Chicago Sketch and Chicago Regional (3 for Regional at 1e-5)<!-- /v:repeats_note -->. The first AequilibraE run on
  Chicago Regional was much slower than later ones; the median ignores it and the range keeps it.
- **Timing a case.** `run.py` times each solve in a fresh Python process, one at a time, after an untimed warm-up solve for
  the small networks (the first solve in a process also starts the thread pool and the CPU's clocks), and records peak memory as
  `VmHWM` of the process. Before each case it waits for an idle machine and afterwards compares the CPU time of the machine with
  that of the case; a case that other programs disturbed is redone. The page reports medians with the shortest and longest repeat,
  and flags drift between repeats.
- **Gap.** Relative gap as in [How it works](concepts/how-it-works.md#convergence). The gap of a result is exact; the per-sweep
  values of `diagnostics.sweep_gaps` are estimates (see [Convergence](#convergence)).
- **Accuracy.** Published flows are taken in file order and checked against the net file's link order. Objectives are computed with
  the same Beckmann formula for both flow sets.
- **Large networks in charts.** The Chicago Regional scatter shows about 4,000 of its 39,018 links: the 800 with the largest difference
  from the published flow and a seeded random sample of 3,200 others. The tables and the figures in the text use all links.
- **Not covered.** One machine for each measurement and one operating system. No thread-scaling results are published yet (the
  script has the cases). Static, separable BPR delays only.

## Reproduce

```sh
python data/tntp/fetch.py ChicagoRegional Philadelphia   # large networks, and node coordinates
python benchmarks/run.py run convergence accuracy warm order chunks threads   # on a quiet machine; the long cases take most of an hour
python benchmarks/run.py map                             # link flows for the map
python benchmarks/run.py write                           # docs/data/*.json
python benchmarks/render.py                              # tables and figures in this page
```

`run.py` needs only pytraf, NumPy and the standard library. Close other programs first: each case waits for an idle machine and
is redone if something else used the CPU. Raw per-case results are kept in `benchmarks/_cache` (not committed), so an interrupted
run continues where it stopped. The charts read the JSON in `docs/data`; the text between `<!-- v:... -->` and
`<!-- table:... -->` markers is rewritten by `render.py`, so edit the prose around them, not the numbers.

To time AequilibraE as well, create a separate virtual environment, install `aequilibrae` there, and run
`python benchmarks/run.py run aequilibrae --python <venv>/bin/python --tntp-copy <folder>`. It runs a copy of the TNTP files because
its loader writes cache files beside the data. The script `benchmarks/aequilibrae_case.py` has not been run yet.

The Rust examples are still there for the core crates:

```sh
cargo run --release -p pytraf-io --example scale_benchmark -- ChicagoRegional 1e-4 80
cargo run --release -p pytraf-io --example warm_start -- ChicagoSketch 1e-5
cargo run --release -p pytraf-io --example order_benchmark -- SiouxFalls
```

`order_benchmark` takes the folder name under `data/tntp` and a list of gap tolerances. `scale_benchmark` takes the folder name, a
gap, a sweep limit and a chunk size, and reports the phase timings, the number of paths and peak memory.

</div>
