with trips as (
    select
        'yellow' as trip_type,
        pickup_datetime
    from {{ ref('stg_yellow_trips') }}

    union all

    select
        'fhvhv' as trip_type,
        pickup_datetime
    from {{ ref('stg_fhvhv_trips') }}
)

select
    cast(extract(year from pickup_datetime) as integer) as pickup_year,
    cast(extract(hour from pickup_datetime) as integer) as pickup_hour,
    count(*) filter (where trip_type = 'yellow') as yellow_trips,
    count(*) filter (where trip_type = 'fhvhv') as fhvhv_trips,
    count(*) as total_trips
from trips
group by 1, 2
order by 1, 2
