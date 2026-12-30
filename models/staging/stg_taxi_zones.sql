select
    cast(LocationID as {{ dbt.type_int() }}) as location_id,
    cast(Borough as {{ dbt.type_string() }}) as borough,
    cast(Zone as {{ dbt.type_string() }}) as zone_name,
    cast(service_zone as {{ dbt.type_string() }}) as service_zone
from {{ source('nyc_tlc', 'taxi_zones') }}
