-- models/staging/stg_shipments.sql
-- Cleans raw shipments. Adds computed on-time flag and delay bucket.
-- Materialized as view — cheap to query, always fresh from raw.

with source as (
    select * from {{ source('raw', 'shipments') }}
),

cleaned as (
    select
        shipment_id,
        vendor_id,
        region,
        product_category,
        ship_date::date                             as ship_date,
        scheduled_delivery::date                    as scheduled_delivery_date,
        actual_delivery::date                       as actual_delivery_date,
        lead_time_days::numeric(6,1)                as lead_time_days,
        delay_days::numeric(6,1)                    as delay_days,
        is_delayed::boolean                         as is_delayed,
        disruption_type,
        shipment_value_usd::numeric(18,2)           as shipment_value_usd,
        freight_cost_usd::numeric(18,2)             as freight_cost_usd,
        supplier_tier::integer                      as supplier_tier,
        ab_test_flag::boolean                       as is_ab_test_shipment,
        routing_strategy,
        created_at::timestamptz                     as loaded_at,

        -- Derived fields
        case
            when is_delayed = false then 'on_time'
            when delay_days <= 3    then 'minor_delay'
            when delay_days <= 7    then 'moderate_delay'
            else                         'severe_delay'
        end                                         as delay_severity,

        extract(year  from ship_date::date)::integer as ship_year,
        extract(month from ship_date::date)::integer as ship_month,
        extract(quarter from ship_date::date)::integer as ship_quarter

    from source
    where shipment_id is not null
      and vendor_id   is not null
      and ship_date   is not null
)

select * from cleaned