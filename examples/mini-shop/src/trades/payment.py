from system.config import DEFAULT_CURRENCY
from trades.order import create_order

def pay_order(token: str, amount: int) -> dict:
    order = create_order(token, amount)
    return {"order": order, "currency": DEFAULT_CURRENCY, "paid": True}
