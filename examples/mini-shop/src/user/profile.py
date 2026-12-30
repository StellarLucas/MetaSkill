from user.auth import verify_token

def get_profile(token: str) -> dict:
    uid = verify_token(token)
    return {"user_id": uid}
