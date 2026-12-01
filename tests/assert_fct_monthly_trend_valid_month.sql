select
    month
from {{ ref('fct_monthly_trend') }}
where month < cast('{{ var("trend_start", "2025-01-01") }}' as date)
   or month > cast('{{ var("trend_end", "2025-03-01") }}' as date)
