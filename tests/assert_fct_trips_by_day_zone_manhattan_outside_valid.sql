select
    trip_date,
    service,
    zone_relation,
    hour_of_day,
    trips,
    manhattan_outside_trips
from {{ ref('fct_trips_by_day_zone') }}
where manhattan_outside_trips < 0
   or manhattan_outside_trips > trips
   or (zone_relation != 'outside' and manhattan_outside_trips != 0)
