with base as (
    select
        cast(extract(year from trip_date) as integer) as yr,
        case
            when hour_of_day between 7 and 9 then 'AM rush (7-9am)'
            when hour_of_day between 10 and 15 then 'Midday (10am-3pm)'
            when hour_of_day between 16 and 18 then 'PM rush (4-6pm)'
            when hour_of_day between 20 and 23 then 'Late eve (8-11pm)'
            else 'Other'
        end as period,
        zone_relation,
        trips
    from {{ ref('fct_trips_by_day_zone') }}
    where extract(isodow from trip_date) not in (6, 7)
      and zone_relation in ('entering', 'within', 'outside')
      and (
          (trip_date >= date '2024-01-05' and trip_date <= date '2024-03-31')
          or
          (trip_date >= date '2025-01-05' and trip_date <= date '2025-03-31')
      )
),

weekday_counts as (
    select
        cast(extract(year from trip_date) as integer) as yr,
        count(distinct trip_date) as weekdays
    from {{ ref('fct_trips_by_day_zone') }}
    where extract(isodow from trip_date) not in (6, 7)
      and (
          (trip_date >= date '2024-01-05' and trip_date <= date '2024-03-31')
          or
          (trip_date >= date '2025-01-05' and trip_date <= date '2025-03-31')
      )
    group by 1
),

by_period as (
    select
        b.yr,
        b.period,
        sum(b.trips) filter (where b.zone_relation = 'entering') as entering,
        sum(b.trips) filter (where b.zone_relation = 'within') as within_trips,
        sum(b.trips) filter (where b.zone_relation = 'outside') as outside,
        w.weekdays
    from base as b
    inner join weekday_counts as w
        on b.yr = w.yr
    where b.period != 'Other'
    group by 1, 2, 6

    union all

    select
        b.yr,
        'All 24h' as period,
        sum(b.trips) filter (where b.zone_relation = 'entering') as entering,
        sum(b.trips) filter (where b.zone_relation = 'within') as within_trips,
        sum(b.trips) filter (where b.zone_relation = 'outside') as outside,
        w.weekdays
    from base as b
    inner join weekday_counts as w
        on b.yr = w.yr
    group by 1, 2, 6
)

select
    p24.period,
    round(p24.entering * 1.0 / p24.weekdays, 0) as entering_per_day_24,
    round(p25.entering * 1.0 / p25.weekdays, 0) as entering_per_day_25,
    round((p25.entering * 1.0 / p24.entering - 1) * 100, 2) as pct_change_entering,
    round(p24.outside * 1.0 / p24.weekdays, 0) as outside_per_day_24,
    round(p25.outside * 1.0 / p25.weekdays, 0) as outside_per_day_25,
    round((p25.outside * 1.0 / p24.outside - 1) * 100, 2) as pct_change_outside,
    round(
        ((p25.entering * 1.0 / p24.entering - 1) - (p25.outside * 1.0 / p24.outside - 1)) * 100,
        2
    ) as did_pp_entering,
    round(
        ln(p25.entering * 1.0 / p24.entering) - ln(p25.outside * 1.0 / p24.outside),
        4
    ) as log_did_entering,
    round(
        ln(p25.within_trips * 1.0 / p24.within_trips) - ln(p25.outside * 1.0 / p24.outside),
        4
    ) as log_did_within
from by_period as p24
inner join by_period as p25
    on p24.period = p25.period
where p24.yr = 2024
  and p25.yr = 2025
order by
    case p24.period
        when 'AM rush (7-9am)' then 1
        when 'Midday (10am-3pm)' then 2
        when 'PM rush (4-6pm)' then 3
        when 'Late eve (8-11pm)' then 4
        else 5
    end
