select
    borough,
    trip_month
from {{ ref('int_trips_by_borough_month') }}
where trip_month not in (
    {% for m in active_analysis_months() %}
    cast('{{ m }}' as date){% if not loop.last %},{% endif %}
    {% endfor %}
)
