with trips as (
    select
        'yellow' as trip_type,
        pickup_datetime,
        pickup_location_id
    from {{ ref('stg_yellow_trips') }}

    union all

    select
        'fhvhv' as trip_type,
        pickup_datetime,
        pickup_location_id
    from {{ ref('stg_fhvhv_trips') }}
)

select
    trim(z.borough) as borough,
    cast({{ dbt.date_trunc('month', 't.pickup_datetime') }} as date) as trip_month,
    sum(case when t.trip_type = 'yellow' then 1 else 0 end) as yellow_trips,
    sum(case when t.trip_type = 'fhvhv' then 1 else 0 end) as fhvhv_trips,
    count(*) as total_trips
from trips as t
inner join {{ ref('stg_taxi_zones') }} as z
    on t.pickup_location_id = z.location_id
where z.borough is not null
  and trim(z.borough) != ''
  and z.borough not in ('Unknown', 'N/A')
  and cast({{ dbt.date_trunc('month', 't.pickup_datetime') }} as date) in (
      {% for m in active_analysis_months() %}
      cast('{{ m }}' as date){% if not loop.last %},{% endif %}
      {% endfor %}
  )
group by 1, 2
