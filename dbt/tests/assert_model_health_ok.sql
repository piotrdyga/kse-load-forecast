-- Monitoring alert (docs/monitoring.md): a WARNING, never an error, so the daily pipeline is not
-- stopped by it. It appears as WARN in the `dbt build` log of the daily job when the rolling
-- error is over the alert threshold, no new forecast was made, or tomorrow is colder than any
-- hour the model has seen. Drift alone only explains errors, so it is not a warning here.
{{ config(severity='warn') }}

select error_status, days_since_last_run, is_next_day_colder_than_history, reasons
from {{ ref('mon_model_health') }}
where error_status = 'alert'
    or days_since_last_run >= {{ var('mon_stale_forecast_days') }}
    or is_next_day_colder_than_history
