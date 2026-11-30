select
    complaint_type,
    hour_of_day,
    count(*) as row_count
from {{ ref('fct_complaints_by_type_hour') }}
group by 1, 2
having count(*) > 1
