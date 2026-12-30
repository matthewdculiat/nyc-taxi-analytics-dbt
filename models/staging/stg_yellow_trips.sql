{% if target.type == 'bigquery' %}
select
    cast(tpep_pickup_datetime as {{ dbt.type_timestamp() }}) as pickup_datetime,
    cast(tpep_dropoff_datetime as {{ dbt.type_timestamp() }}) as dropoff_datetime,
    cast(PULocationID as {{ dbt.type_int() }}) as pickup_location_id,
    cast(DOLocationID as {{ dbt.type_int() }}) as dropoff_location_id
from {{ source('nyc_tlc', 'yellow_trips') }}
{% else %}
select
    cast(VendorID as {{ dbt.type_int() }}) as vendor_id,
    cast(tpep_pickup_datetime as {{ dbt.type_timestamp() }}) as pickup_datetime,
    cast(tpep_dropoff_datetime as {{ dbt.type_timestamp() }}) as dropoff_datetime,
    cast(passenger_count as {{ dbt.type_int() }}) as passenger_count,
    cast(trip_distance as {{ dbt.type_float() }}) as trip_distance_miles,
    cast(RatecodeID as {{ dbt.type_int() }}) as rate_code_id,
    cast(store_and_fwd_flag as {{ dbt.type_string() }}) as store_and_fwd_flag,
    cast(PULocationID as {{ dbt.type_int() }}) as pickup_location_id,
    cast(DOLocationID as {{ dbt.type_int() }}) as dropoff_location_id,
    cast(payment_type as {{ dbt.type_int() }}) as payment_type_id,
    cast(fare_amount as {{ dbt.type_float() }}) as fare_amount,
    cast(extra as {{ dbt.type_float() }}) as extra_amount,
    cast(mta_tax as {{ dbt.type_float() }}) as mta_tax_amount,
    cast(tip_amount as {{ dbt.type_float() }}) as tip_amount,
    cast(tolls_amount as {{ dbt.type_float() }}) as tolls_amount,
    cast(improvement_surcharge as {{ dbt.type_float() }}) as improvement_surcharge,
    cast(total_amount as {{ dbt.type_float() }}) as total_amount,
    cast(congestion_surcharge as {{ dbt.type_float() }}) as congestion_surcharge,
    cast(Airport_fee as {{ dbt.type_float() }}) as airport_fee,
    cast(cbd_congestion_fee as {{ dbt.type_float() }}) as cbd_congestion_fee
from {{ source('nyc_tlc', 'yellow_trips') }}
{% endif %}
