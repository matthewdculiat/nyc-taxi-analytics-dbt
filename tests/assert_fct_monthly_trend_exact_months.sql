with expected_months as (
    select unnest(array[
        {% for m in var("analysis_months") %}
        cast('{{ m }}' as date){% if not loop.last %},{% endif %}
        {% endfor %}
    ]) as month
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
