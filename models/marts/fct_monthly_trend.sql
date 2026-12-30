with trips as (
    select
        trip_month as month,
        sum(yellow_trips) as yellow_trips,
        sum(fhvhv_trips) as fhvhv_trips,
        sum(total_trips) as total_trips
    from {{ ref('int_trips_by_borough_month') }}
    where trip_month in (
        {% for m in active_analysis_months() %}
        cast('{{ m }}' as date){% if not loop.last %},{% endif %}
        {% endfor %}
    )
    group by 1
),

complaints as (
    select
        cast({{ dbt.date_trunc('month', 'created_datetime') }} as date) as month,
        count(*) as total_complaints,
        sum(
            case
                when complaint_type in (
                    'For Hire Vehicle Complaint',
                    'For Hire Vehicle Report',
                    'FHV Licensee Complaint'
                ) then 1
                else 0
            end
        ) as fhv_complaints
    from {{ ref('stg_311_complaints') }}
    where cast({{ dbt.date_trunc('month', 'created_datetime') }} as date) in (
        {% for m in active_analysis_months() %}
        cast('{{ m }}' as date){% if not loop.last %},{% endif %}
        {% endfor %}
    )
    group by 1
)

select
    t.month,
    {{ dbt.datediff('t.month', dbt.dateadd('month', 1, 't.month'), 'day') }} as days_in_month,
    t.yellow_trips,
    t.fhvhv_trips,
    t.total_trips,
    round(
        t.total_trips * 1.0 / nullif({{ dbt.datediff('t.month', dbt.dateadd('month', 1, 't.month'), 'day') }}, 0),
        0
    ) as trips_per_day,
    coalesce(c.total_complaints, 0) as total_complaints,
    coalesce(c.fhv_complaints, 0) as fhv_complaints,
    round(coalesce(c.total_complaints, 0) * 100000.0 / nullif(t.total_trips, 0), 2) as complaints_per_100k_trips,
    round(coalesce(c.fhv_complaints, 0) * 100000.0 / nullif(t.fhvhv_trips, 0), 2) as fhv_complaints_per_100k_fhvhv_trips
from trips as t
left join complaints as c
    on t.month = c.month
order by t.month
