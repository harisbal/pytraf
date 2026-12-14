/* Interactive charts of the benchmarks page. The data is static JSON in docs/data/, written by
   benchmarks/run.py. Plotly.js is loaded from a pinned CDN URL, on this page only. Every chart has
   its numbers as a table on the page, so nothing here is needed to read them. */
(function () {
  "use strict";
  var root = document.getElementById("bench-root");
  if (!root) return;

  var PLOTLY_URL = "https://cdn.jsdelivr.net/npm/plotly.js-basic-dist-min@2.35.2/plotly-basic.min.js";
  var PLOTLY_SRI = "sha384-wQ3lfCxuvLfhHGiSdHF5+e3NZ1zNwEMd8/nII+K7VKChF9llO/OwOcn/aVRkB7az";

  // Categorical slots in fixed order (dataviz palette, validated for light and dark surfaces).
  var SERIES = {
    light: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"],
    dark: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b"]
  };
  var OTHER = { light: "#8f8f8f", dark: "#8a8a8a" };
  // Sequential blue steps for volume/capacity, five bins.
  var RAMP = {
    light: ["#84b9f3", "#519ced", "#257de0", "#1b64be", "#0f4a96"],
    dark: ["#1757ac", "#2370cd", "#338ced", "#6aabf1", "#b6d5f8"]
  };
  var NET_ORDER = ["SiouxFalls", "Anaheim", "ChicagoSketch", "ChicagoRegional", "Philadelphia"];
  var SYMBOLS = ["circle", "square", "diamond", "triangle-up", "cross"];

  var data = {};
  var renderers = [];
  var uid = 0;

  // ---------------------------------------------------------------- helpers

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function dataUrl(name) {
    var base = "..";
    try {
      base = JSON.parse(document.getElementById("__config").textContent).base || "..";
    } catch (e) { /* fall back to the page being one level below the root */ }
    return new URL(base.replace(/\/$/, "") + "/data/" + name, location.href).href;
  }

  function loadJson(name) {
    return fetch(dataUrl(name)).then(function (r) {
      if (!r.ok) throw new Error(name + ": " + r.status);
      return r.json();
    });
  }

  function loadPlotly() {
    return new Promise(function (resolve, reject) {
      if (window.Plotly) return resolve(window.Plotly);
      var s = document.createElement("script");
      s.src = PLOTLY_URL;
      s.integrity = PLOTLY_SRI;
      s.crossOrigin = "anonymous";
      s.onload = function () { resolve(window.Plotly); };
      s.onerror = function () { reject(new Error("could not load Plotly from the CDN")); };
      document.head.appendChild(s);
    });
  }

  function dark() {
    return document.body.getAttribute("data-md-color-scheme") === "slate";
  }

  function rgba(color, alpha) {
    var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(color);
    return m ? "rgba(" + m[1] + "," + m[2] + "," + m[3] + "," + alpha + ")" : color;
  }

  function theme() {
    var mode = dark() ? "dark" : "light";
    var cs = getComputedStyle(root);
    var ink = cs.color;
    var surface = getComputedStyle(document.body).getPropertyValue("--md-default-bg-color").trim() ||
      (mode === "dark" ? "#1f2129" : "#ffffff");
    return {
      mode: mode,
      font: cs.fontFamily,
      ink: ink,
      inkSoft: rgba(ink, 0.7),
      grid: rgba(ink, 0.12),
      axis: rgba(ink, 0.35),
      surface: surface,
      series: SERIES[mode],
      other: OTHER[mode],
      ramp: RAMP[mode]
    };
  }

  function netIndex(id) { return Math.max(0, NET_ORDER.indexOf(id)); }

  function sci(g) {
    // 1e-4 style
    return g.toExponential(0).replace("e-", "e-").replace("e+", "e");
  }

  function secs(s) {
    if (s < 0.001) return (s * 1e6).toFixed(0) + " µs";
    if (s < 0.1) return (s * 1000).toFixed(s < 0.01 ? 1 : 0) + " ms";
    if (s < 10) return s.toFixed(2) + " s";
    if (s < 100) return s.toFixed(1) + " s";
    return Math.round(s).toLocaleString("en") + " s";
  }

  var TIME_TICKS = [1e-3, 1e-2, 1e-1, 1, 10, 100, 1000];
  var TIME_LABELS = ["1 ms", "10 ms", "0.1 s", "1 s", "10 s", "100 s", "1,000 s"];
  var GAP_TICKS = [1e-9, 1e-8, 1e-7, 1e-6, 1e-5, 1e-4, 1e-3, 1e-2, 1e-1, 1];
  var GAP_LABELS = GAP_TICKS.map(function (g) { return sci(g); });

  function narrow() { return root.clientWidth < 560; }

  function base(t, o) {
    o = o || {};
    var axis = function (extra) {
      var a = {
        gridcolor: t.grid, zerolinecolor: t.axis, linecolor: t.axis, tickcolor: t.axis,
        tickfont: { color: t.inkSoft, size: 12 }, titlefont: { color: t.inkSoft, size: 12 },
        automargin: true, fixedrange: true, showline: true, ticks: "outside", ticklen: 4
      };
      for (var k in extra) a[k] = extra[k];
      return a;
    };
    return {
      font: { family: t.font, color: t.ink, size: 13 },
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      margin: o.margin || { l: 8, r: 12, t: 8, b: 8 },
      height: o.height || (narrow() ? 340 : 400),
      dragmode: false,
      hovermode: "closest",
      hoverdistance: 30,
      hoverlabel: { bgcolor: t.surface, bordercolor: t.axis, font: { family: t.font, color: t.ink, size: 13 } },
      legend: { orientation: "h", x: 0, y: -0.22, yanchor: "top", font: { color: t.inkSoft, size: 12 }, bgcolor: "rgba(0,0,0,0)" },
      xaxis: axis(o.x || {}),
      yaxis: axis(o.y || {})
    };
  }

  var CONFIG = { displayModeBar: false, responsive: true, scrollZoom: false, doubleClick: false };

  function figure(name) {
    return root.querySelector('[data-chart="' + name + '"]');
  }

  function plotDiv(fig) {
    var div = fig.querySelector(".bench-plot");
    if (!div.dataset.ready) {
      div.dataset.ready = "1";
      div.textContent = "";
    }
    return div;
  }

  function radios(fig, label, options, initial, onchange) {
    var holder = fig.querySelector(".bench-controls");
    var group = el("div", "bench-radios");
    group.setAttribute("role", "radiogroup");
    group.setAttribute("aria-label", label);
    var name = "bench-radio-" + (++uid);
    options.forEach(function (o) {
      var l = el("label");
      var i = el("input");
      i.type = "radio";
      i.name = name;
      i.value = o.value;
      i.checked = o.value === initial;
      i.addEventListener("change", function () { if (i.checked) onchange(o.value); });
      l.appendChild(i);
      l.appendChild(el("span", null, o.label));
      group.appendChild(l);
    });
    var wrap = el("div", "bench-control");
    wrap.appendChild(el("span", "bench-control-label", label));
    wrap.appendChild(group);
    holder.appendChild(wrap);
  }

  function register(fn) {
    renderers.push(fn);
    fn();
  }

  function wrapLabel(text, width) {
    var words = text.split(" "), lines = [], line = "";
    words.forEach(function (w) {
      if ((line + " " + w).trim().length > width) { lines.push(line); line = w; } else { line = (line + " " + w).trim(); }
    });
    lines.push(line);
    return lines.join("<br>");
  }

  // ---------------------------------------------------------------- 1. gap against sweeps

  function convergence() {
    var fig = figure("convergence");
    if (!fig) return;
    var d = data.convergence;
    function draw() {
      var t = theme();
      var traces = [];
      d.networks.forEach(function (n) {
        var i = netIndex(n.id), color = t.series[i];
        var marker = { color: color, size: 8, symbol: SYMBOLS[i], line: { color: t.surface, width: 2 } };
        traces.push({
          type: "scatter", mode: "lines", name: n.name, legendgroup: n.id,
          x: n.sweep_gaps.map(function (g, k) { return k + 1; }),
          y: n.sweep_gaps,
          line: { color: color, width: 1.5 },
          hovertemplate: "<b>" + n.name + "</b><br>sweep %{x}: estimated gap %{y:.2e}<extra></extra>"
        });
        traces.push({
          type: "scatter", mode: "markers", name: n.name + " (exact check)", legendgroup: n.id, showlegend: false,
          x: n.ladder.map(function (r) { return r.sweeps; }),
          y: n.ladder.map(function (r) { return r.gap; }),
          marker: marker,
          customdata: n.ladder.map(function (r) { return [sci(r.target)]; }),
          hovertemplate: "<b>" + n.name + "</b><br>stopped at sweep %{x} with exact gap %{y:.2e}<br>target %{customdata[0]}<extra></extra>"
        });
      });
      var layout = base(t, {
        x: { title: { text: "sweeps over all origins" }, rangemode: "tozero", tickformat: "," },
        y: { type: "log", tickvals: GAP_TICKS, ticktext: GAP_LABELS, title: { text: "relative gap (log scale)" }, range: [-9.4, 0.3] }
      });
      Plotly.react(plotDiv(fig), traces, layout, CONFIG);
      fig.querySelector(".bench-note").textContent =
        "Lines are the solver's in-sweep estimate of the gap, which mixes cost snapshots and is not the exact gap. " +
        "Markers are the exact gap at which each solve to a target gap stopped (1e-2 and tighter, one per decade).";
    }
    register(draw);
  }

  // ---------------------------------------------------------------- 2. against the published flows

  function accuracy() {
    var fig = figure("accuracy");
    if (!fig) return;
    var d = data.accuracy;
    var current = d.networks[0].id;
    radios(fig, "network", d.networks.map(function (n) { return { value: n.id, label: n.name }; }), current, function (v) {
      current = v;
      draw();
    });
    function draw() {
      var t = theme();
      var n = d.networks.filter(function (x) { return x.id === current; })[0];
      var i = netIndex(n.id), s = n.scatter;
      var max = Math.max.apply(null, s.published.concat(s.ours)) * 1.04;
      var traces = [
        {
          type: "scatter", mode: "lines", x: [0, max], y: [0, max], hoverinfo: "skip", showlegend: false,
          line: { color: t.axis, width: 1 }
        },
        {
          type: "scatter", mode: "markers", name: n.name, showlegend: false,
          x: s.published, y: s.ours,
          marker: { color: t.series[i], size: s.published.length > 1000 ? 5 : 7, opacity: 0.75, symbol: SYMBOLS[i], line: { color: t.surface, width: 0.5 } },
          customdata: s.from.map(function (f, k) {
            return [f + " to " + s.to[k], (s.ours[k] - s.published[k]).toFixed(1)];
          }),
          hovertemplate: "link %{customdata[0]}<br>PyTraf %{y:,.1f}<br>published %{x:,.1f}<br>difference %{customdata[1]}<extra></extra>"
        }
      ];
      var layout = base(t, {
        height: narrow() ? 340 : 420,
        x: { title: { text: "published flow (vehicles/h)" }, range: [0, max], tickformat: "," },
        y: { title: { text: "PyTraf flow (vehicles/h)" }, range: [0, max], tickformat: "," }
      });
      layout.hoverdistance = 40;
      Plotly.react(plotDiv(fig), traces, layout, CONFIG);
      var more = n.thinned_to ? " Showing " + n.thinned_to.toLocaleString("en") + " of " + n.links.toLocaleString("en") +
        " links: the 800 with the largest difference and a random 3,200 of the rest." : "";
      fig.querySelector(".bench-note").textContent = n.name + ": largest difference " +
        n.max_abs_diff.toLocaleString("en", { maximumSignificantDigits: 3 }) + " vehicles/h (link " + n.max_abs_diff_link.join(" to ") +
        "), objective " + Math.round(n.objective_ours).toLocaleString("en") + " against " +
        Math.round(n.objective_published).toLocaleString("en") + " published, solved to gap " + sci(n.target_gap) + "." + more;
    }
    register(draw);
  }

  // ---------------------------------------------------------------- 3. warm against cold

  function warm() {
    var fig = figure("warm");
    if (!fig) return;
    var d = data.warm;
    var current = String(d.gaps[0].gap);
    radios(fig, "gap", d.gaps.map(function (g) { return { value: String(g.gap), label: sci(g.gap) }; }), current, function (v) {
      current = v;
      draw();
    });
    function draw() {
      var t = theme();
      var g = d.gaps.filter(function (x) { return String(x.gap) === current; })[0];
      var rows = g.rows;
      var labels = rows.map(function (r) { return wrapLabel(r.change, narrow() ? 20 : 34); });
      var max = Math.max.apply(null, rows.map(function (r) { return Math.max(r.cold_sweeps, r.warm_sweeps); }));
      function trace(key, name, color) {
        return {
          type: "bar", orientation: "h", name: name, y: labels, x: rows.map(function (r) { return r[key + "_sweeps"]; }),
          marker: { color: color, line: { color: t.surface, width: 2 } },
          text: rows.map(function (r) {
            var v = r[key + "_sweeps"];
            return key === "warm" && r.warm_sweeps > r.cold_sweeps ? v + ", slower" : String(v);
          }),
          textposition: "outside", cliponaxis: false, textfont: { color: t.ink, size: 12 },
          customdata: rows.map(function (r) { return [r.change, r.cold_sweeps, r.warm_sweeps]; }),
          hovertemplate: "<b>%{customdata[0]}</b><br>" + name + ": %{x} sweeps<br>cold " +
            "%{customdata[1]}, warm %{customdata[2]} sweeps<extra></extra>"
        };
      }
      var layout = base(t, {
        height: 120 + rows.length * (narrow() ? 52 : 46),
        x: { title: { text: "sweeps to reach gap " + sci(g.gap) }, range: [0, max * 1.3] },
        y: { autorange: "reversed", showline: false, ticks: "" }
      });
      layout.barmode = "group";
      layout.bargap = 0.3;
      layout.bargroupgap = 0.1;
      layout.legend.y = -0.2;
      Plotly.react(plotDiv(fig), [trace("cold", "cold start", t.other), trace("warm", "warm start", t.series[0])], layout, CONFIG);
    }
    register(draw);
  }

  // ---------------------------------------------------------------- 4. solve times, both solvers

  function solve() {
    var fig = figure("solve");
    if (!fig) return;
    var d = data.solve;
    register(function () {
      var t = theme();
      var rows = d.rows;
      var labels = rows.map(function (r) { return r.name + ", " + sci(r.gap); });
      var line = { x: [], y: [] };
      rows.forEach(function (r, k) {
        if (r.aequilibrae) { line.x.push(r.aequilibrae.median_s, r.pytraf.median_s, null); line.y.push(labels[k], labels[k], null); }
      });
      function range(v) { return v.min_s == null ? "" : "<br>range " + secs(v.min_s) + " to " + secs(v.max_s); }
      function pts(key, name, color, symbol, unit) {
        var idx = [];
        rows.forEach(function (r, k) { if (r[key]) idx.push(k); });
        return {
          type: "scatter", mode: "markers", name: name,
          x: idx.map(function (k) { return rows[k][key].median_s; }),
          y: idx.map(function (k) { return labels[k]; }),
          marker: { color: color, size: 10, symbol: symbol, line: { color: t.surface, width: 2 } },
          customdata: idx.map(function (k) {
            var v = rows[k][key];
            var n = key === "pytraf" ? v.sweeps : v.iterations;
            return [secs(v.median_s), n == null ? "" : "<br>" + n + " " + unit, range(v),
              v.peak_rss_mb ? "<br>peak memory " + (v.peak_rss_mb >= 1000 ? (v.peak_rss_mb / 1024).toFixed(2) + " GB" : Math.round(v.peak_rss_mb) + " MB") : ""];
          }),
          hovertemplate: "<b>" + name + "</b><br>%{y}<br>median %{customdata[0]}%{customdata[1]}%{customdata[2]}%{customdata[3]}<extra></extra>"
        };
      }
      var traces = [
        { type: "scatter", mode: "lines", x: line.x, y: line.y, line: { color: t.axis, width: 2 }, hoverinfo: "skip", showlegend: false },
        pts("pytraf", "PyTraf", t.series[0], "circle", "sweeps"),
        pts("aequilibrae", "AequilibraE", t.series[1], "diamond", "iterations")
      ];
      var layout = base(t, {
        height: 120 + rows.length * (narrow() ? 38 : 34),
        x: { type: "log", tickvals: TIME_TICKS, ticktext: TIME_LABELS, title: { text: "solve time, median (log scale)" } },
        y: { autorange: "reversed", showline: false, ticks: "", type: "category" }
      });
      Plotly.react(plotDiv(fig), traces, layout, CONFIG);
    });
  }

  // ---------------------------------------------------------------- the map (plain SVG)

  function map() {
    var fig = figure("map");
    if (!fig) return;
    var m = data.map;
    var NS = "http://www.w3.org/2000/svg";
    var maxFlow = Math.max.apply(null, m.flow);
    var bins = [0.5, 0.8, 1.0, 1.2];
    function binOf(vc) { var b = 0; while (b < bins.length && vc >= bins[b]) b++; return b; }
    var order = m.flow.map(function (f, i) { return i; }).sort(function (a, b) { return m.flow[a] - m.flow[b]; });
    var tip = el("div", "bench-tip");
    tip.hidden = true;
    var plot = plotDiv(fig);
    plot.classList.add("bench-map");
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "-6 -6 " + (m.width + 12) + " " + (m.height + 12));
    svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
    svg.setAttribute("focusable", "false");
    var shown = document.createElementNS(NS, "g");
    var hits = document.createElementNS(NS, "g");
    svg.appendChild(shown);
    svg.appendChild(hits);
    var paths = [];
    var off = 1.1;
    order.forEach(function (i) {
      var a = m.from[i], b = m.to[i];
      var x1 = m.x[a], y1 = m.height - m.y[a], x2 = m.x[b], y2 = m.height - m.y[b];
      var dx = x2 - x1, dy = y2 - y1, len = Math.sqrt(dx * dx + dy * dy) || 1;
      var ox = dy / len * off, oy = -dx / len * off; // drive on the right
      var pts = [x1 + ox, y1 + oy, x2 + ox, y2 + oy];
      var line = document.createElementNS(NS, "line");
      line.setAttribute("x1", pts[0].toFixed(1)); line.setAttribute("y1", pts[1].toFixed(1));
      line.setAttribute("x2", pts[2].toFixed(1)); line.setAttribute("y2", pts[3].toFixed(1));
      var w = 0.6 + 4.4 * Math.sqrt(m.flow[i] / maxFlow);
      line.setAttribute("stroke-width", w.toFixed(2));
      line.setAttribute("stroke-linecap", "round");
      line.setAttribute("vector-effect", "non-scaling-stroke");
      shown.appendChild(line);
      paths.push({ line: line, bin: binOf(m.flow[i] / m.capacity[i]) });
      var hit = document.createElementNS(NS, "line");
      ["x1", "y1", "x2", "y2"].forEach(function (k) { hit.setAttribute(k, line.getAttribute(k)); });
      hit.setAttribute("class", "bench-hit");
      hit.setAttribute("vector-effect", "non-scaling-stroke");
      hit.addEventListener("pointerenter", function (ev) { show(i, ev); });
      hit.addEventListener("pointermove", function (ev) { place(ev); });
      hit.addEventListener("pointerleave", function () { tip.hidden = true; });
      hits.appendChild(hit);
    });
    plot.appendChild(svg);
    plot.appendChild(tip);
    function place(ev) {
      var r = plot.getBoundingClientRect();
      var x = ev.clientX - r.left + 12, y = ev.clientY - r.top + 12;
      tip.style.left = Math.min(x, r.width - tip.offsetWidth - 4) + "px";
      tip.style.top = Math.max(0, Math.min(y, r.height - tip.offsetHeight - 4)) + "px";
    }
    function show(i, ev) {
      var vc = m.flow[i] / m.capacity[i];
      tip.textContent = "";
      var s = el("strong", null, "link " + (m.from[i] + 1) + " to " + (m.to[i] + 1));
      tip.appendChild(s);
      tip.appendChild(el("div", null, m.flow[i].toLocaleString("en") + " vehicles/h on capacity " + m.capacity[i].toLocaleString("en")));
      tip.appendChild(el("div", null, "volume/capacity " + vc.toFixed(2)));
      tip.hidden = false;
      place(ev);
    }
    // legend
    var legend = fig.querySelector(".bench-legend");
    var labels = ["under 0.5", "0.5 to 0.8", "0.8 to 1.0", "1.0 to 1.2", "over 1.2"];
    var swatches = labels.map(function (l) {
      var item = el("span", "bench-key");
      var sw = el("i");
      item.appendChild(sw);
      item.appendChild(document.createTextNode(l));
      legend.appendChild(item);
      return sw;
    });
    legend.insertBefore(el("span", "bench-key-title", "volume / capacity"), legend.firstChild);
    legend.appendChild(el("span", "bench-key-note", "Line width follows the flow. Both directions are drawn, each offset to its right."));
    register(function () {
      var t = theme();
      paths.forEach(function (p) { p.line.setAttribute("stroke", t.ramp[p.bin]); });
      swatches.forEach(function (sw, k) { sw.style.background = t.ramp[k]; });
    });
  }

  // ---------------------------------------------------------------- start

  function fail(message) {
    root.querySelectorAll(".bench-nojs").forEach(function (p) {
      p.textContent = "The charts could not be loaded (" + message + "). The numbers are in the tables below.";
    });
  }

  var names = ["convergence", "accuracy", "warm", "solve", "map"];
  Promise.all([loadPlotly()].concat(names.map(function (n) { return loadJson(n + ".json"); })))
    .then(function (res) {
      names.forEach(function (n, i) { data[n] = res[i + 1]; });
      map();
      convergence();
      accuracy();
      warm();
      solve();
      var rerender = function () { renderers.forEach(function (fn) { fn(); }); };
      new MutationObserver(function () { setTimeout(rerender, 30); })
        .observe(document.body, { attributes: true, attributeFilter: ["data-md-color-scheme"] });
      var wide = narrow();
      window.addEventListener("resize", function () {
        if (narrow() !== wide) { wide = narrow(); rerender(); }
      });
    })
    .catch(function (e) { fail(e.message); });
})();
