"""MetaMask signature verification + JWT auth."""
from __future__ import annotations
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from eth_account.messages import encode_defunct
from eth_account import Account
from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from motor.motor_asyncio import AsyncIOMotorDatabase


JWT_SECRET = os.environ.get("JWT_SECRET", "dev-secret")
JWT_ALG = os.environ.get("JWT_ALGORITHM", "HS256")
JWT_TTL_HOURS = 24

bearer_scheme = HTTPBearer(auto_error=False)


def normalize_wallet(addr: str) -> str:
    return (addr or "").strip().lower()


def create_nonce() -> str:
    return secrets.token_hex(16)


def build_signable_message(wallet: str, nonce: str) -> str:
    return (
        "Welcome to ObsidianVault.\n\n"
        "Sign this message to authenticate.\n"
        f"Wallet: {wallet}\n"
        f"Nonce: {nonce}"
    )


def verify_signature(wallet: str, signature: str, nonce: str) -> bool:
    try:
        msg = build_signable_message(wallet, nonce)
        encoded = encode_defunct(text=msg)
        recovered = Account.recover_message(encoded, signature=signature)
        return recovered.lower() == wallet.lower()
    except Exception:
        return False


def make_token(wallet: str, role: str, email: str) -> str:
    payload = {
        "sub": wallet.lower(),
        "role": role,
        "email": email,
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(hours=JWT_TTL_HOURS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")


async def get_db(request: Request) -> AsyncIOMotorDatabase:
    return request.app.state.db


async def current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> dict:
    if not credentials:
        raise HTTPException(status_code=401, detail="Missing token")
    data = decode_token(credentials.credentials)
    db = request.app.state.db
    user = await db.users.find_one({"wallet_address": data["sub"]}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if user.get("status") != "approved":
        raise HTTPException(status_code=403, detail=f"Account {user.get('status')}")
    return user


def require_role(*roles: str):
    async def _dep(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles and "admin" not in roles:
            # admin always allowed
            if user["role"] != "admin":
                raise HTTPException(status_code=403, detail="Insufficient role")
        # allow admin everywhere
        if user["role"] == "admin" or user["role"] in roles:
            return user
        raise HTTPException(status_code=403, detail="Insufficient role")
    return _dep
