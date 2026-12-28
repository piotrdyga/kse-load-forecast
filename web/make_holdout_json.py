"""One-off: daily results of the final holdout test, saved as JSON for the website.

The holdout test ran once (2026-12-26, model frozen); its hourly predictions live in
data/processed/holdout_predictions.parquet, outside git. The page needs only 116 daily numbers,
so they are committed as web/kse_web/holdout_daily.json instead of adding a BigQuery table.
Run from the repo root: python web/make_holdout_json.py
"""

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "processed" / "holdout_predictions.parquet"
OUT = ROOT / "web" / "kse_web" / "holdout_daily.json"

df = pd.read_parquet(SRC)
df["date"] = df.index.tz_convert("Europe/Warsaw").date
df["err_ours"] = (df["y_true"] - df["ensemble"]).abs()
df["err_pse"] = (df["y_true"] - df["pse"]).abs()
# bias = actual - forecast (plus: forecast too low), for the monitoring panel (/nadzor)
df["bias_ours"] = df["y_true"] - df["ensemble"]
df["bias_pse"] = df["y_true"] - df["pse"]
cols = ["err_ours", "err_pse", "bias_ours", "bias_pse"]
daily = df.groupby("date")[cols].mean().round(0)
daily["hours"] = df.groupby("date").size()

out = {
    "mae_ours": round(df["err_ours"].mean()),
    "mae_pse": round(df["err_pse"].mean()),
    "days": [
        {"date": d.isoformat(), "ours": int(r.err_ours), "pse": int(r.err_pse),
         "bias_ours": int(r.bias_ours), "bias_pse": int(r.bias_pse), "hours": int(r.hours)}
        for d, r in daily.iterrows()
    ],
}
OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
wins = int((daily["err_ours"] < daily["err_pse"]).sum())
print(f"{len(daily)} days, MAE {out['mae_ours']} vs {out['mae_pse']}, our wins {wins}")
