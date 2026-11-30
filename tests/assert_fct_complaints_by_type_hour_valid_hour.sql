select
    complaint_type,
    hour_of_day
from {{ ref('fct_complaints_by_type_hour') }}
where hour_of_day < 0
   or hour_of_day > 23
