"""v3 Upgrade 3: A/B pitch testing & conversion funnel analytics."""

from __future__ import annotations

from typing import Any, Dict, List


def compute_ab_variant_metrics(leads: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Aggregate delivery, reply, positive sentiment, click, and booking rates per A/B variant."""
    buckets: Dict[str, Dict[str, Any]] = {}

    for lead in leads:
        variant = (lead.get("ab_variant") or "A").strip().upper()
        if variant not in buckets:
            buckets[variant] = {
                "variant": variant,
                "total": 0,
                "delivered": 0,
                "replied": 0,
                "positive": 0,
                "booking_clicks": 0,
                "booked": 0,
            }
        b = buckets[variant]
        b["total"] += 1
        if lead.get("status") in ("Sent", "Drafted"):
            b["delivered"] += 1
        sentiment = (lead.get("reply_sentiment") or "").strip()
        if sentiment:
            b["replied"] += 1
        if sentiment in ("Interested", "Question"):
            b["positive"] += 1
        if int(lead.get("booking_clicks") or 0) > 0:
            b["booking_clicks"] += 1
        if lead.get("booking_status") == "Booked":
            b["booked"] += 1

    results: List[Dict[str, Any]] = []
    for variant in sorted(buckets.keys()):
        b = buckets[variant]
        denom = max(1, b["delivered"])
        results.append(
            {
                **b,
                "delivery_rate": round((b["delivered"] / max(1, b["total"])) * 100, 1),
                "reply_rate": round((b["replied"] / denom) * 100, 1),
                "positive_rate": round((b["positive"] / denom) * 100, 1),
                "click_rate": round((b["booking_clicks"] / denom) * 100, 1),
                "booking_rate": round((b["booked"] / denom) * 100, 1),
            }
        )
    return results
