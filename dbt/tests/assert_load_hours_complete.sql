-- Every UTC hour has exactly 4 quarters (also on DST days, the UTC clock does not jump),
-- except possibly the last hour, which PSE may not have finished publishing.
select time_utc, n_quarters
from {{ ref('int_load_hourly') }}
where n_quarters != 4
  and time_utc < (select max(time_utc) from {{ ref('int_load_hourly') }})
