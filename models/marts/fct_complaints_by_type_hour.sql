with complaints as (
    select
        cast(extract(year from created_datetime) as {{ dbt.type_int() }}) as year,
        complaint_type,
        cast(extract(hour from created_datetime) as {{ dbt.type_int() }}) as hour_of_day,
        count(*) as complaint_count
    from {{ ref('stg_311_complaints') }}
    group by 1, 2, 3
),

trips as (
    select
        pickup_year,
        pickup_hour,
        yellow_trips,
        fhvhv_trips,
        total_trips
    from {{ ref('int_trips_by_hour') }}
)

select
    c.year,
    c.complaint_type,
    c.hour_of_day,
    c.complaint_count,
    t.yellow_trips,
    t.fhvhv_trips,
    t.total_trips,
    case c.complaint_type
        when 'For Hire Vehicle Complaint' then t.fhvhv_trips
        when 'Taxi Complaint' then t.yellow_trips
        else t.total_trips
    end as matching_trips,
    round(c.complaint_count * 100000.0 / nullif(t.total_trips, 0), 2) as complaints_per_100k_trips,
    round(
        c.complaint_count * 100000.0 / nullif(
            case c.complaint_type
                when 'For Hire Vehicle Complaint' then t.fhvhv_trips
                when 'Taxi Complaint' then t.yellow_trips
                else t.total_trips
            end,
            0
        ),
        2
    ) as complaints_per_100k_matching_trips
from complaints as c
left join trips as t
    on c.year = t.pickup_year
   and c.hour_of_day = t.pickup_hour
order by c.year, c.complaint_count desc, c.complaint_type, c.hour_of_day
