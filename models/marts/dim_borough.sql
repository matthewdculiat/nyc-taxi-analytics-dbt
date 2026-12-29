select
    borough_key,
    borough
from {{ ref('boroughs') }}
