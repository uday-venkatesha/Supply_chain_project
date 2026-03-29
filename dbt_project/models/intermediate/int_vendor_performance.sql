-- models/intermediate/int_vendor_performance.sql
-- Aggregates shipment-level data to vendor-level performance metrics.
-- Joins all 3 staging sources. This is the core analytical entity.
-- Materialized as table — expensive join, queried heavily by marts.

with shipments as (
    select * from {{ ref('stg_shipments') }}
),

vendors as (
    select * from {{ ref('stg_vendors') }}
),

inventory as (
    select
        vendor_id,
        count(*)                                        as total_sku_snapshots,
        avg(days_of_supply)                             as avg_days_of_supply,
        sum(case when is_stockout then 1 else 0 end)    as total_stockout_events,
        avg(inventory_value_usd)                        as avg_inventory_value_usd
    from {{ ref('stg_inventory') }}
    group by vendor_id
),

shipment_agg as (
    select
        vendor_id,
        supplier_tier,
        region,
        count(*)                                            as total_shipments,
        sum(case when is_delayed     then 1 else 0 end)    as total_delayed,
        sum(case when not is_delayed then 1 else 0 end)    as total_on_time,
        avg(case when is_delayed     then 1.0 else 0.0 end) as delay_rate,
        avg(delay_days)                                     as avg_delay_days,
        avg(lead_time_days)                                 as avg_lead_time_days,
        stddev(lead_time_days)                              as stddev_lead_time_days,
        sum(shipment_value_usd)                             as total_shipment_value_usd,
        sum(freight_cost_usd)                               as total_freight_cost_usd,
        sum(case when is_delayed then delay_days * freight_cost_usd / nullif(lead_time_days, 0) else 0 end)
                                                            as estimated_delay_cost_usd,
        -- Disruption breakdown
        sum(case when disruption_type = 'Port Congestion'   then 1 else 0 end) as port_congestion_count,
        sum(case when disruption_type = 'Customs Delay'     then 1 else 0 end) as customs_delay_count,
        sum(case when disruption_type = 'Carrier Capacity'  then 1 else 0 end) as carrier_capacity_count,
        sum(case when disruption_type = 'Weather Event'     then 1 else 0 end) as weather_event_count,
        sum(case when disruption_type = 'Supplier Stockout' then 1 else 0 end) as supplier_stockout_count,
        -- Delay severity distribution
        sum(case when delay_severity = 'on_time'        then 1 else 0 end) as severity_on_time,
        sum(case when delay_severity = 'minor_delay'    then 1 else 0 end) as severity_minor,
        sum(case when delay_severity = 'moderate_delay' then 1 else 0 end) as severity_moderate,
        sum(case when delay_severity = 'severe_delay'   then 1 else 0 end) as severity_severe

    from shipments
    group by vendor_id, supplier_tier, region
)

select
    v.vendor_id,
    v.vendor_name,
    v.country,
    v.region,
    v.supplier_tier,
    v.tier_label,
    v.product_category,
    v.is_active,
    v.annual_spend_usd,
    v.quality_score,

    -- Shipment performance
    s.total_shipments,
    s.total_delayed,
    s.total_on_time,
    round(s.delay_rate * 100, 2)                            as delay_rate_pct,
    round(s.avg_delay_days::numeric, 2)                     as avg_delay_days,
    round(s.avg_lead_time_days::numeric, 2)                 as avg_lead_time_days,
    round(s.stddev_lead_time_days::numeric, 2)              as stddev_lead_time_days,
    round(s.total_shipment_value_usd::numeric, 2)           as total_shipment_value_usd,
    round(s.total_freight_cost_usd::numeric, 2)             as total_freight_cost_usd,
    round(s.estimated_delay_cost_usd::numeric, 2)           as estimated_delay_cost_usd,

    -- Disruption types
    s.port_congestion_count,
    s.customs_delay_count,
    s.carrier_capacity_count,
    s.weather_event_count,
    s.supplier_stockout_count,

    -- Severity
    s.severity_on_time,
    s.severity_minor,
    s.severity_moderate,
    s.severity_severe,

    -- Inventory context
    coalesce(i.avg_days_of_supply, 0)                       as avg_days_of_supply,
    coalesce(i.total_stockout_events, 0)                    as total_stockout_events,
    coalesce(i.avg_inventory_value_usd, 0)                  as avg_inventory_value_usd,

    -- Vendor performance score (composite: 0-100)
    round(
        (v.quality_score * 0.3)
        + ((1 - s.delay_rate) * 100 * 0.4)
        + (greatest(0, 100 - s.avg_delay_days * 5) * 0.3)
    , 1)                                                     as vendor_performance_score

from vendors v
left join shipment_agg s using (vendor_id)
left join inventory    i using (vendor_id)