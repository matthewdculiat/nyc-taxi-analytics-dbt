with day_zone_monthly as (
    select
        cast({{ dbt.date_trunc('month', 'trip_date') }} as date) as month,
        sum(trips) as day_zone_trips
    from {{ ref('fct_trips_by_day_zone') }}
    group by 1
),

month_hour_monthly as (
    select
        month,
        sum(trips) as month_hour_trips
    from {{ ref('fct_trips_by_month_hour') }}
    group by 1
)

select
    coalesce(d.month, m.month) as month,
    d.day_zone_trips,
    m.month_hour_trips
from day_zone_monthly as d
full outer join month_hour_monthly as m
    on d.month = m.month
where coalesce(d.day_zone_trips, -1) != coalesce(m.month_hour_trips, -1)
