with complaints as (
    select
        case upper(trim(coalesce(borough, '')))
            when '' then 'Unspecified'
            when 'UNSPECIFIED' then 'Unspecified'
            when 'MANHATTAN' then 'Manhattan'
            when 'QUEENS' then 'Queens'
            when 'BROOKLYN' then 'Brooklyn'
            when 'BRONX' then 'Bronx'
            when 'STATEN ISLAND' then 'Staten Island'
            else trim(borough)
        end as borough,
        cast({{ dbt.date_trunc('month', 'created_datetime') }} as date) as month,
        count(*) as complaint_count
    from {{ ref('stg_311_complaints') }}
    group by 1, 2
),

trips as (
    select
        borough,
        trip_month,
        yellow_trips,
        fhvhv_trips,
        total_trips
    from {{ ref('int_trips_by_borough_month') }}
)

select
    c.borough,
    c.month,
    c.complaint_count,
    t.yellow_trips,
    t.fhvhv_trips,
    t.total_trips,
    round(c.complaint_count * 10000.0 / nullif(t.total_trips, 0), 2) as complaints_per_10k_trips
from complaints as c
left join trips as t
    on c.borough = t.borough
   and c.month = t.trip_month
order by c.month, c.complaint_count desc
