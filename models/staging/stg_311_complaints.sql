select
    cast(unique_key as {{ dbt.type_bigint() }}) as complaint_id,
    cast(created_date as {{ dbt.type_timestamp() }}) as created_datetime,
    cast(closed_date as {{ dbt.type_timestamp() }}) as closed_datetime,
    cast(agency as {{ dbt.type_string() }}) as agency,
    cast(complaint_type as {{ dbt.type_string() }}) as complaint_type,
    cast(descriptor as {{ dbt.type_string() }}) as descriptor,
    cast(descriptor_2 as {{ dbt.type_string() }}) as descriptor_2,
    cast(location_type as {{ dbt.type_string() }}) as location_type,
    cast(incident_zip as {{ dbt.type_string() }}) as incident_zip,
    cast(borough as {{ dbt.type_string() }}) as borough,
    cast(status as {{ dbt.type_string() }}) as status,
    cast(open_data_channel_type as {{ dbt.type_string() }}) as open_data_channel_type,
    cast(vehicle_type as {{ dbt.type_string() }}) as vehicle_type,
    cast(taxi_company_borough as {{ dbt.type_string() }}) as taxi_company_borough,
    cast(taxi_pick_up_location as {{ dbt.type_string() }}) as taxi_pick_up_location,
    cast(latitude as {{ dbt.type_float() }}) as latitude,
    cast(longitude as {{ dbt.type_float() }}) as longitude
from {{ source('nyc_311', 'taxi_complaints') }}
