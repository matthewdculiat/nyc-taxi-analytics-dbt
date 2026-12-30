with expected_months as (
    {% for m in active_analysis_months() %}
    select cast('{{ m }}' as date) as month
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
),

actual_months as (
    select month
    from {{ ref('fct_monthly_trend') }}
)

select
    coalesce(e.month, a.month) as month
from expected_months as e
full outer join actual_months as a
    on e.month = a.month
where e.month is null
   or a.month is null
