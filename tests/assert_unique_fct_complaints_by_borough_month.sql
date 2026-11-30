select
    borough,
    month,
    count(*) as row_count
from {{ ref('fct_complaints_by_borough_month') }}
group by 1, 2
having count(*) > 1
