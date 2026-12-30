{% macro did_outside_trips_expr(table_alias='') -%}
    {%- set control_group = var('control_group', 'all_outside') -%}
    {%- set prefix = (table_alias ~ '.') if table_alias else '' -%}
    {%- if control_group == 'all_outside' -%}
        sum(case when {{ prefix }}zone_relation = 'outside' then {{ prefix }}trips else 0 end)
    {%- elif control_group == 'manhattan_outside' -%}
        sum({{ prefix }}manhattan_outside_trips)
    {%- else -%}
        {{ exceptions.raise_compiler_error("Invalid control_group '" ~ control_group ~ "'. Expected 'all_outside' or 'manhattan_outside'.") }}
    {%- endif -%}
{%- endmacro %}
