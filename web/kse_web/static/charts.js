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
});
