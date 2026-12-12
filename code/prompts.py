"""All prompts and tool descriptions. English only; no case- or template-specific content."""

TOOL_DESCRIPTIONS: dict[str, str] = {
    "get_case_brief": (
        "Use first. Returns the request row (question, as_of cutoff, decision_deadline, budget_usd, objective, "
        "success_event, outcome/incentive values, secondary metric, operator and limit) and the campaign brief. "
        "No inputs."),
    "list_scopes": (
        "Returns this case's scopes: country, region, audience, platform, channel, device, OS, language, age band, "
        "eligible (1/0) and max_spend_usd. Only eligible scopes can be funded. No inputs."),
    "list_ads": (
        "Returns the campaign's ads: ad_id, copy, CTA, media_path, ad_source ('campaign' = client ad you may fund, "
        "'peer' = another brand, benchmark only). No inputs."),
    "get_performance": (
        "Returns every delivery in this case's scopes plus peer deliveries, each with its scope, spend, "
        "impressions, clicks, outcome events (latest report visible at the cutoff, status confirmed/pending/"
        "unavailable, measurement definition) and secondary metrics with counts. Also 'by_ad_scope': client "
        "ad x scope summaries pooled over their deliveries, with computed cost per success event and the "
        "secondary rate with meets_limit. Use these computed values; do not recompute. No inputs."),
    "get_ad_limits": (
        "Returns ad-specific spend or capacity limits for this case's scopes reported by the cutoff, with "
        "in_effect. A limit in effect caps that ad in that scope below the scope cap. No inputs."),
    "get_ab_tests": (
        "Returns completed A/B comparisons involving this case's deliveries: arms, their deliveries, assignment, "
        "changed element, what was held fixed, and pooled primary/secondary results per arm. No inputs."),
    "get_video_segments": (
        "Input: delivery_id of a video delivery in this case. Returns playback retention and CTA clicks per "
        "timestamp window (ms from the start of the original video). Use when choosing what to edit or test."),
    "view_creative": (
        "Input: ad_id. Returns the ad copy and CTA, then its image(s) or video frames labelled with timestamps. "
        "Use when a creative detail could change what you fund or test; cite exact timestamps, image details or "
        "copy lines."),
    "calc_metrics": (
        "Input: delivery_ids (list), optional event (defaults to the success event) and secondary_metric "
        "(defaults to the request's). Pools spend, outcomes and secondary counts across those deliveries and "
        "returns cost per outcome and the secondary rate. Use for custom counts the request defines, or to pool "
        "test arms."),
    "calc_test_cost": (
        "Input: arm_prices (list of USD), fees (USD), budget_after_rollout (USD), optional ready_by and deadline "
        "(YYYY-MM-DD). Returns estimated_cost_usd, available_for_test_usd, fits_budget and fits_deadline (only "
        "when a deadline is given). Use whenever the request gives test prices or a date for the result."),
    "check_plan": (
        "Input: allocations, a list of {ad_variant_id, scope: {scope_id}, allocation_usd}. Checks campaign ad, "
        "eligible scope, scope cap, ad limits in effect and budget. Returns ok, errors and unallocated_budget_usd. "
        "Call before your final answer."),
}
