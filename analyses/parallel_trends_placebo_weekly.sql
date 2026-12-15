-- Placebo weekly DiD: 2024 (fake "post") vs 2023 (pre), weekdays Jan 5-Mar 31.
-- Excludes partial ISO week W01 (2 weekdays in 2023, 1 weekday in 2024) so only full 5-weekday weeks W02-W13 are compared.
with weekly as (
    select
        cast(extract(isoyear from trip_date) as integer) as iso_year,
        cast(extract(week from trip_date) as integer) as iso_week,
        min(trip_date) as week_start,
        max(trip_date) as week_end,
        count(distinct trip_date) as n_weekdays,
        sum(trips) filter (where zone_relation = 'entering') as entering,
        {{ did_outside_trips_expr() }} as outside
    from {{ ref('fct_trips_by_day_zone') }}
    where extract(isodow from trip_date) not in (6, 7)
      and zone_relation in ('entering', 'outside')
      and (
          (trip_date >= date '2023-01-05' and trip_date <= date '2023-03-31')
          or
          (trip_date >= date '2024-01-05' and trip_date <= date '2024-03-31')
      )
    group by 1, 2
)

select
    w23.iso_week,
    w23.week_start as start_2023,
    w23.week_end as end_2023,
    w24.week_start as start_2024,
    w24.week_end as end_2024,
    w23.entering as entering_2023,
    w24.entering as entering_2024,
    w23.outside as outside_2023,
    w24.outside as outside_2024,
    round((w24.entering * 1.0 / w23.entering - 1) * 100, 2) as pct_change_entering,
    round((w24.outside * 1.0 / w23.outside - 1) * 100, 2) as pct_change_outside,
    round(
        ln(w24.entering * 1.0 / w23.entering) - ln(w24.outside * 1.0 / w23.outside),
        4
    ) as log_did_entering
from weekly as w23
inner join weekly as w24
    on w23.iso_week = w24.iso_week
   and w23.iso_year = 2023
   and w24.iso_year = 2024
where w23.n_weekdays = 5
  and w24.n_weekdays = 5
  and w23.iso_week != 1
order by w23.iso_week
