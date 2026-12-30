from system.config import DEFAULT_CURRENCY, MAX_ORDER_AMOUNT
from user.auth import verify_token

def create_order(token: str, amount: int) -> dict:
    uid = verify_token(token)
    if amount <= 0 or amount > MAX_ORDER_AMOUNT:
        raise ValueError("invalid amount")
    return {"user_id": uid, "amount": amount, "currency": DEFAULT_CURRENCY, "status": "PENDING"}
