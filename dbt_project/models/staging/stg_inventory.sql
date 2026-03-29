-- models/staging/stg_inventory.sql
-- Cleans raw inventory snapshots. Adds risk flags for downstream analysis.

with source as (
    select * from {{ source('raw', 'inventory') }}
),

cleaned as (
    select
        inventory_id,
        vendor_id,
        sku,
        product_category,
        snapshot_date::date                         as snapshot_date,
        quantity_on_hand::integer                   as qty_on_hand,
        quantity_on_order::integer                  as qty_on_order,
        days_of_supply::numeric(6,1)                as days_of_supply,
        stockout_flag::boolean                      as is_stockout,
        warehouse_location,
        unit_cost_usd::numeric(12,2)                as unit_cost_usd,
        created_at::timestamptz                     as loaded_at,

        -- Derived
        (quantity_on_hand::integer * unit_cost_usd::numeric) as inventory_value_usd,

        case
            when stockout_flag                  then 'stockout'
            when days_of_supply < 7             then 'critical'
            when days_of_supply < 14            then 'low'
            when days_of_supply < 30            then 'adequate'
            else                                     'healthy'
        end                                         as inventory_risk_level

    from source
    where inventory_id is not null
      and vendor_id    is not null
)

select * from cleaned