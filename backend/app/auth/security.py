import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

ACCESS_TOKEN_TTL = timedelta(days=7)
# Guest sessions are throwaway demo accounts - short-lived so an abandoned
# guest token stops working the same day rather than lingering for a week.
GUEST_ACCESS_TOKEN_TTL = timedelta(hours=24)
JWT_ALGORITHM = "HS256"

# Guest accounts are ordinary `users` rows (so every existing owner_id/user_id
# scoping works unchanged) marked only by this reserved email domain - no
# schema change, so nothing to migrate by hand on prod TiDB. `.invalid` is an
# RFC 2606 reserved TLD, so it can never collide with a real registration.
GUEST_EMAIL_DOMAIN = "guest.invalid"


def is_guest_email(email: str | None) -> bool:
    return bool(email) and email.lower().endswith(f"@{GUEST_EMAIL_DOMAIN}")


def _jwt_secret() -> str:
    secret = os.environ.get("JWT_SECRET")
    if not secret:
        raise RuntimeError("JWT_SECRET environment variable is not set.")
    return secret


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_access_token(user_id: int, role: str, is_guest: bool = False) -> str:
    payload = {
        "sub": str(user_id),
        "role": role,
        "exp": datetime.now(timezone.utc) + (GUEST_ACCESS_TOKEN_TTL if is_guest else ACCESS_TOKEN_TTL),
    }
    if is_guest:
        payload["guest"] = True
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Raises jwt.PyJWTError (expired/invalid/malformed) - callers turn that into a 401."""
    return jwt.decode(token, _jwt_secret(), algorithms=[JWT_ALGORITHM])
