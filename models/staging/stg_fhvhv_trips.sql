{% if target.type == 'bigquery' %}
select
    cast(pickup_datetime as {{ dbt.type_timestamp() }}) as pickup_datetime,
    cast(dropoff_datetime as {{ dbt.type_timestamp() }}) as dropoff_datetime,
    cast(PULocationID as {{ dbt.type_int() }}) as pickup_location_id,
    cast(DOLocationID as {{ dbt.type_int() }}) as dropoff_location_id
from {{ source('nyc_tlc', 'fhvhv_trips') }}
{% else %}
select
    cast(hvfhs_license_num as {{ dbt.type_string() }}) as hvfhs_license_num,
    cast(dispatching_base_num as {{ dbt.type_string() }}) as dispatching_base_num,
    cast(originating_base_num as {{ dbt.type_string() }}) as originating_base_num,
    cast(request_datetime as {{ dbt.type_timestamp() }}) as request_datetime,
    cast(on_scene_datetime as {{ dbt.type_timestamp() }}) as on_scene_datetime,
    cast(pickup_datetime as {{ dbt.type_timestamp() }}) as pickup_datetime,
    cast(dropoff_datetime as {{ dbt.type_timestamp() }}) as dropoff_datetime,
    cast(PULocationID as {{ dbt.type_int() }}) as pickup_location_id,
    cast(DOLocationID as {{ dbt.type_int() }}) as dropoff_location_id,
    cast(trip_miles as {{ dbt.type_float() }}) as trip_distance_miles,
    cast(trip_time as {{ dbt.type_bigint() }}) as trip_duration_seconds,
    cast(base_passenger_fare as {{ dbt.type_float() }}) as base_passenger_fare,
    cast(tolls as {{ dbt.type_float() }}) as tolls_amount,
    cast(bcf as {{ dbt.type_float() }}) as black_car_fund_amount,
    cast(sales_tax as {{ dbt.type_float() }}) as sales_tax_amount,
    cast(congestion_surcharge as {{ dbt.type_float() }}) as congestion_surcharge,
    cast(airport_fee as {{ dbt.type_float() }}) as airport_fee,
    cast(tips as {{ dbt.type_float() }}) as tip_amount,
    cast(driver_pay as {{ dbt.type_float() }}) as driver_pay_amount,
    cast(shared_request_flag as {{ dbt.type_string() }}) as shared_request_flag,
    cast(shared_match_flag as {{ dbt.type_string() }}) as shared_match_flag,
    cast(access_a_ride_flag as {{ dbt.type_string() }}) as access_a_ride_flag,
    cast(wav_request_flag as {{ dbt.type_string() }}) as wav_request_flag,
    cast(wav_match_flag as {{ dbt.type_string() }}) as wav_match_flag,
    cast(cbd_congestion_fee as {{ dbt.type_float() }}) as cbd_congestion_fee
from {{ source('nyc_tlc', 'fhvhv_trips') }}
{% endif %}
