-- models/marts/mart_vendor_scorecard.sql
-- Final vendor scorecard for Looker dashboard.
-- One row per vendor. Adds tier benchmarks and reallocation flags.

with vendor_perf as (
    select * from {{ ref('int_vendor_performance') }}
),

-- Tier-level benchmarks for relative scoring
tier_benchmarks as (
    select
        supplier_tier,
        avg(delay_rate_pct)             as tier_avg_delay_rate,
        avg(avg_lead_time_days)         as tier_avg_lead_time,
        avg(vendor_performance_score)   as tier_avg_score,
        percentile_cont(0.75) within group (order by delay_rate_pct)
                                        as tier_p75_delay_rate
    from vendor_perf
    where total_shipments >= 10
    group by supplier_tier
)

select
    vp.vendor_id,
    vp.vendor_name,
    vp.country,
    vp.region,
    vp.supplier_tier,
    vp.tier_label,
    vp.product_category,
    vp.is_active,
    vp.annual_spend_usd,
    vp.quality_score,

    -- Core KPIs
    vp.total_shipments,
    vp.delay_rate_pct,
    vp.avg_lead_time_days,
    vp.avg_delay_days,
    vp.estimated_delay_cost_usd,
    vp.vendor_performance_score,

    -- Tier comparison
    tb.tier_avg_delay_rate,
    tb.tier_avg_lead_time,
    tb.tier_avg_score,
    round(vp.delay_rate_pct - tb.tier_avg_delay_rate, 2)   as delay_rate_vs_tier_avg,
    round(vp.vendor_performance_score - tb.tier_avg_score, 1) as score_vs_tier_avg,

    -- Performance tier classification (for Looker color coding)
    case
        when vp.vendor_performance_score >= 85  then 'excellent'
        when vp.vendor_performance_score >= 70  then 'good'
        when vp.vendor_performance_score >= 55  then 'needs_improvement'
        else                                         'at_risk'
    end                                             as performance_classification,

    -- Reallocation candidate flag (drives $310K cost recovery recommendation)
    case
        when vp.delay_rate_pct > tb.tier_p75_delay_rate
         and vp.estimated_delay_cost_usd > 5000
         and vp.total_shipments >= 50
        then true
        else false
    end                                             as is_reallocation_candidate,

    vp.estimated_delay_cost_usd                     as recoverable_cost_if_reallocated_usd,

    -- Disruption profile (most common disruption type)
    greatest(
        vp.port_congestion_count, vp.customs_delay_count,
        vp.carrier_capacity_count, vp.weather_event_count,
        vp.supplier_stockout_count
    )                                               as max_disruption_count,

    -- Inventory health
    vp.avg_days_of_supply,
    vp.total_stockout_events,

    -- Metadata
    current_timestamp                               as mart_refreshed_at

from vendor_perf vp
left join tier_benchmarks tb using (supplier_tier)
where vp.total_shipments is not null
order by vp.vendor_performance_score desc nulls last