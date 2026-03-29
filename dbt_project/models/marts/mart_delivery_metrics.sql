-- models/marts/mart_delivery_metrics.sql
-- Monthly delivery performance by region + tier.
-- Powers the OTD trend lines and heatmaps in Looker.

with shipments as (
    select * from {{ ref('stg_shipments') }}
),

monthly_agg as (
    select
        ship_year,
        ship_month,
        ship_quarter,
        region,
        supplier_tier,
        product_category,

        count(*)                                                as total_shipments,
        sum(case when is_delayed     then 1 else 0 end)        as delayed_shipments,
        sum(case when not is_delayed then 1 else 0 end)        as on_time_shipments,
        round(avg(case when is_delayed then 1.0 else 0.0 end) * 100, 2)
                                                                as delay_rate_pct,
        round(avg(lead_time_days)::numeric, 2)                 as avg_lead_time_days,
        round(avg(delay_days)::numeric, 2)                     as avg_delay_days,
        round(sum(shipment_value_usd)::numeric, 2)             as total_shipment_value_usd,
        round(sum(freight_cost_usd)::numeric, 2)               as total_freight_cost_usd,

        -- OTD rate (inverse of delay rate, used in Looker KPI tiles)
        round((1 - avg(case when is_delayed then 1.0 else 0.0 end)) * 100, 2)
                                                                as otd_rate_pct,

        -- Delay severity breakdown
        sum(case when delay_severity = 'minor_delay'    then 1 else 0 end) as minor_delays,
        sum(case when delay_severity = 'moderate_delay' then 1 else 0 end) as moderate_delays,
        sum(case when delay_severity = 'severe_delay'   then 1 else 0 end) as severe_delays,

        -- Disruption breakdown
        sum(case when disruption_type = 'Port Congestion'   then 1 else 0 end) as port_congestion,
        sum(case when disruption_type = 'Customs Delay'     then 1 else 0 end) as customs_delay,
        sum(case when disruption_type = 'Weather Event'     then 1 else 0 end) as weather_event,
        sum(case when disruption_type = 'Supplier Stockout' then 1 else 0 end) as supplier_stockout,
        sum(case when disruption_type = 'Carrier Capacity'  then 1 else 0 end) as carrier_capacity,

        current_timestamp                                       as mart_refreshed_at

    from shipments
    group by ship_year, ship_month, ship_quarter, region, supplier_tier, product_category
)

select
    -- Date spine for easy Looker filtering
    make_date(ship_year, ship_month, 1)             as month_start_date,
    ship_year,
    ship_month,
    ship_quarter,
    region,
    supplier_tier,
    product_category,
    total_shipments,
    delayed_shipments,
    on_time_shipments,
    delay_rate_pct,
    otd_rate_pct,
    avg_lead_time_days,
    avg_delay_days,
    total_shipment_value_usd,
    total_freight_cost_usd,
    minor_delays,
    moderate_delays,
    severe_delays,
    port_congestion,
    customs_delay,
    weather_event,
    supplier_stockout,
    carrier_capacity,
    mart_refreshed_at

from monthly_agg
order by ship_year, ship_month, region, supplier_tier