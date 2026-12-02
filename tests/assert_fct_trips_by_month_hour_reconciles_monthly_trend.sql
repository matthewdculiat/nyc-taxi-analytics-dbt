with hour_totals as (
    select
        month,
        sum(trips) as hour_mart_trips
    from {{ ref('fct_trips_by_month_hour') }}
    where month
        between cast('{{ var("trend_start", "2025-01-01") }}' as date)
            and cast('{{ var("trend_end", "2025-03-01") }}' as date)
    group by 1
),

monthly_totals as (
    select
        month,
        total_trips
    from {{ ref('fct_monthly_trend') }}
    where month
        between cast('{{ var("trend_start", "2025-01-01") }}' as date)
            and cast('{{ var("trend_end", "2025-03-01") }}' as date)
)

select
    coalesce(h.month, m.month) as month,
    h.hour_mart_trips,
    m.total_trips as monthly_trend_trips
from hour_totals as h
full outer join monthly_totals as m
    on h.month = m.month
where coalesce(h.hour_mart_trips, -1) != coalesce(m.total_trips, -1)
