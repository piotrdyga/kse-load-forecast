-- No gaps in the hourly load series between the first and the last hour.
with bounds as (
    select min(time_utc) as first_hour, max(time_utc) as last_hour
    from {{ ref('int_load_hourly') }}
)

select hour
from bounds, unnest(generate_timestamp_array(first_hour, last_hour, interval 1 hour)) as hour
where hour not in (select time_utc from {{ ref('int_load_hourly') }})
