"""Demo data: synthetic principals (roles from the gateway roster) and help articles. No real data."""

from __future__ import annotations

from app.store import Store

PRINCIPALS = [
    {"id": "sre-01", "role": "sre", "name": "Synthetic SRE"},
    {"id": "support-mgr-01", "role": "support_manager", "name": "Synthetic Support Manager"},
    {"id": "finance-01", "role": "finance", "name": "Synthetic Finance Analyst"},
    {"id": "svc-support-agent", "role": "service", "name": "Support agent service identity"},
]

ARTICLES = [
    {"id": "kb-order-1", "tags": ["order", "status", "delivery", "tracking"],
     "body": "Track your order from the Orders page. Delivery updates appear within 24 hours of dispatch."},
    {"id": "kb-return-1", "tags": ["return", "refund", "exchange"],
     "body": "Returns are accepted within 30 days. Refunds go back to the original payment method in 5 to 7 days."},
    {"id": "kb-stock-1", "tags": ["stock", "size", "available"],
     "body": "Stock levels update every hour. Sign up for a back-in-stock alert on the product page."},
    {"id": "kb-promo-1", "tags": ["promo", "discount", "coupon", "code"],
     "body": "Promo codes are valid for one order and cannot be combined with other offers."},
]


def seed(store: Store) -> None:
    if store.list("principal"):
        return
    for principal in PRINCIPALS:
        store.put("principal", principal)
    for article in ARTICLES:
        store.put("article", article)
