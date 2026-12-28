// Charts drawn in the browser with Chart.js. The data is embedded in the page as JSON
// (<script type="application/json">), so the page needs no extra API calls.
// Wait for the web font, so the canvas draws labels in it and not in a fallback font.
(document.fonts ? document.fonts.ready : Promise.resolve()).then(function () {
  const css = getComputedStyle(document.documentElement);
  const OURS = css.getPropertyValue("--ours").trim();
  const PSE = css.getPropertyValue("--pse").trim();
  const ACTUAL = css.getPropertyValue("--actual").trim();
  const v = (name) => css.getPropertyValue(name).trim();
  const C = { text: v("--chart-text"), title: v("--chart-title"), grid: v("--chart-grid"),
    axis: v("--chart-axis"), guide: v("--chart-guide"), point: v("--chart-point"), tip: v("--tooltip-bg") };
  const fmt = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 0 });

  function read(id) {
    const el = document.getElementById(id);
    return el ? JSON.parse(el.textContent) : null;
  }

  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = 12;
  Chart.defaults.color = C.text;
  Chart.defaults.plugins.legend.display = false; // legend is in the HTML
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.animation.duration = 700;

  // Thin vertical guide line under the mouse (or finger), so values at one hour line up.
  Chart.register({
    id: "hoverLine",
    afterDatasetsDraw(chart) {
      const active = chart.tooltip && chart.tooltip.getActiveElements();
      if (!active || !active.length || chart.config.type !== "line") return;
      const { ctx, chartArea } = chart;
      const x = active[0].element.x;
      ctx.save();
      ctx.strokeStyle = C.guide;
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(x, chartArea.top);
      ctx.lineTo(x, chartArea.bottom);
      ctx.stroke();
      ctx.restore();
    },
  });

  const mwAxis = (title) => ({
    title: { display: true, text: title, color: C.title, font: { size: 11, weight: "600" } },
    ticks: { callback: (v) => fmt.format(v), padding: 8 },
    grid: { color: C.grid, drawTicks: false },
    border: { display: false, dash: [4, 4] },
  });
  const xAxis = (extra) => ({
    grid: { display: false },
    border: { color: C.axis },
    ticks: { padding: 6, maxRotation: 0, autoSkipPadding: 12, ...extra },
  });
  const tooltip = {
    mode: "index",
    intersect: false,
    backgroundColor: C.tip,
    borderColor: "rgba(255,255,255,.08)",
    borderWidth: 1,
    titleColor: "#fff",
    bodyColor: "#dbe4f0",
    titleFont: { weight: "700", size: 13 },
    bodyFont: { size: 12 },
    padding: 12,
    cornerRadius: 12,
    caretSize: 6,
    boxPadding: 6,
    usePointStyle: true,
    callbacks: {
      label: (c) => c.parsed.y == null ? null : ` ${c.dataset.label}: ${fmt.format(c.parsed.y)} MW`,
      // Solid series colour in the tooltip, also for the series drawn with a gradient fill.
      labelColor: (c) => ({ borderColor: c.dataset.borderColor || c.dataset.hoverBackgroundColor,
        backgroundColor: c.dataset.borderColor || c.dataset.hoverBackgroundColor }),
    },
  };
  // Colours of one series: line, hover point and a soft vertical gradient for fills and bars.
  function gradient(ctx, color, top, bottom) {
    const area = ctx.chart.chartArea;
    if (!area) return color;
    const g = ctx.chart.ctx.createLinearGradient(0, area.top, 0, area.bottom);
    g.addColorStop(0, color + top);
    g.addColorStop(1, color + bottom);
    return g;
  }
  const point = (color) => ({ pointRadius: 0, pointHoverRadius: 6, pointHoverBorderWidth: 3,
    pointHoverBackgroundColor: C.point, pointHoverBorderColor: color, pointStyle: "circle" });

  // Fill under our line: blue fading to transparent towards the bottom of the chart.
  const fadeFill = (ctx) => gradient(ctx, OURS, "45", "02");

  function lineChart(id, series) {
    const el = document.getElementById(id);
    if (!el || !series) return;
    const datasets = [
      { label: "Nasz model", data: series.ours, borderColor: OURS, backgroundColor: fadeFill,
        fill: true, borderWidth: 3.5, tension: 0.4, borderCapStyle: "round", ...point(OURS) },
      { label: "PSE", data: series.pse, borderColor: PSE, backgroundColor: PSE, borderWidth: 2.5,
        borderDash: [6, 6], tension: 0.4, borderCapStyle: "round", ...point(PSE) },
    ];
    if (series.actual.some((v) => v != null)) {
      datasets.push({ label: "Rzeczywiste", data: series.actual, borderColor: ACTUAL, backgroundColor: ACTUAL,
        borderWidth: 2, tension: 0.4, ...point(ACTUAL), pointRadius: 2.5, pointBackgroundColor: ACTUAL });
    }
    new Chart(el, {
      type: "line",
      data: { labels: series.hours, datasets },
      options: {
        interaction: { mode: "index", intersect: false },
        plugins: { tooltip },
        scales: { y: mwAxis("MW"), x: xAxis() },
      },
    });
  }

  // Bars: rounded tops, gradient from full colour to lighter, darker on hover.
  const bar = (color) => ({
    backgroundColor: (ctx) => gradient(ctx, color, "ff", "99"),
    hoverBackgroundColor: color,
    borderRadius: { topLeft: 8, topRight: 8 },
    borderSkipped: "bottom",
    maxBarThickness: 46,
    categoryPercentage: 0.7,
    barPercentage: 0.9,
  });

  function barChart(id, labels, ours, pse, yTitle) {
    const el = document.getElementById(id);
    if (!el) return;
    new Chart(el, {
      type: "bar",
      data: {
        labels,
        datasets: [
          { label: "Nasz model", data: ours, ...bar(OURS) },
          { label: "PSE", data: pse, ...bar(PSE) },
        ],
      },
      options: {
        plugins: { tooltip },
        scales: { y: { ...mwAxis(yTitle), beginAtZero: true }, x: xAxis() },
      },
    });
  }

  lineChart("forecastChart", read("forecastData"));
  lineChart("lastDayChart", read("lastDayData"));

  const daily = read("dailyData");
  if (daily) {
    const labels = daily.map((d) => d.date.slice(8, 10) + "." + d.date.slice(5, 7));
    barChart("dailyChart", labels, daily.map((d) => d.mae_ours), daily.map((d) => d.mae_pse), "MAE [MW]");
  }
  const holdout = read("holdoutData");
  if (holdout) {
    barChart("holdoutChart", holdout.map((m) => m.month), holdout.map((m) => m.ours),
      holdout.map((m) => m.pse), "MAE [MW]");
  }

  const hd = read("holdoutDailyData");
  const hdEl = document.getElementById("holdoutDailyChart");
  if (hd && hdEl) {
    const line = (label, key, color, fill) => ({ label, data: hd.map((d) => d[key]), borderColor: color,
      backgroundColor: fill ? (ctx) => gradient(ctx, color, "30", "00") : color, fill,
      borderWidth: 2.2, tension: 0.35, borderCapStyle: "round", ...point(color), pointHoverRadius: 5 });
    new Chart(hdEl, {
      type: "line",
      data: {
        labels: hd.map((d) => d.date.slice(8, 10) + "." + d.date.slice(5, 7)),
        datasets: [line("Nasz model", "ours", OURS, true), line("PSE", "pse", PSE, false)],
      },
      options: {
        interaction: { mode: "index", intersect: false },
        plugins: { tooltip },
        scales: { y: { ...mwAxis("MAE [MW]"), beginAtZero: true },
                  x: xAxis({ maxTicksLimit: 12, maxRotation: 0 }) },
      },
    });
  }

  // --- Monitoring panel (/nadzor) ---------------------------------------------------------
  // Horizontal threshold lines: options.plugins.refLines = [{ y, color }].
  Chart.register({
    id: "refLines",
    afterDraw(chart, _args, opts) {
      const lines = (opts && opts.lines) || [];
      const { ctx, chartArea, scales } = chart;
      ctx.save();
      for (const l of lines) {
        const y = scales.y.getPixelForValue(l.y);
        if (y < chartArea.top || y > chartArea.bottom) continue;
        ctx.strokeStyle = l.color;
        ctx.lineWidth = 1.5;
        ctx.setLineDash([6, 5]);
        ctx.beginPath();
        ctx.moveTo(chartArea.left, y);
        ctx.lineTo(chartArea.right, y);
        ctx.stroke();
      }
      ctx.restore();
    },
  });
  const ST = { ok: v("--st-ok"), watch: v("--st-watch"), alert: v("--st-alert"), none: v("--st-none") };
  const stKey = (s) => (s === "ok" || s === "watch" || s === "alert" ? s : "none");
  const dayLabel = (d) => d.slice(8, 10) + "." + d.slice(5, 7);
  const labels = read("statusLabels") || {};
  const rules = read("rulesData");
  const fmt2 = new Intl.NumberFormat("pl-PL", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  // Coloured strip: one cell per day, coloured by the 28-day status.
  document.querySelectorAll(".status-strip[data-src]").forEach((el) => {
    const rows = read(el.dataset.src) || [];
    for (const r of rows) {
      const cell = document.createElement("span");
      cell.style.setProperty("--st", ST[stKey(r.status)]);
      cell.title = `${dayLabel(r.date)}: ${labels[r.status] || r.status}`;
      el.appendChild(cell);
    }
  });

  const pline = (label, values, color, opts) => ({ label, data: values, borderColor: color,
    backgroundColor: color, borderWidth: 2.6, tension: 0.3, spanGaps: false, borderCapStyle: "round",
    ...point(color), pointHoverRadius: 5, ...opts });

  function errorChart(id, rows) {
    const el = document.getElementById(id);
    if (!el || !rows) return;
    // With only a few days a line has nothing to join: show the points themselves.
    const few = rows.length < 10 ? { pointRadius: 4, pointBackgroundColor: undefined } : {};
    new Chart(el, {
      type: "line",
      data: {
        labels: rows.map((r) => dayLabel(r.date)),
        datasets: [
          pline("Nasz model, 28 dni", rows.map((r) => r.mae_w), OURS, few),
          pline("PSE, 28 dni", rows.map((r) => r.pse_w), PSE, { borderDash: [6, 6], ...few }),
          pline("Nasz model, dzień", rows.map((r) => r.mae), OURS + "40", { borderWidth: 1, tension: 0 }),
          pline("PSE, dzień", rows.map((r) => r.pse), PSE + "40", { borderWidth: 1, tension: 0 }),
        ],
      },
      options: {
        interaction: { mode: "index", intersect: false },
        plugins: { tooltip },
        scales: { y: { ...mwAxis("MAE [MW]"), beginAtZero: true }, x: xAxis({ maxTicksLimit: 12 }) },
      },
    });
  }
  const live = read("liveData");
  const test = read("testData");
  errorChart("liveErrorChart", live);
  errorChart("testErrorChart", test);

  // Bias: test and live on one date axis (the gap between them stays empty).
  const biasEl = document.getElementById("biasChart");
  if (biasEl && rules && (live || test)) {
    const byDate = new Map();
    (test || []).forEach((r) => byDate.set(r.date, { test: r.bias_w }));
    (live || []).forEach((r) => byDate.set(r.date, { ...(byDate.get(r.date) || {}), live: r.bias_w }));
    const dates = [...byDate.keys()].sort();
    new Chart(biasEl, {
      type: "line",
      data: {
        labels: dates.map(dayLabel),
        datasets: [
          pline("Test końcowy", dates.map((d) => byDate.get(d).test ?? null), ST.none),
          pline("Na żywo", dates.map((d) => byDate.get(d).live ?? null), OURS, { pointRadius: 2.5 }),
        ],
      },
      options: {
        interaction: { mode: "index", intersect: false },
        plugins: { tooltip, refLines: { lines: [
          { y: rules.alert_bias_mw, color: ST.alert }, { y: -rules.alert_bias_mw, color: ST.alert },
          { y: rules.watch_bias_mw, color: ST.watch }, { y: -rules.watch_bias_mw, color: ST.watch },
          { y: 0, color: C.axis }] } },
        scales: { y: mwAxis("MW"), x: xAxis({ maxTicksLimit: 12 }) },
      },
    });
  }

  const drift = read("driftData");
  const driftEl = document.getElementById("driftChart");
  if (drift && driftEl && rules) {
    const z = rules.drift_abs_z;
    new Chart(driftEl, {
      type: "line",
      data: {
        labels: drift.map((r) => dayLabel(r.date)),
        datasets: [
          pline("Temperatura", drift.map((r) => r.temp), OURS),
          pline("Zapotrzebowanie", drift.map((r) => r.load), PSE),
        ],
      },
      options: {
        interaction: { mode: "index", intersect: false },
        plugins: {
          tooltip: { ...tooltip, callbacks: { ...tooltip.callbacks,
            label: (c) => c.parsed.y == null ? null : ` ${c.dataset.label}: ${fmt2.format(c.parsed.y)}` } },
          refLines: { lines: [{ y: z, color: ST.watch }, { y: -z, color: ST.watch }, { y: 0, color: C.axis }] },
        },
        scales: {
          y: { title: { display: true, text: "odchylenia od normy", color: C.title, font: { size: 11, weight: "600" } },
               grid: { color: C.grid, drawTicks: false }, border: { display: false }, suggestedMin: -2.5, suggestedMax: 2.5 },
          x: xAxis({ maxTicksLimit: 12 }),
        },
      },
    });
  }
});
