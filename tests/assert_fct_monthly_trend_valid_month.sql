select
    month
from {{ ref('fct_monthly_trend') }}
where month not in (
    {% for m in active_analysis_months() %}
    cast('{{ m }}' as date){% if not loop.last %},{% endif %}
    {% endfor %}
)
