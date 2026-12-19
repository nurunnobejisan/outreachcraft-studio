"""v3 Upgrade 2: Multi-account WhatsApp sender pool, progressive warm-up caps & sticky routing."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def calculate_warmup_daily_cap(warmup_day: int, warmup_enabled: bool = True, default_cap: int = 40) -> int:
    """Progressive warm-up ramp:
    Day 1-2: 10/day
    Day 3-4: 20/day
    Day 5+:  40/day (or account default_cap)
    """
    if not warmup_enabled:
        return default_cap
    if warmup_day <= 2:
        return 10
    if warmup_day <= 4:
        return 20
    return max(default_cap, 40)


def compute_warmup_day(created_at_iso: Optional[str]) -> int:
    if not created_at_iso:
        return 5
    try:
        created = datetime.fromisoformat(created_at_iso.replace("Z", "+00:00"))
        delta = datetime.now(timezone.utc) - created
        return max(1, delta.days + 1)
    except Exception:
        return 5


def select_next_account(
    accounts: List[Dict[str, Any]],
    last_index: int = -1,
    sticky_account_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Select an eligible sender account using sticky routing first, then round-robin."""
    if not accounts:
        return None

    # Sticky routing: always reuse the sender account that initiated contact
    if sticky_account_id:
        for acc in accounts:
            if acc.get("account_id") == sticky_account_id and acc.get("is_active", 1):
                return acc

    active = [
        acc
        for acc in accounts
        if acc.get("is_active", 1) and int(acc.get("sent_today", 0)) < int(acc.get("effective_cap", 40))
    ]
    if not active:
        return None

    next_idx = (last_index + 1) % len(active)
    return active[next_idx]
