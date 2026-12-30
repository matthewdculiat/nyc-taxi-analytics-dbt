{% macro active_analysis_months() -%}
    {%- if target.type == 'bigquery' -%}
        {{ return(var('bigquery_analysis_months', ['2025-01-01'])) }}
    {%- else -%}
        {{ return(var('analysis_months')) }}
    {%- endif -%}
{%- endmacro %}
