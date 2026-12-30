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
    cast(extract(year from pickup_datetime) as {{ dbt.type_int() }}) as pickup_year,
    cast(extract(hour from pickup_datetime) as {{ dbt.type_int() }}) as pickup_hour,
    sum(case when trip_type = 'yellow' then 1 else 0 end) as yellow_trips,
    sum(case when trip_type = 'fhvhv' then 1 else 0 end) as fhvhv_trips,
    count(*) as total_trips
from trips
group by 1, 2
order by 1, 2
