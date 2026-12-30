from system.config import DEFAULT_CURRENCY

def verify_token(token: str) -> str:
    if not token:
        raise ValueError("missing token")
    return f"user:{token}:{DEFAULT_CURRENCY}"
