with monthly_totals as (
    select
        month,
        total_trips,
        total_complaints
    from {{ ref('fct_monthly_trend') }}
),

trip_totals as (
    select
        month,
        sum(trips) as trips
    from {{ ref('fct_trips_by_month_hour') }}
    group by 1
),

complaint_totals as (
    select
        month,
        sum(complaint_count) as complaints
    from {{ ref('fct_complaints_by_borough_month') }}
    group by 1
)

select
    coalesce(m.month, t.month, c.month) as month,
    m.total_trips as monthly_trend_trips,
    t.trips as hour_mart_trips,
    m.total_complaints as monthly_trend_complaints,
    c.complaints as borough_mart_complaints
from monthly_totals as m
full outer join trip_totals as t
    on m.month = t.month
full outer join complaint_totals as c
    on coalesce(m.month, t.month) = c.month
where coalesce(m.total_trips, -1) != coalesce(t.trips, -1)
   or coalesce(m.total_complaints, -1) != coalesce(c.complaints, -1)
