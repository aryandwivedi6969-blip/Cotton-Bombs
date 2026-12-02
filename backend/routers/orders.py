"""
Orders / checkout endpoints.

POST /api/orders/checkout turns a session's cart into an order:
it re-prices every line item from the products table (so the client
cannot submit forged prices), stores the order plus its items, and
clears the cart. Order management endpoints (list / detail / status
update) are also exposed for the admin dashboard.
"""

from fastapi import APIRouter, HTTPException
from typing import List, Optional
from datetime import datetime

from config import supabase
from models import (
    OrderOut,
    OrderStatusUpdate,
    CheckoutRequest,
    CheckoutItem,
)

router = APIRouter(prefix="/api/orders", tags=["orders"])

VALID_STATUSES = ("processing", "shipped", "completed", "cancelled")


@router.post("/checkout", response_model=OrderOut, status_code=201)
async def checkout(request: CheckoutRequest):
    """Turn the session's cart into a paid order and empty the cart."""
    # Snapshot the cart for this session
    cart = (
        supabase.table("cart_items")
        .select("*")
        .eq("session_id", request.session_id)
        .execute()
        .data
    )
    if not cart:
        raise HTTPException(status_code=400, detail="Cart is empty")

    # Re-price every line from the products table
    lines: List[CheckoutItem] = []
    total = 0.0
    for entry in cart:
        product = (
            supabase.table("products")
            .select("id, price, is_sold_out")
            .eq("id", entry["product_id"])
            .execute()
            .data
        )
        if not product:
            raise HTTPException(
                status_code=400,
                detail=f"Product {entry['product_id']} no longer exists",
            )
        if product[0].get("is_sold_out"):
            raise HTTPException(
                status_code=400,
                detail=f"Product {entry['product_id']} is sold out",
            )
        qty = int(entry["quantity"])
        unit_price = float(product[0]["price"])
        total += unit_price * qty
        lines.append(CheckoutItem(product_id=entry["product_id"], quantity=qty))

    total = round(total, 2)

    # Persist the order (server-side timestamp for local mode; Supabase
    # fills its own default when the column allows it)
    order_payload = {
        "session_id": request.session_id,
        "customer_name": request.customer_name,
        "email": request.email,
        "shipping_address": request.shipping_address,
        "total": total,
        "status": "processing",
        "created_at": datetime.utcnow().isoformat(),
    }
    order_resp = supabase.table("orders").insert(order_payload).execute()
    if not order_resp.data:
        raise HTTPException(status_code=400, detail="Failed to create order")
    order = order_resp.data[0]

    # Persist the line items with the unit price charged
    product_prices = {
        p["id"]: float(p["price"])
        for p in supabase.table("products").select("id, price").execute().data
    }
    item_rows = [
        {
            "order_id": order["id"],
            "product_id": line.product_id,
            "quantity": line.quantity,
            "unit_price": product_prices[line.product_id],
        }
        for line in lines
    ]
    for row in item_rows:
        supabase.table("order_items").insert(row).execute()

    # Empty the cart — it is now an order
    supabase.table("cart_items").delete().eq(
        "session_id", request.session_id
    ).execute()

    order["items"] = [
        {
            "product_id": row["product_id"],
            "quantity": row["quantity"],
            "unit_price": row["unit_price"],
        }
        for row in item_rows
    ]
    return order


@router.get("", response_model=List[OrderOut])
async def list_orders(status: Optional[str] = None):
    """List orders, newest first, optionally filtered by status."""
    query = supabase.table("orders").select("*")
    if status:
        query = query.eq("status", status)
    return query.execute().data


@router.get("/{order_id}", response_model=OrderOut)
async def get_order(order_id: int):
    """Get a single order with its line items."""
    order = (
        supabase.table("orders")
        .select("*")
        .eq("id", order_id)
        .execute()
        .data
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    items = (
        supabase.table("order_items")
        .select("product_id, quantity, unit_price")
        .eq("order_id", order_id)
        .execute()
        .data
    )
    result = order[0]
    result["items"] = items
    return result


@router.patch("/{order_id}", response_model=OrderOut)
async def update_order_status(order_id: int, update: OrderStatusUpdate):
    """Update an order's status (admin)."""
    if update.status not in VALID_STATUSES:
        raise HTTPException(
            status_code=422,
            detail=f"status must be one of {', '.join(VALID_STATUSES)}",
        )

    resp = (
        supabase.table("orders")
        .update({"status": update.status})
        .eq("id", order_id)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status_code=404, detail="Order not found")
    return resp.data[0]


@router.delete("/{order_id}")
async def delete_order(order_id: int):
    """Delete an order and its items (admin)."""
    supabase.table("order_items").delete().eq("order_id", order_id).execute()
    supabase.table("orders").delete().eq("id", order_id).execute()
    return {"message": f"Order {order_id} deleted"}
