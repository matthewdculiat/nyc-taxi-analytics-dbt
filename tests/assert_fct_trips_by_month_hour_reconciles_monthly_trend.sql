with hour_totals as (
    select
        month,
        sum(trips) as hour_mart_trips
    from {{ ref('fct_trips_by_month_hour') }}
    where month in (
        {% for m in active_analysis_months() %}
        cast('{{ m }}' as date){% if not loop.last %},{% endif %}
        {% endfor %}
    )
    group by 1
),

monthly_totals as (
    select
        month,
        total_trips
    from {{ ref('fct_monthly_trend') }}
    where month in (
        {% for m in active_analysis_months() %}
        cast('{{ m }}' as date){% if not loop.last %},{% endif %}
        {% endfor %}
    )
)

select
    coalesce(h.month, m.month) as month,
    h.hour_mart_trips,
    m.total_trips as monthly_trend_trips
from hour_totals as h
full outer join monthly_totals as m
    on h.month = m.month
where coalesce(h.hour_mart_trips, -1) != coalesce(m.total_trips, -1)
