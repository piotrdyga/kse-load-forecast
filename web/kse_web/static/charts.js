// Charts drawn in the browser with Chart.js. The data is embedded in the page as JSON
// (<script type="application/json">), so the page needs no extra API calls.
(function () {
  const css = getComputedStyle(document.documentElement);
  const OURS = css.getPropertyValue("--ours").trim();
  const PSE = css.getPropertyValue("--pse").trim();
  const ACTUAL = css.getPropertyValue("--actual").trim();
  const fmt = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 0 });

  function read(id) {
    const el = document.getElementById(id);
    return el ? JSON.parse(el.textContent) : null;
  }

  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.color = "#5b6678";
  Chart.defaults.plugins.legend.display = false; // legend is in the HTML
  Chart.defaults.maintainAspectRatio = false;

  const mwAxis = (title) => ({
    title: { display: true, text: title },
    ticks: { callback: (v) => fmt.format(v) },
    grid: { color: "#eef1f6" },
  });
  const tooltip = {
    mode: "index",
    intersect: false,
    callbacks: {
      label: (c) => c.parsed.y == null ? null : ` ${c.dataset.label}: ${fmt.format(c.parsed.y)} MW`,
    },
  };

  function lineChart(id, series) {
    const el = document.getElementById(id);
    if (!el || !series) return;
    const datasets = [
      { label: "Nasz model", data: series.ours, borderColor: OURS, backgroundColor: OURS + "22",
        fill: true, borderWidth: 3, tension: 0.35, pointRadius: 0, pointHoverRadius: 5 },
      { label: "PSE", data: series.pse, borderColor: PSE, borderWidth: 2.5, borderDash: [7, 5],
        tension: 0.35, pointRadius: 0, pointHoverRadius: 5 },
    ];
    if (series.actual.some((v) => v != null)) {
      datasets.push({ label: "Rzeczywiste", data: series.actual, borderColor: ACTUAL, borderWidth: 2,
        tension: 0.35, pointRadius: 2, pointBackgroundColor: ACTUAL });
    }
    new Chart(el, {
      type: "line",
      data: { labels: series.hours, datasets },
      options: {
        interaction: { mode: "index", intersect: false },
        plugins: { tooltip },
        scales: { y: mwAxis("MW"), x: { grid: { display: false } } },
      },
    });
  }

  function barChart(id, labels, ours, pse, yTitle) {
    const el = document.getElementById(id);
    if (!el) return;
    new Chart(el, {
      type: "bar",
      data: {
        labels,
        datasets: [
          { label: "Nasz model", data: ours, backgroundColor: OURS, borderRadius: 6 },
          { label: "PSE", data: pse, backgroundColor: PSE, borderRadius: 6 },
        ],
      },
      options: {
        plugins: { tooltip },
        scales: { y: { ...mwAxis(yTitle), beginAtZero: true }, x: { grid: { display: false } } },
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
    const line = (label, key, color) => ({ label, data: hd.map((d) => d[key]), borderColor: color,
      backgroundColor: color, borderWidth: 2, tension: 0.3, pointRadius: 0, pointHoverRadius: 4 });
    new Chart(hdEl, {
      type: "line",
      data: {
        labels: hd.map((d) => d.date.slice(8, 10) + "." + d.date.slice(5, 7)),
        datasets: [line("Nasz model", "ours", OURS), line("PSE", "pse", PSE)],
      },
      options: {
        interaction: { mode: "index", intersect: false },
        plugins: { tooltip },
        scales: { y: { ...mwAxis("MAE [MW]"), beginAtZero: true },
                  x: { grid: { display: false }, ticks: { maxTicksLimit: 12 } } },
      },
    });
  }
})();
