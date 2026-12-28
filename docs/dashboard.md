# Monitoring panel (/nadzor)

A page of the website for the analyst: `https://<site>/nadzor`, the tab "Panel" in the menu. It is
marked `noindex`, read-only, and behind a simple password (`web/kse_web/panel_auth.py`): the password is
only the environment variable `KSE_PANEL_PASSWORD` (Cloud Run service variable; locally the
git-ignored `web/.env.panel`), never in the repository. Without it the panel stays closed. A correct
password sets an HttpOnly, SameSite=Strict cookie for 30 days (an HMAC keyed by the password, so a
new password logs everyone out); wrong attempts are limited to 5 per address per 15 minutes and 30
per hour in total. Pages of the panel are sent with `Cache-Control: private, no-store`. (A Looker Studio report was the first idea; a page of our own fits the site's look, needs
no extra account and is versioned with the code.)

What it shows, top to bottom:

1. **Model status** from `kse_monitoring.mon_model_health`: ok / watch / alert / not enough data,
   with the reasons in plain Polish.
2. **Tiles:** 28-day MAE ours and PSE's (and the ratio), 28-day bias, drift of temperature and
   load (z-scores), date of the last forecast.
3. **Live: 28-day error** (`mon_dashboard_daily`): rolling MAE ours and PSE's (bold), single days
   (thin), and a coloured strip with the status of every day.
4. **Final test: 28-day error** (1.09–25.12.2026, `holdout_daily.json`), clearly labelled as a test,
   not live results: the same 28-day rules computed in `web/kse_web/panel.py` from the daily
   results (weighted by hours). Thresholds in `panel.RULES` must equal the dbt vars `mon_*`
   (`tests/test_panel.py` checks it).
5. **Bias** (28-day mean), live and test on one axis, with the watch (±300) and alert (±400 MW)
   lines.
6. **Input drift** over the last year (`mon_input_drift_daily`), threshold ±1.5. Days without
   enough reference years stay empty (a gap, never 0).
7. **Table** of the last 14 live days.

Cost: three small queries, cached for 10 minutes in the page (`tools.QueryCache`), and only when
someone opens `/nadzor`. The website account `kse-web` already reads `kse_monitoring` (dataset
READER, given for the assistant).
