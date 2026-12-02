from fastapi import APIRouter
from config import supabase
from models import AdminStats

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/stats", response_model=AdminStats)
async def get_admin_stats():
    """Get dashboard KPI statistics, computed from live data."""
    # Total revenue from orders (None-safe: an unset total counts as 0)
    orders = supabase.table("orders").select("total, status").execute().data
    total_revenue = sum(o.get("total") or 0 for o in orders or [])

    # Active orders (not completed / not cancelled)
    active_orders = len(
        [
            o
            for o in orders or []
            if o.get("status") not in ("completed", "cancelled")
        ]
    )

    # Orders that still need attention
    needing_attention = len(
        [o for o in orders or [] if o.get("status") == "processing"]
    )

    # Low stock — products flagged sold out
    products = (
        supabase.table("products").select("id, is_sold_out").execute().data
    )
    low_stock = len([p for p in products or [] if p.get("is_sold_out")])

    # Revenue change vs. the previous day of orders, when timestamps
    # allow it; otherwise 0.0 (never a made-up number).
    revenue_change_pct = 0.0
    detail = supabase.table("orders").select("total, created_at").execute().data
    if detail:
        by_day = {}
        for o in detail:
            day = (o.get("created_at") or "")[:10]
            by_day.setdefault(day, 0.0)
            by_day[day] += o.get("total") or 0
        days = sorted(by_day)
        if len(days) >= 2:
            prev, curr = by_day[days[-2]], by_day[days[-1]]
            if prev > 0:
                revenue_change_pct = round((curr - prev) / prev * 100, 1)

    return AdminStats(
        total_revenue=round(total_revenue, 2),
        active_orders=active_orders,
        low_stock_alerts=low_stock,
        revenue_change_pct=revenue_change_pct,
        orders_needing_attention=needing_attention,
    )
