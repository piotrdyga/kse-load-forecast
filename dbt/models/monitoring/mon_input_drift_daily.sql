-- Input drift: are today's inputs unlike what the model has seen at this time of year?
-- One row per local day with load data.
--   * Seasonal reference = the same +-N days of the year in PREVIOUS years (at least 300 days
--     back), so a cold January is compared with earlier Januaries, not with the summer.
--   * Daily z-score = (value - reference mean) / reference std; one unusual day is just weather,
--     so the verdict uses the rolling mean of the z-scores (a sustained shift).
--   * Temperature = the weather FORECAST, the model's actual input (as in features.parquet).
--   * Load is compared with days of the same type (Mon-Fri or weekend). A load shift together
--     with a temperature shift is expected (cold -> more heating); a load shift WITHOUT one is
--     the interesting case (new behaviour the lags and the calendar do not know).
--   * Extrapolation: an hour colder than any hour before it. Tree models cannot go beyond the
--     training range and the network was weakest in frost (CV: MAE 655 MW below -5 degC).
with daily as (
    select
        date_local,
        extract(dayofyear from date_local) as day_of_year,
        any_value(day_of_week) >= 6 as is_weekend,
        avg(temperature_forecast_c) as temp_fcst_c,
        min(temperature_forecast_c) as temp_fcst_min_c,
        avg(temperature_actual_c) as temp_actual_c,
        avg(abs(temperature_forecast_c - temperature_actual_c)) as temp_fcst_abs_error_c,
        if(countif(is_load_complete) = count(*) and count(*) >= 23, avg(load_actual_mw), null)
            as load_mean_mw
    from {{ ref('fct_load_weather_hourly') }}
    group by date_local
),

reference as (
    select
        d.date_local,
        count(h.temp_fcst_c) as ref_days,
        avg(h.temp_fcst_c) as ref_temp_fcst_c,
        stddev(h.temp_fcst_c) as ref_temp_fcst_std_c,
        avg(if(h.is_weekend = d.is_weekend, h.load_mean_mw, null)) as ref_load_mean_mw,
        stddev(if(h.is_weekend = d.is_weekend, h.load_mean_mw, null)) as ref_load_std_mw
    from daily as d
    inner join daily as h
        on h.date_local <= date_sub(d.date_local, interval 300 day)
        and least(abs(d.day_of_year - h.day_of_year), 366 - abs(d.day_of_year - h.day_of_year))
            <= {{ var('mon_drift_season_days') }}
    group by d.date_local
),

scored as (
    select
        d.*,
        r.ref_days,
        r.ref_temp_fcst_c,
        r.ref_load_mean_mw,
        safe_divide(d.temp_fcst_c - r.ref_temp_fcst_c, r.ref_temp_fcst_std_c) as temp_z,
        safe_divide(d.load_mean_mw - r.ref_load_mean_mw, r.ref_load_std_mw) as load_z,
        min(d.temp_fcst_min_c) over (
            order by d.date_local rows between unbounded preceding and 1 preceding
        ) as history_temp_min_c
    from daily as d
    left join reference as r using (date_local)
),

rolling as (
    select
        *,
        avg(temp_z) over w as temp_z_rolling,
        avg(load_z) over w as load_z_rolling,
        avg(temp_fcst_abs_error_c) over w as temp_fcst_mae_rolling_c
    from scored
    window w as (
        order by unix_date(date_local)
        range between {{ var('mon_drift_window_days') - 1 }} preceding and current row
    )
)

select
    *,
    coalesce(ref_days, 0) >= {{ var('mon_drift_min_ref_days') }} as has_reference,
    coalesce(ref_days, 0) >= {{ var('mon_drift_min_ref_days') }}
        and abs(temp_z_rolling) > {{ var('mon_drift_abs_z') }} as is_temperature_drift,
    coalesce(ref_days, 0) >= {{ var('mon_drift_min_ref_days') }}
        and abs(load_z_rolling) > {{ var('mon_drift_abs_z') }} as is_load_drift,
    coalesce(temp_fcst_mae_rolling_c > {{ var('mon_weather_fcst_mae_c') }}, false)
        as is_weather_forecast_degraded,
    coalesce(temp_fcst_min_c < history_temp_min_c, false) as is_colder_than_history
from rolling
