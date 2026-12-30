with raw_trips as (
    select
        'yellow' as service,
        pickup_datetime,
        pickup_location_id,
        dropoff_location_id
    from {{ ref('stg_yellow_trips') }}

    union all

    select
        'fhvhv' as service,
        pickup_datetime,
        pickup_location_id,
        dropoff_location_id
    from {{ ref('stg_fhvhv_trips') }}
)

select
    cast(t.pickup_datetime as date) as trip_date,
    t.service,
    case
        when pu_cz.location_id is not null and do_cz.location_id is not null then 'within'
        when pu_cz.location_id is null and do_cz.location_id is not null then 'entering'
        when pu_cz.location_id is not null and do_cz.location_id is null then 'leaving'
        else 'outside'
    end as zone_relation,
    cast(extract(hour from t.pickup_datetime) as {{ dbt.type_int() }}) as hour_of_day,
    count(*) as trips,
    sum(
        case
            when pu_cz.location_id is null
              and do_cz.location_id is null
              and pu_z.borough = 'Manhattan'
              and do_z.borough = 'Manhattan'
              and t.pickup_location_id not in (103, 104, 105)
              and t.dropoff_location_id not in (103, 104, 105)
            then 1
            else 0
        end
    ) as manhattan_outside_trips
from raw_trips as t
inner join {{ ref('stg_taxi_zones') }} as pu_z
    on t.pickup_location_id = pu_z.location_id
left join {{ ref('stg_taxi_zones') }} as do_z
    on t.dropoff_location_id = do_z.location_id
left join {{ ref('congestion_zone_ids') }} as pu_cz
    on t.pickup_location_id = pu_cz.location_id
left join {{ ref('congestion_zone_ids') }} as do_cz
    on t.dropoff_location_id = do_cz.location_id
where pu_z.borough is not null
  and trim(pu_z.borough) != ''
  and pu_z.borough not in ('Unknown', 'N/A')
  and cast({{ dbt.date_trunc('month', 't.pickup_datetime') }} as date) in (
      {% for m in active_analysis_months() %}
      cast('{{ m }}' as date){% if not loop.last %},{% endif %}
      {% endfor %}
  )
group by 1, 2, 3, 4
order by 1, 2, 3, 4
