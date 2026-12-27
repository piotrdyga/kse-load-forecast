-- "How are we doing": daily MAE and bias of our forecast and PSE's, only on hours with a
-- complete actual load (AVG skips NULL errors, so a day in progress shows its finished hours).
select
    target_date,
    any_value(model) as model,
    count(*) as n_hours_forecast,
    countif(is_actual_available) as n_hours_with_actual,
    avg(abs_error_mw) as mae_mw,
    avg(pse_abs_error_mw) as pse_mae_mw,
    avg(error_mw) as bias_mw,
    avg(pse_error_mw) as pse_bias_mw
from {{ ref('fct_forecast_vs_actual_hourly') }}
group by target_date
