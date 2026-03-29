-- models/staging/stg_vendors.sql
-- Cleans and standardises the vendor master from raw.vendors.
-- One row per vendor. No aggregation here — pure renaming + casting.

with source as (
    select * from {{ source('raw', 'vendors') }}
),

renamed as (
    select
        vendor_id,
        vendor_name,
        country,
        region,
        supplier_tier::integer                          as supplier_tier,
        tier_label,
        product_category,
        contract_start::date                            as contract_start_date,
        is_active::boolean                              as is_active,
        annual_spend_usd::numeric(18,2)                 as annual_spend_usd,
        quality_score::numeric(5,1)                     as quality_score,

        -- Derived
        case when is_active then 'active' else 'inactive' end as vendor_status,
        created_at::timestamptz                         as loaded_at

    from source
    where vendor_id is not null
)

select * from renamed