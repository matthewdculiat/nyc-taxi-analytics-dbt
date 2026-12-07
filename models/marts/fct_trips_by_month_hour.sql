with raw_trips as (
    select
        'yellow' as service,
        pickup_datetime,
        dropoff_datetime,
        pickup_location_id,
        dropoff_location_id
    from {{ ref('stg_yellow_trips') }}

    union all

    select
        'fhvhv' as service,
        pickup_datetime,
        dropoff_datetime,
        pickup_location_id,
        dropoff_location_id
    from {{ ref('stg_fhvhv_trips') }}
),

filtered_trips as (
    select
        t.service,
        cast(date_trunc('month', t.pickup_datetime) as date) as month,
        cast(extract(hour from t.pickup_datetime) as integer) as hour_of_day,
        case
            when extract(isodow from t.pickup_datetime) in (6, 7) then 'weekend'
            else 'weekday'
        end as day_type,
        case
            when pu_cz.location_id is not null and do_cz.location_id is not null then 'within'
            when pu_cz.location_id is null and do_cz.location_id is not null then 'entering'
            when pu_cz.location_id is not null and do_cz.location_id is null then 'leaving'
            else 'outside'
        end as zone_relation,
        date_diff('second', t.pickup_datetime, t.dropoff_datetime) / 60.0 as duration_minutes
    from raw_trips as t
    inner join {{ ref('stg_taxi_zones') }} as pu_z
        on t.pickup_location_id = pu_z.location_id
    left join {{ ref('congestion_zone_ids') }} as pu_cz
        on t.pickup_location_id = pu_cz.location_id
    left join {{ ref('congestion_zone_ids') }} as do_cz
        on t.dropoff_location_id = do_cz.location_id
    where pu_z.borough is not null
      and trim(pu_z.borough) != ''
      and pu_z.borough not in ('Unknown', 'N/A')
      and cast(date_trunc('month', t.pickup_datetime) as date) in (
          {% for m in var("analysis_months") %}
          cast('{{ m }}' as date){% if not loop.last %},{% endif %}
          {% endfor %}
      )
),

month_starts as (
    select unnest(array[
        {% for m in var("analysis_months") %}
        cast('{{ m }}' as date){% if not loop.last %},{% endif %}
        {% endfor %}
    ]) as month
),

calendar_days as (
    select
        ms.month,
        case
            when extract(isodow from cal.day_date) in (6, 7) then 'weekend'
            else 'weekday'
        end as day_type
    from month_starts as ms
    cross join lateral generate_series(
        ms.month,
        ms.month + interval '1 month' - interval '1 day',
        interval '1 day'
    ) as cal(day_date)
),

days_per_month_day_type as (
    select
        month,
        day_type,
        count(*) as day_count
    from calendar_days
    group by 1, 2
)

select
    t.month,
    t.hour_of_day,
    t.day_type,
    t.service,
    t.zone_relation,
    count(*) as trips,
    round(count(*) * 1.0 / nullif(d.day_count, 0), 2) as trips_per_day,
    round(avg(t.duration_minutes), 2) as avg_duration_minutes
from filtered_trips as t
inner join days_per_month_day_type as d
    on t.month = d.month
   and t.day_type = d.day_type
group by
    t.month,
    t.hour_of_day,
    t.day_type,
    t.service,
    t.zone_relation,
    d.day_count
order by
    t.month,
    t.day_type,
    t.hour_of_day,
    t.service,
    t.zone_relation
