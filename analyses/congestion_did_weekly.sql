with weekly as (
    select
        cast(extract(isoyear from trip_date) as integer) as iso_year,
        cast(extract(week from trip_date) as integer) as iso_week,
        min(trip_date) as week_start,
        max(trip_date) as week_end,
        count(distinct trip_date) as n_weekdays,
        sum(trips) filter (where zone_relation = 'entering') as entering,
        sum(trips) filter (where zone_relation = 'outside') as outside
    from {{ ref('fct_trips_by_day_zone') }}
    where extract(isodow from trip_date) not in (6, 7)
      and zone_relation in ('entering', 'outside')
      and (
          (trip_date >= date '2024-01-05' and trip_date <= date '2024-03-31')
          or
          (trip_date >= date '2025-01-05' and trip_date <= date '2025-03-31')
      )
    group by 1, 2
)

select
    w24.iso_week,
    w24.week_start as start_2024,
    w24.week_end as end_2024,
    w25.week_start as start_2025,
    w25.week_end as end_2025,
    w24.entering as entering_2024,
    w25.entering as entering_2025,
    w24.outside as outside_2024,
    w25.outside as outside_2025,
    round((w25.entering * 1.0 / w24.entering - 1) * 100, 2) as pct_change_entering,
    round((w25.outside * 1.0 / w24.outside - 1) * 100, 2) as pct_change_outside,
    round(
        ln(w25.entering * 1.0 / w24.entering) - ln(w25.outside * 1.0 / w24.outside),
        4
    ) as log_did_entering
from weekly as w24
inner join weekly as w25
    on w24.iso_week = w25.iso_week
   and w24.iso_year = 2024
   and w25.iso_year = 2025
where w24.n_weekdays = 5
  and w25.n_weekdays = 5
order by w24.iso_week
