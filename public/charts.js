/* Charts: drawn in the browser from the audit's own numbers (no libraries, no network).
   Charts.extract(report) -> small JSON object (what gets saved to the dashboard)
   Charts.render(data)    -> HTML string of chart cards, each with a plain-language caption. */
(function () {
  const esc = (v) => String(v ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const isNum = (v) => typeof v === "number" && isFinite(v);
  const num = (v, d = 1) => !isNum(v) ? "—" : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : String(+v.toFixed(d));
  const sgn = (v, d = 2) => !isNum(v) ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d);
  const niceStep = (m) => { const p = Math.pow(10, Math.floor(Math.log10(m || 1))), f = m / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p; };

  const bl = (b) => String(b).replace(/-inf$/i, "+") + "%";
  // ---------------------------------------------------------------- extract
  function extract(r) {
    const sn = r.stratified_null || {}, ct = r.catalog_tests || {}, d = { v: 1 };
    const wg = sn.whole_gated || {};
    if (wg.lt100) d.head = ["lt100", "lt98", "lt97.75"].filter((k) => wg[k]).map((k) => {
      const x = wg[k]; return { k, o: x.observed, m: x.null_mean, s: x.null_sd, z: x.z };
    });
    d.groups = sn.gated_groups ?? sn.groups;
    if (Array.isArray(sn.bands)) d.bands = sn.bands.map((b) => ({ b: b.band_pct, o: b.observed_gated ?? b.observed, m: b.null_mean_gated ?? b.null_mean, s: b.null_sd }));
    const cc = sn.cumulative_crossings_T15;
    if (cc && Array.isArray(cc.curve) && cc.curve.length) {
      const c = cc.curve, step = Math.max(1, Math.ceil(c.length / 60));
      d.cum = c.filter((_, i) => i % step === 0 || i === c.length - 1).map((p) => [p.seed_index, p.observed_cum_below100, p.null_mean, p.null_sd]);
      d.cumz = { peak: cc.peak_z, final: cc.final_z };
    }
    const gl = sn.per_game_lt100;
    if (gl) d.pergame = Object.keys(gl).map((g) => { const x = gl[g].lt100 || {}; return { g, o: x.observed, m: x.null_mean, s: x.null_sd, z: x.z }; });
    const fp = (sn.fisher_combined_T17 || {}).all_games;
    if (fp && fp.per_game_p_normal_approx) d.fisher = { p: fp.per_game_p_normal_approx, chi2: fp.chi2, fp: fp.p };
    const t20 = ct.T20_stopping_rules;
    if (t20 && t20.rules) d.stop = { obs: (t20.observed || {}).below100, m: t20.stratified_null_below100_mean,
      rules: Object.keys(t20.rules).map((k) => [k, t20.rules[k].below100]) };
    if (Array.isArray(sn.decile)) {
      const ds = sn.decile.filter((x) => x.qualifying_groups > 0 && x.lt100);
      if (ds.length >= 3) d.stage = ds.map((x) => ({ i: x.slice + 1, o: x.lt100.observed, m: x.lt100.null_mean, s: x.lt100.null_sd }));
    }
    const t23 = ct.T23_stake_weighting, t26 = ct.T26_hour_dow;
    d.conf = {};
    if (t26 && t26.hour_of_day_utc) d.conf.hour = t26.hour_of_day_utc.share_of_gap_explained_pct;
    if (t26 && t26.day_of_week_utc) d.conf.dow = t26.day_of_week_utc.share_of_gap_explained_pct;
    if (t23) { d.conf.top = t23.top_amount_decile_rtp_pct; d.conf.rest = t23.rest_rtp_pct; d.conf.ratio = t23.second_to_first_stake_ratio; }
    const t31 = ct.T31_nonce_completeness;
    if (t31) d.nonce = { rows: t31.seeded_rows, miss: t31.interior_missing_nonces, pairs: t31.seed_pairs, gaps: t31.pairs_with_gaps, cov: t31.coverage,
      o: (t31.sensitivity || {}).observed_below100_groups, hi: (t31.sensitivity || {}).if_missing_all_losses };
    const t32 = ct.T32_seed_pairing;
    if (t32) d.pair = { c: t32.client_seeds, s: t32.server_seeds, mid: t32.mid_server_seed_client_changes, multi: t32.server_seeds_with_multiple_clients, one: t32.exact_1_to_1 };
    const t33 = ct.T33_gc_slice;
    if (t33 && t33.status === "ok" && t33.gated_lt100) { const x = t33.gated_lt100; d.gc = { o: x.observed, m: x.null_mean, s: x.null_sd, z: x.z }; }
    const t35 = ct.T35_account_vs_stated_edge;
    if (t35) d.edge = { z: t35.z, exp: t35.expected_loss_sc, act: t35.actual_loss_sc, games: (t35.per_game || []).map((g) => [g.game, g.z_vs_stated, g.rtp_pct, g.stated_rtp_pct]) };
    const t48 = ct.T48_seed_end_truncation;
    if (t48 && t48.observed) d.trim = { full: t48.observed.below100, l10: (t48.trim_last_10_bets || {}).below100, p10: (t48.trim_last_10pct || {}).below100, m: t48.stratified_null_below100_mean };
    return d;
  }

  // ---------------------------------------------------------------- drawing helpers
  function frame(o) {
    const w = 640, h = o.h || 270, l = 48, r = 14, t = 16, b = o.b || 44;
    let lo = o.ymin, hi = o.ymax; const step = niceStep((hi - lo) / 4 || 1);
    lo = Math.floor(lo / step + 1e-9) * step; hi = Math.ceil(hi / step - 1e-9) * step; if (hi === lo) hi = lo + step;
    const y = (v) => t + (h - t - b) * (1 - (v - lo) / (hi - lo));
    let g = "";
    for (let v = lo; v <= hi + step / 2; v += step)
      g += `<line class="grid" x1="${l}" x2="${w - r}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/><text class="cm" x="${l - 6}" y="${(y(v) + 4).toFixed(1)}" text-anchor="end">${num(v, 2)}</text>`;
    if (o.ylabel) g += `<text class="cm" transform="rotate(-90)" x="${-(t + (h - t - b) / 2)}" y="12" text-anchor="middle">${esc(o.ylabel)}</text>`;
    return { w, h, l, r, t, b, y, lo, hi, g };
  }
  const svg = (f, inner, label) => `<svg viewBox="0 0 ${f.w} ${f.h}" role="img" aria-label="${esc(label)}">${f.g}${inner}</svg>`;
  function catLabel(txt, x, y) {
    const s = String(txt); const words = s.split(/\s+/);
    if (s.length <= 11 || words.length < 2) return `<text class="cm" x="${x}" y="${y}" text-anchor="middle">${esc(s)}</text>`;
    let best = 1, bd = 1e9; for (let i = 1; i < words.length; i++) { const dd = Math.abs(words.slice(0, i).join(" ").length - words.slice(i).join(" ").length); if (dd < bd) { bd = dd; best = i; } }
    return `<text class="cm" x="${x}" y="${y}" text-anchor="middle"><tspan x="${x}">${esc(words.slice(0, best).join(" "))}</tspan><tspan x="${x}" dy="13">${esc(words.slice(best).join(" "))}</tspan></text>`;
  }
  const legend = (items) => `<div class="legend">${items.map(([c, t]) => `<span><i class="sw ${c}"></i>${esc(t)}</span>`).join("")}</div>`;

  // red (yours) next to blue (expected by chance) bars, with the typical range as a whisker
  function pairChart(cats, obs, exp, sd, o) {
    o = o || {}; const n = cats.length;
    const top = Math.max(...obs, ...exp.map((e, i) => e + (sd && sd[i] || 0))) * 1.15 || 1;
    const f = frame({ ymin: 0, ymax: top, ylabel: o.ylabel });
    const slot = (f.w - f.l - f.r) / n, bw = Math.min(34, slot * 0.38); let s = "";
    cats.forEach((c, i) => {
      const cx = f.l + slot * (i + 0.5), y0 = f.y(0);
      const bar = (x, v, cls) => `<rect class="${cls}" x="${x.toFixed(1)}" y="${f.y(v).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(0, y0 - f.y(v)).toFixed(1)}" rx="3"/>`;
      s += `<g><title>${esc(c)}: yours ${num(obs[i])}, expected by chance ${num(exp[i])}${sd ? " (typically " + num(Math.max(0, exp[i] - sd[i])) + " to " + num(exp[i] + sd[i]) + ")" : ""}</title>`;
      s += bar(cx - bw - 1, obs[i], "o") + bar(cx + 1, exp[i], "e");
      if (sd && sd[i]) { const wx = cx + 1 + bw / 2; s += `<line class="wh" x1="${wx}" x2="${wx}" y1="${f.y(Math.max(0, exp[i] - sd[i])).toFixed(1)}" y2="${f.y(exp[i] + sd[i]).toFixed(1)}"/>`; }
      if (o.labels !== false) s += `<text class="ct" x="${(cx - bw / 2 - 1).toFixed(1)}" y="${(f.y(obs[i]) - 4).toFixed(1)}" text-anchor="middle">${num(obs[i])}</text>` +
        `<text class="cm" x="${(cx + bw / 2 + 1).toFixed(1)}" y="${(f.y(exp[i] + (sd && sd[i] || 0)) - 4).toFixed(1)}" text-anchor="middle">${num(exp[i])}</text>`;
      s += `</g>` + catLabel(c, cx.toFixed(1), f.h - f.b + 16);
    });
    return legend([["o", o.you || "Yours"], ["e", "Expected by chance (line = typical range)"]]) + svg(f, s, o.label || "Yours versus expected by chance");
  }

  // plain bars, optional dashed reference lines; vals may be negative (z-scores)
  function barChart(cats, vals, o) {
    o = o || {}; const n = cats.length, refs = o.refs || [];
    const all = vals.concat(refs.map((r) => r.v), o.zero === false ? [] : [0]);
    const f = frame({ ymin: Math.min(...all, 0) * 1.15, ymax: Math.max(...all) * 1.15 || 1, ylabel: o.ylabel, b: o.b });
    const slot = (f.w - f.l - f.r) / n, bw = Math.min(54, slot * 0.6); let s = "";
    const y0 = f.y(0);
    refs.forEach((r) => { s += `<line class="ref ${r.cls || ""}" x1="${f.l}" x2="${f.w - f.r}" y1="${f.y(r.v).toFixed(1)}" y2="${f.y(r.v).toFixed(1)}"/>`; });
    cats.forEach((c, i) => {
      const cx = f.l + slot * (i + 0.5), v = vals[i], yv = f.y(v), cls = (o.cls && o.cls[i]) || "e";
      s += `<g><title>${esc(o.tips ? o.tips[i] : c + ": " + num(v, 2))}</title><rect class="${cls}" x="${(cx - bw / 2).toFixed(1)}" y="${Math.min(y0, yv).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.abs(y0 - yv).toFixed(1)}" rx="3"/></g>` +
        `<text class="ct" x="${cx.toFixed(1)}" y="${(v >= 0 ? yv - 4 : yv + 13).toFixed(1)}" text-anchor="middle">${esc(o.fmt ? o.fmt(v, i) : num(v, 2))}</text>`;
      s += catLabel(c, cx.toFixed(1), f.h - f.b + 16);
    });
    if (o.zero !== false) s += `<line class="axis" x1="${f.l}" x2="${f.w - f.r}" y1="${y0.toFixed(1)}" y2="${y0.toFixed(1)}"/>`;
    const lg = refs.filter((r) => r.label).map((r) => [r.cls || "r", r.label]);
    return (lg.length ? legend(lg) : "") + svg(f, s, o.label || "Bar chart");
  }

  function lineChart(pts, o) { // pts: [x, observed, mean, sd]
    const xs = pts.map((p) => p[0]), x0 = Math.min(...xs), x1 = Math.max(...xs);
    const top = Math.max(...pts.map((p) => Math.max(p[1], p[2] + 2 * p[3]))) * 1.1 || 1;
    const f = frame({ ymin: 0, ymax: top, ylabel: o.ylabel, b: 40 });
    const X = (v) => f.l + (f.w - f.l - f.r) * ((v - x0) / (x1 - x0 || 1));
    let s = "";
    const up = pts.map((p) => `${X(p[0]).toFixed(1)},${f.y(p[2] + 2 * p[3]).toFixed(1)}`), dn = pts.slice().reverse().map((p) => `${X(p[0]).toFixed(1)},${f.y(Math.max(0, p[2] - 2 * p[3])).toFixed(1)}`);
    s += `<polygon class="band" points="${up.concat(dn).join(" ")}"/>`;
    s += `<polyline class="ln e" points="${pts.map((p) => `${X(p[0]).toFixed(1)},${f.y(p[2]).toFixed(1)}`).join(" ")}"/>`;
    s += `<polyline class="ln o" points="${pts.map((p) => `${X(p[0]).toFixed(1)},${f.y(p[1]).toFixed(1)}`).join(" ")}"/>`;
    const last = pts[pts.length - 1];
    s += `<circle class="o" cx="${X(last[0]).toFixed(1)}" cy="${f.y(last[1]).toFixed(1)}" r="4"/>`;
    for (let i = 0; i <= 4; i++) { const v = x0 + ((x1 - x0) * i) / 4; s += `<text class="cm" x="${X(v).toFixed(1)}" y="${f.h - f.b + 16}" text-anchor="middle">${Math.round(v)}</text>`; }
    s += `<text class="cm" x="${(f.l + f.w - f.r) / 2}" y="${f.h - 6}" text-anchor="middle">${esc(o.xlabel)}</text>`;
    return legend([["o", "Yours"], ["e", "Expected by chance"], ["b", "Typical range"]]) + svg(f, s, o.label);
  }

  const zWords = (z, what) => !isNum(z) ? "" : Math.abs(z) < 2
    ? "That is within the normal range for fair dealing."
    : z > 0 ? `That is higher than fair dealing usually produces (${what}).` : `That is lower than fair dealing usually produces (${what}).`;
  const card = (title, how, body, take, lab) => `<figure class="chart"><h3>${esc(title)}</h3><p class="how">${how}</p>${body}${take ? `<p class="take"><b>${lab || "Your result"}:</b> ${take}</p>` : ""}</figure>`;
  const tile = (items) => `<div class="tiles">${items.map(([k, v]) => `<div><b>${esc(v)}</b><span>${esc(k)}</span></div>`).join("")}</div>`;

  // ---------------------------------------------------------------- render
  function render(d) {
    if (!d || !d.v) return '<p class="hint">No chart data is available for this record.</p>';
    const out = [], G = d.groups;
    const note = d.note || (d.partial ? "This is an older record. Only its headline summary was saved, so just the charts that summary supports are shown. Run the audit again on your archive to get the full set." : "");
    if (note) out.push(`<p class="note">${esc(note)}</p>`);
    if (d.head && d.head.length) {
      const nm = { lt100: "Lost money overall (below 100%)", lt98: "Below 98%", "lt97.75": "Below 97.75%" };
      const h = d.head[0];
      out.push(card("How many of your seed groups lost money?",
        "A seed group is all your bets under one server seed. Each pair compares your count (red) with what fair dealing usually gives (blue).",
        pairChart(d.head.map((x) => nm[x.k]), d.head.map((x) => x.o), d.head.map((x) => x.m), d.head.map((x) => x.s), { ylabel: "Seed groups", label: "Seed groups below each return level, yours versus expected" }),
        `${num(h.o, 0)} of ${num(G, 0)} seed groups lost money. Fair dealing usually gives about ${num(h.m)} (typically ${num(h.m - h.s)} to ${num(h.m + h.s)}). ${zWords(h.z, "z = " + sgn(h.z))}`));
    }
    if (d.bands && d.bands.length) {
      out.push(card("Where do your seed groups land?",
        "Seed groups sorted by return rate (RTP, the share of money wagered that came back). Red bars far from the blue ones are the ranges that look unusual.",
        pairChart(d.bands.map((b) => bl(b.b)), d.bands.map((b) => b.o), d.bands.map((b) => b.m), d.bands.map((b) => b.s), { ylabel: "Seed groups", labels: d.bands.length <= 6, label: "Seed groups by return band" }),
        (() => { const bg = d.bands.reduce((a, b) => (Math.abs(b.o - b.m) > Math.abs(a.o - a.m) ? b : a)); return `The biggest gap is the ${bl(bg.b)} range: ${num(bg.o, 0)} seed groups versus about ${num(bg.m)} expected.`; })()));
      const chi = d.bands.map((b) => (b.m > 0 ? ((b.o - b.m) ** 2) / b.m : 0));
      out.push(card("Which ranges differ the most?",
        "Taller bars mean that return range is further from what chance predicts. Many tall bars means the whole pattern is off, not just one range.",
        barChart(d.bands.map((b) => bl(b.b)), chi, { ylabel: "Size of the gap", fmt: (v) => num(v, 1), label: "Gap from expected by return range",
          tips: d.bands.map((b, i) => `${b.b}%: yours ${num(b.o, 0)}, expected ${num(b.m)}, gap score ${num(chi[i], 2)}`) }),
        `Total gap score ${num(chi.reduce((a, b) => a + b, 0), 1)}. Higher totals mean a bigger overall mismatch.`));
    }
    if (d.cum) {
      const l = d.cum[d.cum.length - 1];
      out.push(card("Does the pattern build up over time?",
        "Seed groups in date order. The red line counts how many lost money so far; the blue line and shaded area show what chance usually gives. A red line that drifts above the shading and stays there is a lasting pattern.",
        lineChart(d.cum, { ylabel: "Losing seed groups so far", xlabel: "Seed groups, oldest to newest", label: "Running count of losing seed groups versus expected" }),
        `After ${num(l[0], 0)} seed groups: ${num(l[1], 0)} lost money versus about ${num(l[2])} expected. The red line ${l[1] > l[2] + 2 * l[3] ? "ended above" : l[1] < l[2] - 2 * l[3] ? "ended below" : "stayed inside"} the shaded range.`));
    }
    if (d.pergame && d.pergame.length) {
      const z = d.pergame.map((x) => x.z), mx = d.pergame.reduce((a, b) => (Math.abs(b.z || 0) > Math.abs(a.z || 0) ? b : a));
      out.push(card("Is it the same in every game?",
        "The same comparison, game by game: seed groups that lost money (red) versus expected (blue).",
        pairChart(d.pergame.map((x) => x.g), d.pergame.map((x) => x.o), d.pergame.map((x) => x.m), d.pergame.map((x) => x.s), { ylabel: "Seed groups", label: "Losing seed groups by game" }),
        `Largest difference: ${mx.g} (${num(mx.o, 0)} versus about ${num(mx.m)}). ${zWords(mx.z, "z = " + sgn(mx.z))}`));
    }
    if (d.fisher && d.fisher.p) {
      const gs = Object.keys(d.fisher.p), v = gs.map((g) => -2 * Math.log(Math.max(1e-300, d.fisher.p[g])));
      out.push(card("Which games add the most evidence?",
        "Each bar is how much one game contributes to the combined evidence. Taller means that game looks less like chance. Bars above the dashed line are worth a closer look.",
        barChart(gs, v, { ylabel: "Evidence score", fmt: (x) => num(x, 1), refs: [{ v: 5.99, label: "Dashed line: about a 1-in-20 chance", cls: "r" }], cls: v.map((x) => (x > 5.99 ? "o" : "e")), label: "Evidence by game" }),
        `Combined across games: p = ${d.fisher.fp < 0.001 ? "below 0.001" : num(d.fisher.fp, 3)}. ${d.fisher.fp < 0.05 ? "Small p-values mean the combined pattern is unlikely under chance alone." : "That is not unusual."} Games use the same seeds, so this is approximate.`));
    }
    if (d.stop && d.stop.rules) {
      out.push(card("What if play had stopped early?",
        "We replay your bets with simple 'stop when…' rules, such as stopping after the first big win. Each bar is how many seed groups would have lost money under that rule. The red line is your real result.",
        barChart(d.stop.rules.map((r) => r[0].replace(/_/g, " ")), d.stop.rules.map((r) => r[1]), { ylabel: "Seed groups that lost money", fmt: (x) => num(x, 0),
          refs: [{ v: d.stop.obs, label: "Your real count (" + d.stop.obs + ")", cls: "o" }].concat(isNum(d.stop.m) ? [{ v: d.stop.m, label: "Expected by chance (" + num(d.stop.m) + ")", cls: "e" }] : []), label: "Losing seed groups under stopping rules" }),
        `Your real count is ${num(d.stop.obs, 0)} against about ${num(d.stop.m)} expected. If a rule's bar lands near the red line, that stopping style could explain the pattern.`));
    }
    if (d.stage) {
      out.push(card("Is the pattern stronger later in each seed group?",
        "Each seed group's bets are split into ten stages, first to last. For each stage: losing seed groups (red) versus expected (blue).",
        pairChart(d.stage.map((x) => "S" + x.i), d.stage.map((x) => x.o), d.stage.map((x) => x.m), d.stage.map((x) => x.s), { ylabel: "Seed groups", labels: false, label: "Losing seed groups by stage" }),
        (() => { const bg = d.stage.reduce((a, b) => (Math.abs(b.o - b.m) > Math.abs(a.o - a.m) ? b : a)); return `Biggest gap is stage ${bg.i}: ${num(bg.o, 0)} versus about ${num(bg.m)} expected.`; })()));
    }
    const c = d.conf || {};
    if (isNum(c.hour) || isNum(c.dow)) {
      const cats = [], vals = [];
      if (isNum(c.hour)) { cats.push("Time of day"); vals.push(c.hour); }
      if (isNum(c.dow)) { cats.push("Day of week"); vals.push(c.dow); }
      out.push(card("Could timing or bet size explain it?",
        "We re-check after taking into account when you played. Each bar is how much of the gap that factor can explain. Near zero means it does not explain the pattern.",
        barChart(cats, vals, { ylabel: "% of gap explained", fmt: (x) => num(x, 1) + "%", refs: [], label: "Share of gap explained by timing" }),
        `Time of day explains ${num(c.hour, 1)}% and day of week ${num(c.dow, 1)}%.` + (isNum(c.top) ? ` Your largest-stake bets returned ${num(c.top, 1)}% versus ${num(c.rest, 1)}% for the rest.` : "")));
    }
    if (d.nonce) {
      const n = d.nonce;
      out.push(card("Are any of your bets missing?",
        "Each bet has a running number inside its seed group. Gaps in those numbers mean bets are missing from the archive.",
        tile([["Bets checked", num(n.rows, 0)], ["Missing bets", num(n.miss, 0)], isNum(n.gaps) ? ["Seed groups with gaps", num(n.gaps, 0) + " of " + num(n.pairs, 0)] : null, ["Complete", isNum(n.cov) ? (n.cov * 100).toFixed(2) + "%" : "—"]].filter(Boolean)),
        n.miss ? `${num(n.miss, 0)} bets are missing. Even if all of them were losses, your losing seed groups would only go from ${num(n.o, 0)} to ${num(n.hi, 0)}.` : "No gaps found, so the archive looks complete."));
    }
    if (d.pair) {
      const p = d.pair;
      out.push(card("Do your seeds line up cleanly?",
        "Each server seed should go with one client seed, and client seeds should only change when the server seed does.",
        barChart(["Client seeds", "Server seeds", "Client seed changed mid-group", "Server seeds with several client seeds"].slice(0, isNum(p.multi) ? 4 : 3), [p.c, p.s, p.mid, p.multi].filter(isNum), { ylabel: "Count", fmt: (x) => num(x, 0), cls: ["e", "e", "o", "o"], label: "Seed pairing counts", b: 56 }),
        p.one && !p.mid && !p.multi ? "Every server seed matches exactly one client seed and none changed mid-group. Nothing odd here." : "Some seeds do not pair one-to-one, which is worth noting."));
    }
    if (d.gc) {
      out.push(card("Does the gold-coin side look the same?",
        "Same comparison for gold-currency bets only: seed groups that lost money (red) versus expected (blue).",
        pairChart(["Gold-coin seed groups"], [d.gc.o], [d.gc.m], [d.gc.s], { ylabel: "Seed groups", label: "Gold currency losing seed groups" }),
        `${num(d.gc.o, 0)} versus about ${num(d.gc.m)} expected. ${zWords(d.gc.z, "z = " + sgn(d.gc.z))}`));
    }
    if (d.edge && d.edge.games.length) {
      const e = d.edge, zs = e.games.map((g) => g[1] || 0);
      out.push(card("Did each game pay what it advertises?",
        "Each bar compares your actual return with the game's advertised return. Below zero means you got back less than advertised. Bars past the dashed lines (±2) are beyond ordinary luck.",
        barChart(e.games.map((g) => g[0]), zs, { ylabel: "Difference from advertised (z)", fmt: (x) => sgn(x, 1), refs: [{ v: 2, cls: "r", label: "Dashed lines: normal range (±2)" }, { v: -2, cls: "r" }], cls: zs.map((x) => (Math.abs(x) >= 2 ? "o" : "e")),
          tips: e.games.map((g) => `${g[0]}: you got ${g[2]}% back versus ${g[3]}% advertised (z ${sgn(g[1])})`), label: "Return versus advertised by game" }),
        `Overall you lost ${num(e.act, 2)} SC where about ${num(e.exp, 2)} SC was expected (z = ${sgn(e.z)}). ${isNum(e.z) && Math.abs(e.z) < 2 ? "The money total alone is within ordinary luck." : "The money total is beyond ordinary luck."}`));
    }
    if (d.trim) {
      const t = d.trim, cats = ["All bets", "Without last 10 per seed", "Without last 10% per seed"], vals = [t.full, t.l10, t.p10];
      if (vals.every(isNum)) out.push(card("Does it depend on how each seed ends?",
        "We cut the last few bets from every seed group and recount the losing ones. If the pattern disappears, it was driven by how seeds end.",
        barChart(cats, vals, { ylabel: "Seed groups that lost money", fmt: (x) => num(x, 0), refs: isNum(t.m) ? [{ v: t.m, label: "Expected by chance (" + num(t.m) + ")", cls: "e" }] : [], cls: ["o", "o", "o"], label: "Losing seed groups after trimming seed ends" }),
        `${num(t.full, 0)} with all bets, ${num(t.l10, 0)} without the last 10, ${num(t.p10, 0)} without the last 10%. ${Math.abs(t.full - t.p10) <= Math.max(3, t.full * 0.1) ? "The pattern barely changes, so it does not depend on seed endings." : "Trimming changes the count noticeably."}`));
    }
    return out.length > (note ? 1 : 0) ? `<div class="charts">${out.join("")}</div>` : '<p class="hint">Not enough data to draw charts for this record.</p>';
  }

  // Public log: one bar per logged audit, how unusual it was
  function publicLog(rows) {
    const rs = rows.filter((x) => isNum(x.below_100_z)).slice().reverse();
    if (!rs.length) return "";
    const zs = rs.map((x) => x.below_100_z), ok = zs.filter((z) => Math.abs(z) < 2).length;
    const body = barChart(rs.map((x, i) => String(i + 1)), zs, { ylabel: "How unusual (z)", fmt: () => "", refs: [{ v: 2, cls: "r", label: "Dashed lines: normal range (±2)" }, { v: -2, cls: "r" }], cls: zs.map((z) => (Math.abs(z) >= 2 ? "o" : "e")),
      tips: rs.map((x, i) => `Audit ${i + 1} (${(x.published_at || "").slice(0, 10)}): ${x.below_100_observed} of ${x.seed_groups} seed groups lost money, z ${sgn(x.below_100_z)}`), label: "How unusual each logged audit was" });
    return card("How unusual was each logged audit?",
      "One bar per audit in the log, oldest to newest. Bars inside the dashed lines are within the normal range for fair dealing; red bars are beyond it.",
      body, `${ok} of ${rs.length} logged audits are within the normal range; ${rs.length - ok} are beyond it.`, "Overall");
  }

  // Older records saved only the headline summary: rebuild what that supports.
  function fromPayload(p) {
    p = p || {}; const d = { v: 1, partial: true, groups: p.seed_groups };
    if (isNum(p.below_100_observed) && isNum(p.below_100_null_mean)) d.head = [{ k: "lt100", o: p.below_100_observed, m: p.below_100_null_mean, s: p.below_100_null_sd || 0, z: p.below_100_z }];
    return d;
  }


  // Older records have no saved chart data, but their saved written report holds most of the numbers.
  function fromReportText(txt, payload) {
    const t = String(txt || ""), flat = t.replace(/\s+/g, " "), N = (x) => Number(String(x).replace(/,/g, "").replace("−", "-"));
    const d = { v: 1, note: "This is an older record, so its charts are rebuilt from the saved written report. A few charts that need the full data (running trend, evidence by game, per-game advertised check) are only available for audits run now." };
    const head = [], re = /(?:Under|Groups below) (100|98|97\.75)% RTP: (\d+) of (\d+)(?:\s+\(by chance: about ([\d.]+), typically within ±([\d.]+); z = ([+\-−.\d]+)\)| observed \| null ([\d.]+) ± ([\d.]+) \| z = ([+\-−.\d]+))/g;
    let m, seen = {};
    while ((m = re.exec(t))) { if (seen[m[1]]) continue; seen[m[1]] = 1;
      head.push({ k: m[1] === "100" ? "lt100" : m[1] === "98" ? "lt98" : "lt97.75", o: +m[2], m: +(m[4] || m[7]), s: +(m[5] || m[8]), z: N(m[6] || m[9]) }); d.groups = +m[3]; }
    if (head.length) d.head = head;
    const bands = []; const rb = /^\s+([\d.]+-(?:[\d.]+|inf))%: (\d+)(?: \(expected ([\d.]+)\)| vs ([\d.]+))/gm;
    while ((m = rb.exec(t))) bands.push({ b: m[1], o: +m[2], m: +(m[3] || m[4]), s: 0 });
    if (bands.length) d.bands = bands;
    const gi = t.search(/By game \(|Per-game groups below/), gs = gi >= 0 ? t.slice(gi).split(/\n\s*\n/)[0] : "", pg = [];
    const rg = /^\s+(\w[\w ]*): (\d+) of (\d+)(?:\s+\(by chance: about ([\d.]+), typically within ±([\d.]+); z = ([+\-−.\d]+)\)| observed \| null ([\d.]+) ± ([\d.]+) \| z = ([+\-−.\d]+))/gm;
    while ((m = rg.exec(gs))) pg.push({ g: m[1], o: +m[2], m: +(m[4] || m[7]), s: +(m[5] || m[8]), z: N(m[6] || m[9]) });
    if (pg.length) d.pergame = pg;
    m = /as played (\d+) of \d+; ([^\[]*?)\[T20\]/.exec(flat);
    if (m) { const rules = [], rr = /(?:stopped once )?(ahead|down)(?: by)? (\d+)% (\d+) of/g; let q;
      while ((q = rr.exec(m[2]))) rules.push([(q[1] === "ahead" ? "stop hot " : "stop cold ") + (q[1] === "ahead" ? 100 + +q[2] : 100 - +q[2]), +q[3]]);
      if (rules.length) d.stop = { obs: +m[1], m: head[0] ? head[0].m : null, rules }; }
    m = /Missing bets: (\d+) gaps in the bet numbering across ([\d,]+) bets \(([\d.]+)% complete[^)]*\)\. Seed groups under 100%: (\d+) as recorded; (\d+) if every missing bet was a loss/.exec(flat);
    if (m) d.nonce = { miss: +m[1], rows: N(m[2]), cov: +m[3] / 100, o: +m[4], hi: +m[5] };
    m = /Seed pairing: (\d+) client seeds and (\d+) server seeds; one-to-one: (yes|no); client seed changed in the middle of a server seed (\d+) times/.exec(flat);
    if (m) d.pair = { c: +m[1], s: +m[2], one: m[3] === "yes", mid: +m[4], multi: null };
    d.conf = {};
    m = /allowing for the hour of day, chance would give about [\d.]+ groups under 100% \(explains (-?[\d.]+)% of the gap\); allowing for the day of week, about [\d.]+ \(explains (-?[\d.]+)%/.exec(flat);
    if (m) { d.conf.hour = +m[1]; d.conf.dow = +m[2]; }
    m = /your largest bets returned ([\d.]+)% vs ([\d.]+)% for the rest/.exec(flat);
    if (m) { d.conf.top = +m[1]; d.conf.rest = +m[2]; }
    m = /expected to lose about (-?[\d,.]+) SC on what you wagered; you actually (lost|won) (-?[\d,.]+) SC.*?z = ([+\-−.\d]+)/.exec(flat);
    if (m) d.edge = { exp: N(m[1]), act: (m[2] === "won" ? -1 : 1) * N(m[3]), z: N(m[4]), games: [] };
    m = /Seed ends: seed groups under 100%: (\d+) as played; (\d+) ignoring the last 10 bets of each seed; (\d+) ignoring the last 10%; by chance about ([\d.]+)/.exec(flat);
    if (m) d.trim = { full: +m[1], l10: +m[2], p10: +m[3], m: +m[4] };
    // older wording of the same checks
    if (!d.stop && (m = /T20 stopping rules: observed (\d+)\/\d+ gated below 100%[^;]*; (.*)/.exec(t))) {
      const rules = [], rr = /stop_(hot|cold)_(\d+) (\d+)\/\d+/g; let q;
      while ((q = rr.exec(m[2]))) rules.push(["stop " + q[1] + " " + q[2], +q[3]]);
      if (rules.length) d.stop = { obs: +m[1], m: head[0] ? head[0].m : null, rules };
    }
    if (!d.nonce && (m = /T31 nonce completeness: (\d+) interior missing nonces in ([\d,]+) seeded rows, max gap \d+, coverage ([\d.]+); below-100% count (\d+) observed, (\d+) if missing all losses/.exec(t)))
      d.nonce = { miss: +m[1], rows: N(m[2]), cov: +m[3], o: +m[4], hi: +m[5] };
    if (!d.pair && (m = /T32 seed pairing: (\d+) client seeds, (\d+) server seeds, exact 1:1 = (True|False), mid-server-seed client changes (\d+)/.exec(t)))
      d.pair = { c: +m[1], s: +m[2], one: m[3] === "True", mid: +m[4], multi: null };
    if (!isNum(d.conf.hour) && (m = /hour-refined null mean [\d.]+ \((-?[\d.]+)% of gap\), DOW-refined null mean [\d.]+ \((-?[\d.]+)% of gap\)/.exec(t))) { d.conf.hour = +m[1]; d.conf.dow = +m[2]; }
    if (!isNum(d.conf.top) && (m = /top amount decile RTP ([\d.]+)% vs rest ([\d.]+)%/.exec(t))) { d.conf.top = +m[1]; d.conf.rest = +m[2]; }
    if (!d.edge && (m = /T35 account total vs stated edge: expected loss (-?[\d,.]+) SC, actual loss (-?[\d,.]+) SC.*?z = ([+\-−.\d]+)/.exec(t)))
      d.edge = { exp: N(m[1]), act: N(m[2]), z: N(m[3]), games: [] };
    if (!d.trim && (m = /T48 seed-end truncation: below-100% (\d+) observed, (\d+) trimming last 10 bets, (\d+) trimming last 10% \(null mean ([\d.]+)\)/.exec(t)))
      d.trim = { full: +m[1], l10: +m[2], p10: +m[3], m: +m[4] };
    if (!d.head && payload) { const p = fromPayload(payload); if (p.head) { d.head = p.head; d.groups = p.groups; } }
    return d;
  }

  // All logged audits together: the front-page summary and charts
  function pooled(rows) {
    const rs = rows.filter((x) => isNum(x.below_100_z) && isNum(x.below_100_null_mean));
    if (!rs.length) return { hero: "", charts: '<p class="hint">No audits have been logged yet. Be the first: run one below.</p>' };
    const sum = (k) => rows.reduce((a, x) => a + (isNum(x[k]) ? x[k] : 0), 0);
    const wager = sum("sc_wager"), payout = sum("sc_payout");
    const obs = rs.reduce((a, x) => a + x.below_100_observed, 0), exp = rs.reduce((a, x) => a + x.below_100_null_mean, 0);
    const sd = Math.sqrt(rs.reduce((a, x) => a + (x.below_100_null_sd || 0) ** 2, 0)), zp = sd ? (obs - exp) / sd : null;
    const groups = rs.reduce((a, x) => a + (x.seed_groups || 0), 0);
    const hero = tile([["Audits in the public log", num(rows.length, 0)], ["Bets analysed", num(sum("sc_bets"), 0)], ["Seed groups checked", num(sum("seed_groups"), 0)],
      ["Money returned per 100 wagered", wager ? num((100 * payout) / wager, 1) : "—"]]);
    const out = [];
    out.push(card("Across every logged audit, how many seed groups lost money?",
      "Each logged audit counts its seed groups that lost money. Here they are added up (red) and compared with what fair dealing would give (blue).",
      pairChart(["All logged audits"], [obs], [exp], [sd], { ylabel: "Seed groups", you: "All logged audits", label: "Losing seed groups across all logged audits" }),
      `${num(obs, 0)} of ${num(groups, 0)} seed groups lost money. Fair dealing would give about ${num(exp)} (typically ${num(Math.max(0, exp - sd))} to ${num(exp + sd)}). ${zWords(zp, "z = " + sgn(zp))}`, "Overall"));
    const edges = [-3, -2, -1, 0, 1, 2, 3], cats = ["below −3", "−3 to −2", "−2 to −1", "−1 to 0", "0 to 1", "1 to 2", "2 to 3", "above 3"];
    const share = [0.00135, 0.02140, 0.13591, 0.34134, 0.34134, 0.13591, 0.02140, 0.00135], cnt = new Array(8).fill(0);
    rs.forEach((x) => { let i = 0; while (i < 7 && x.below_100_z >= edges[i]) i++; cnt[i]++; });
    const inside = rs.filter((x) => Math.abs(x.below_100_z) < 2).length;
    out.push(card("Do logged audits look like fair dealing?",
      "Each audit gets a score (z) for how unusual it is. If every audit came from fair dealing, the red bars would match the blue ones: most audits near 0, about 19 in 20 between −2 and +2.",
      pairChart(cats, cnt, share.map((v) => v * rs.length), null, { ylabel: "Audits", labels: false, you: "Logged audits", label: "Distribution of audit scores versus fair dealing" }),
      `${inside} of ${rs.length} audits (${Math.round((100 * inside) / rs.length)}%) are within the normal range; fair dealing would give about ${Math.round(95.4)}%.` + (rs.length < 20 ? " The sample is still small, so treat this as early." : ""), "The picture"));
    const rb = [[0, 90, "under 90%"], [90, 94, "90–94%"], [94, 96, "94–96%"], [96, 98, "96–98%"], [98, 100, "98–100%"], [100, 1e9, "100%+"]];
    const rc = rb.map(([lo, hi]) => rows.filter((x) => isNum(x.sc_rtp_pct) && x.sc_rtp_pct >= lo && x.sc_rtp_pct < hi).length);
    out.push(card("How much money came back in each audit?",
      "Return rate (RTP) is the share of the money wagered that came back to the player. Advertised return rates are about 96–99%, so audits left of that lost more than advertised.",
      barChart(rb.map((b) => b[2]), rc, { ylabel: "Audits", fmt: (v) => num(v, 0), label: "Audits by return rate" }),
      `Overall, ${num((100 * payout) / (wager || 1), 1)}% of the money wagered across all logged audits came back.`, "Overall"));
    return { hero, charts: `<div class="charts">${out.join("")}</div>` };
  }

  window.Charts = { extract, render, publicLog, fromPayload, fromReportText, pooled };
})();
