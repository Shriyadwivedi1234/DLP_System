"""ObsidianVault — Blockchain-based Data Leak Prevention System (FastAPI)."""
from __future__ import annotations

import base64
import io
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from motor.motor_asyncio import AsyncIOMotorClient
from starlette.middleware.cors import CORSMiddleware

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

from models import (
    AccessRequest,
    AccessRequestCreate,
    AccessRequestDecision,
    AuditLog,
    LoginRequest,
    NonceRequest,
    Notification,
    RegisterRequest,
    UpdateAccessRequest,
    UploadMeta,
    User,
    VaultFile,
)
from auth import (
    build_signable_message,
    create_nonce,
    current_user,
    make_token,
    normalize_wallet,
    verify_signature,
)
import blockchain as chain
import email_service
from crypto_utils import decrypt_bytes, encrypt_bytes, sha256_hex
from watermark import apply_watermark


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("obsidian")

MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "").lower()

client = AsyncIOMotorClient(MONGO_URL)
db = client[DB_NAME]

app = FastAPI(title="ObsidianVault")
app.state.db = db
api = APIRouter(prefix="/api")


# ==================================================================
# Helpers
# ==================================================================

def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _log_audit(
    action: str,
    actor: dict,
    target_id: str = "",
    target_name: str = "",
    status_str: str = "success",
    tx_hash: str = "",
    metadata: Optional[dict] = None,
):
    al = AuditLog(
        action=action,
        actor_wallet=actor.get("wallet_address", ""),
        actor_email=actor.get("email", ""),
        target_id=target_id,
        target_name=target_name,
        status=status_str,  # type: ignore
        metadata=metadata or {},
        tx_hash=tx_hash,
    )
    await db.audit_logs.insert_one(al.model_dump())


async def _notify(kind: str, title: str, body: str, target_role: str = "admin"):
    n = Notification(kind=kind, title=title, body=body, target_role=target_role)  # type: ignore
    await db.notifications.insert_one(n.model_dump())


# ==================================================================
# Health
# ==================================================================

@api.get("/")
async def root():
    return {"ok": True, "name": "ObsidianVault", "version": "1.0.0"}


@api.get("/health")
async def health():
    stats = await chain.chain_stats(db)
    return {"status": "ok", "chain": stats}


# ==================================================================
# Auth
# ==================================================================

@api.post("/auth/nonce")
async def request_nonce(body: NonceRequest):
    wallet = normalize_wallet(body.wallet_address)
    if not wallet.startswith("0x") or len(wallet) != 42:
        raise HTTPException(400, "Invalid wallet address")
    nonce = create_nonce()
    await db.nonces.update_one(
        {"wallet_address": wallet},
        {"$set": {"wallet_address": wallet, "nonce": nonce, "created_at": _iso_now()}},
        upsert=True,
    )
    return {"wallet_address": wallet, "nonce": nonce, "message": build_signable_message(wallet, nonce)}


@api.post("/auth/register")
async def register(body: RegisterRequest):
    wallet = normalize_wallet(body.wallet_address)
    rec = await db.nonces.find_one({"wallet_address": wallet}, {"_id": 0})
    if not rec or rec["nonce"] != body.nonce:
        raise HTTPException(400, "Invalid nonce")
    if not verify_signature(wallet, body.signature, body.nonce):
        raise HTTPException(401, "Signature verification failed")

    if await db.users.find_one({"wallet_address": wallet}):
        raise HTTPException(409, "Wallet already registered")
    if await db.users.find_one({"email": body.email.lower()}):
        raise HTTPException(409, "Email already registered")

    is_admin_email = body.email.lower() == ADMIN_EMAIL
    user = User(
        wallet_address=wallet,
        email=body.email.lower(),
        name=body.name.strip() or body.email.split("@")[0],
        role=("admin" if is_admin_email else body.role),
        status=("approved" if is_admin_email else "pending"),
        approved_at=(_iso_now() if is_admin_email else None),
        approved_by=("self" if is_admin_email else None),
    )
    await db.users.insert_one(user.model_dump())
    await db.nonces.delete_one({"wallet_address": wallet})

    tx = await chain.submit_tx(db, "USER_REGISTER", wallet, {
        "email": user.email, "role": user.role, "status": user.status
    })

    await _log_audit("REGISTER", user.model_dump(), target_id=user.id, target_name=user.email, tx_hash=tx.tx_hash)
    await _notify("USER_REGISTERED", "New user registration",
                  f"{user.email} ({user.role.upper()}) — wallet {wallet}")
    # fire-and-forget email
    try:
        if not is_admin_email:
            await email_service.notify_user_registered(user.email, wallet, user.role)
        else:
            await email_service.notify_user_approved(user.email, user.role)
    except Exception as e:
        logger.warning(f"Email notify failed: {e}")

    if is_admin_email:
        token = make_token(wallet, user.role, user.email)
        return {"status": "approved", "token": token, "user": user.model_dump()}
    return {"status": "pending", "user": user.model_dump()}


@api.post("/auth/login")
async def login(body: LoginRequest):
    wallet = normalize_wallet(body.wallet_address)
    rec = await db.nonces.find_one({"wallet_address": wallet}, {"_id": 0})
    if not rec or rec["nonce"] != body.nonce:
        raise HTTPException(400, "Invalid nonce — request a new one")
    if not verify_signature(wallet, body.signature, body.nonce):
        raise HTTPException(401, "Signature verification failed")
    user = await db.users.find_one({"wallet_address": wallet}, {"_id": 0})
    if not user:
        raise HTTPException(404, "Wallet not registered")
    if user["status"] != "approved":
        raise HTTPException(403, f"Account {user['status']}")
    await db.nonces.delete_one({"wallet_address": wallet})
    token = make_token(wallet, user["role"], user["email"])
    tx = await chain.submit_tx(db, "USER_REGISTER", wallet, {"event": "LOGIN"})
    await _log_audit("LOGIN", user, tx_hash=tx.tx_hash)
    return {"token": token, "user": user}


@api.get("/auth/me")
async def me(user: dict = Depends(current_user)):
    return {"user": user}


# ==================================================================
# Admin — User management
# ==================================================================

@api.get("/admin/users")
async def list_users(user: dict = Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin only")
    users = await db.users.find({}, {"_id": 0}).sort("created_at", -1).to_list(500)
    return {"users": users}


@api.post("/admin/users/{user_id}/approve")
async def approve_user(user_id: str, user: dict = Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin only")
    target = await db.users.find_one({"id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(404, "User not found")
    await db.users.update_one(
        {"id": user_id},
        {"$set": {"status": "approved", "approved_at": _iso_now(), "approved_by": user["wallet_address"]}},
    )
    tx = await chain.submit_tx(db, "USER_APPROVE", user["wallet_address"], {
        "target_wallet": target["wallet_address"], "target_email": target["email"], "role": target["role"]
    })
    await _log_audit("APPROVE_USER", user, target_id=user_id, target_name=target["email"], tx_hash=tx.tx_hash)
    await _notify("APPROVAL", "User approved", f"{target['email']} approved by {user['email']}")
    try:
        await email_service.notify_user_approved(target["email"], target["role"])
    except Exception as e:
        logger.warning(f"Email failed: {e}")
    return {"ok": True, "tx_hash": tx.tx_hash}


@api.post("/admin/users/{user_id}/reject")
async def reject_user(user_id: str, user: dict = Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin only")
    target = await db.users.find_one({"id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(404, "User not found")
    await db.users.update_one({"id": user_id}, {"$set": {"status": "rejected"}})
    await _log_audit("REJECT_USER", user, target_id=user_id, target_name=target["email"])
    return {"ok": True}


@api.post("/admin/users/{user_id}/role")
async def set_user_role(user_id: str, role: str = Form(...), user: dict = Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin only")
    if role not in ("admin", "manager", "hr", "employee"):
        raise HTTPException(400, "Invalid role")
    target = await db.users.find_one({"id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(404, "User not found")
    await db.users.update_one({"id": user_id}, {"$set": {"role": role}})
    await _log_audit("SET_ROLE", user, target_id=user_id, target_name=target["email"], metadata={"new_role": role})
    return {"ok": True}


@api.get("/admin/stats")
async def admin_stats(user: dict = Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin only")
    total_users = await db.users.count_documents({})
    pending = await db.users.count_documents({"status": "pending"})
    approved = await db.users.count_documents({"status": "approved"})
    total_files = await db.files.count_documents({})
    downloads = await db.audit_logs.count_documents({"action": "DOWNLOAD"})
    uploads = await db.audit_logs.count_documents({"action": "UPLOAD"})
    failures = await db.audit_logs.count_documents({"status": "failure"})
    chain_stats = await chain.chain_stats(db)
    recent_alerts = await db.notifications.find(
        {"kind": {"$in": ["DOWNLOAD_ALERT", "SUSPICIOUS"]}}, {"_id": 0}
    ).sort("created_at", -1).to_list(10)
    return {
        "total_users": total_users,
        "pending_users": pending,
        "approved_users": approved,
        "total_files": total_files,
        "total_downloads": downloads,
        "total_uploads": uploads,
        "suspicious": failures,
        "chain": chain_stats,
        "recent_alerts": recent_alerts,
    }


# ==================================================================
# Vault — file upload / download / list
# ==================================================================

@api.post("/vault/upload")
async def upload_file(
    file: UploadFile = File(...),
    meta: str = Form(...),
    user: dict = Depends(current_user),
):
    if user["role"] not in ("admin", "manager", "hr"):
        raise HTTPException(403, "Upload not permitted for this role")
    try:
        meta_obj = UploadMeta(**json.loads(meta))
    except Exception as e:
        raise HTTPException(400, f"Invalid meta: {e}")
    data = await file.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(413, "File too large (max 25MB)")
    plain_hash = sha256_hex(data)
    enc = encrypt_bytes(data)
    enc_hash = sha256_hex(enc)
    vf = VaultFile(
        filename=file.filename,
        content_type=file.content_type or "application/octet-stream",
        size=len(data),
        classification=meta_obj.classification,
        description=meta_obj.description,
        sha256=enc_hash,
        plain_sha256=plain_hash,
        uploaded_by=user["wallet_address"],
        allowed_roles=meta_obj.allowed_roles or ["admin"],
        allowed_wallets=[normalize_wallet(w) for w in (meta_obj.allowed_wallets or [])],
    )
    tx = await chain.submit_tx(db, "FILE_UPLOAD", user["wallet_address"], {
        "file_id": vf.id, "filename": vf.filename, "sha256": vf.sha256,
        "plain_sha256": vf.plain_sha256, "classification": vf.classification, "size": vf.size,
    })
    vf.tx_hash = tx.tx_hash
    vf.block_number = tx.block_number
    doc = vf.model_dump()
    doc["ciphertext_b64"] = base64.b64encode(enc).decode()
    await db.files.insert_one(doc)
    await _log_audit("UPLOAD", user, target_id=vf.id, target_name=vf.filename, tx_hash=tx.tx_hash,
                     metadata={"size": vf.size, "classification": vf.classification})
    await _notify("UPLOAD", "File uploaded", f"{vf.filename} uploaded by {user['email']}")
    return {"file": vf.model_dump(), "tx_hash": tx.tx_hash}


def _can_access(fdoc: dict, user: dict) -> bool:
    if user["role"] == "admin":
        return True
    if user["role"] in (fdoc.get("allowed_roles") or []):
        return True
    if normalize_wallet(user["wallet_address"]) in (fdoc.get("allowed_wallets") or []):
        return True
    if fdoc.get("uploaded_by") == user["wallet_address"]:
        return True
    return False


@api.get("/vault/files")
async def list_files(
    classification: Optional[str] = None,
    q: Optional[str] = None,
    user: dict = Depends(current_user),
):
    query: dict = {}
    if classification and classification != "all":
        query["classification"] = classification
    if q:
        query["$or"] = [
            {"filename": {"$regex": q, "$options": "i"}},
            {"description": {"$regex": q, "$options": "i"}},
        ]
    docs = await db.files.find(query, {"_id": 0, "ciphertext_b64": 0}).sort("uploaded_at", -1).to_list(500)
    # annotate with access
    for d in docs:
        d["has_access"] = _can_access(d, user)
    return {"files": docs}


@api.get("/vault/files/{file_id}")
async def get_file_meta(file_id: str, user: dict = Depends(current_user)):
    f = await db.files.find_one({"id": file_id}, {"_id": 0, "ciphertext_b64": 0})
    if not f:
        raise HTTPException(404, "File not found")
    f["has_access"] = _can_access(f, user)
    return {"file": f}


@api.get("/vault/files/{file_id}/download")
async def download_file(file_id: str, user: dict = Depends(current_user)):
    f = await db.files.find_one({"id": file_id}, {"_id": 0})
    if not f:
        raise HTTPException(404, "File not found")
    if not _can_access(f, user):
        await _log_audit("DOWNLOAD_DENIED", user, target_id=file_id, target_name=f["filename"], status_str="failure")
        await _notify("SUSPICIOUS", "Unauthorized download attempt",
                      f"{user['email']} tried to download {f['filename']}")
        raise HTTPException(403, "Access denied")
    enc = base64.b64decode(f["ciphertext_b64"])
    plain = decrypt_bytes(enc)
    ts = _iso_now()
    wm, new_ct = apply_watermark(plain, f["content_type"], f["filename"], user["wallet_address"], user["email"], ts)
    tx = await chain.submit_tx(db, "FILE_DOWNLOAD", user["wallet_address"], {
        "file_id": file_id, "filename": f["filename"], "watermark": {
            "wallet": user["wallet_address"], "email": user["email"], "timestamp": ts,
        },
    })
    await _log_audit("DOWNLOAD", user, target_id=file_id, target_name=f["filename"], tx_hash=tx.tx_hash,
                     metadata={"classification": f["classification"]})
    await _notify("DOWNLOAD_ALERT", "File downloaded",
                  f"{f['filename']} downloaded by {user['email']} [{user['role'].upper()}]")
    try:
        await email_service.notify_download(f["filename"], user["email"], user["wallet_address"], ts, tx.tx_hash)
    except Exception as e:
        logger.warning(f"Email failed: {e}")
    safe_name = f["filename"].replace('"', "")
    headers = {
        "Content-Disposition": f'attachment; filename="WM_{safe_name}"',
        "X-Obsidian-TxHash": tx.tx_hash,
        "X-Obsidian-Wallet": user["wallet_address"],
        "X-Obsidian-Timestamp": ts,
    }
    return StreamingResponse(io.BytesIO(wm), media_type=new_ct, headers=headers)


@api.put("/vault/files/{file_id}/access")
async def update_access(file_id: str, body: UpdateAccessRequest, user: dict = Depends(current_user)):
    if user["role"] not in ("admin",):
        raise HTTPException(403, "Admin only")
    f = await db.files.find_one({"id": file_id}, {"_id": 0})
    if not f:
        raise HTTPException(404, "File not found")
    updates: dict = {}
    if body.allowed_roles is not None:
        updates["allowed_roles"] = body.allowed_roles
    if body.allowed_wallets is not None:
        updates["allowed_wallets"] = [normalize_wallet(w) for w in body.allowed_wallets]
    if updates:
        await db.files.update_one({"id": file_id}, {"$set": updates})
    tx = await chain.submit_tx(db, "FILE_ACCESS_UPDATE", user["wallet_address"], {"file_id": file_id, **updates})
    await _log_audit("UPDATE_ACCESS", user, target_id=file_id, target_name=f["filename"], tx_hash=tx.tx_hash,
                     metadata=updates)
    return {"ok": True, "tx_hash": tx.tx_hash}


@api.delete("/vault/files/{file_id}")
async def delete_file(file_id: str, user: dict = Depends(current_user)):
    f = await db.files.find_one({"id": file_id}, {"_id": 0})
    if not f:
        raise HTTPException(404, "File not found")
    if user["role"] != "admin" and f.get("uploaded_by") != user["wallet_address"]:
        raise HTTPException(403, "Not allowed")
    await db.files.delete_one({"id": file_id})
    tx = await chain.submit_tx(db, "FILE_DELETE", user["wallet_address"], {"file_id": file_id, "filename": f["filename"]})
    await _log_audit("DELETE", user, target_id=file_id, target_name=f["filename"], tx_hash=tx.tx_hash)
    return {"ok": True, "tx_hash": tx.tx_hash}


# ==================================================================
# Access requests
# ==================================================================

@api.post("/access-requests")
async def create_access_request(body: AccessRequestCreate, user: dict = Depends(current_user)):
    f = await db.files.find_one({"id": body.file_id}, {"_id": 0, "ciphertext_b64": 0})
    if not f:
        raise HTTPException(404, "File not found")
    req = AccessRequest(
        file_id=body.file_id,
        filename=f["filename"],
        requester_wallet=user["wallet_address"],
        requester_email=user["email"],
        reason=body.reason,
    )
    await db.access_requests.insert_one(req.model_dump())
    await _notify("APPROVAL", "Access requested",
                  f"{user['email']} requested access to {f['filename']}")
    return {"request": req.model_dump()}


@api.get("/access-requests")
async def list_access_requests(user: dict = Depends(current_user)):
    q: dict = {}
    if user["role"] != "admin":
        q["requester_wallet"] = user["wallet_address"]
    reqs = await db.access_requests.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    return {"requests": reqs}


@api.post("/access-requests/{req_id}/decide")
async def decide_request(req_id: str, body: AccessRequestDecision, user: dict = Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin only")
    r = await db.access_requests.find_one({"id": req_id}, {"_id": 0})
    if not r:
        raise HTTPException(404, "Request not found")
    await db.access_requests.update_one(
        {"id": req_id},
        {"$set": {"status": body.decision, "decided_by": user["wallet_address"], "decided_at": _iso_now()}},
    )
    if body.decision == "approved":
        await db.files.update_one(
            {"id": r["file_id"]},
            {"$addToSet": {"allowed_wallets": normalize_wallet(r["requester_wallet"])}},
        )
        tx = await chain.submit_tx(db, "FILE_ACCESS_UPDATE", user["wallet_address"], {
            "file_id": r["file_id"], "granted_wallet": r["requester_wallet"]
        })
        await _log_audit("GRANT_ACCESS", user, target_id=r["file_id"], target_name=r["filename"], tx_hash=tx.tx_hash)
    else:
        await _log_audit("DENY_ACCESS", user, target_id=r["file_id"], target_name=r["filename"])
    return {"ok": True}


# ==================================================================
# Audit trail
# ==================================================================

@api.get("/audit")
async def list_audit(
    q: Optional[str] = None,
    action: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 200,
    user: dict = Depends(current_user),
):
    query: dict = {}
    if user["role"] != "admin":
        query["actor_wallet"] = user["wallet_address"]
    if action and action != "all":
        query["action"] = action
    if status and status != "all":
        query["status"] = status
    if q:
        query["$or"] = [
            {"actor_email": {"$regex": q, "$options": "i"}},
            {"target_name": {"$regex": q, "$options": "i"}},
            {"actor_wallet": {"$regex": q, "$options": "i"}},
        ]
    logs = await db.audit_logs.find(query, {"_id": 0}).sort("timestamp", -1).to_list(limit)
    return {"logs": logs}


# ==================================================================
# Blockchain explorer + Ganache panel
# ==================================================================

@api.get("/chain/stats")
async def chain_stats_ep(user: dict = Depends(current_user)):
    return await chain.chain_stats(db)


@api.get("/chain/blocks")
async def chain_blocks(limit: int = 50, user: dict = Depends(current_user)):
    blocks = await chain.get_blocks(db, limit=limit)
    return {"blocks": blocks}


@api.get("/chain/blocks/{number}")
async def chain_block(number: int, user: dict = Depends(current_user)):
    b = await chain.get_block(db, number)
    if not b:
        raise HTTPException(404, "Block not found")
    return {"block": b}


@api.get("/chain/transactions")
async def chain_txs(limit: int = 100, wallet: Optional[str] = None, user: dict = Depends(current_user)):
    txs = await chain.get_transactions(db, limit=limit, wallet=wallet)
    return {"transactions": txs}


@api.get("/chain/transactions/{tx_hash}")
async def chain_tx(tx_hash: str, user: dict = Depends(current_user)):
    t = await chain.get_tx(db, tx_hash)
    if not t:
        raise HTTPException(404, "Tx not found")
    return {"transaction": t}


@api.get("/chain/accounts")
async def chain_accounts(user: dict = Depends(current_user)):
    """Ganache-style accounts panel — derived from registered wallets + tx counts."""
    users = await db.users.find({}, {"_id": 0, "wallet_address": 1, "email": 1, "role": 1, "status": 1}).to_list(500)
    enriched = []
    for u in users:
        n_tx = await db.transactions.count_documents({
            "$or": [{"from_wallet": u["wallet_address"]}, {"to_wallet": u["wallet_address"]}]
        })
        # Pseudo-balance: 100 ETH minus 0.001 ETH per tx
        balance = max(0.0, 100.0 - n_tx * 0.001)
        enriched.append({**u, "tx_count": n_tx, "balance_eth": round(balance, 6)})
    return {"accounts": enriched}


# ==================================================================
# Notifications
# ==================================================================

@api.get("/notifications")
async def list_notifications(user: dict = Depends(current_user)):
    q: dict = {}
    if user["role"] != "admin":
        q["target_role"] = user["role"]
    notifs = await db.notifications.find(q, {"_id": 0}).sort("created_at", -1).to_list(100)
    return {"notifications": notifs}


@api.post("/notifications/{nid}/read")
async def mark_notif_read(nid: str, user: dict = Depends(current_user)):
    await db.notifications.update_one({"id": nid}, {"$set": {"read": True}})
    return {"ok": True}


# ==================================================================
# Startup
# ==================================================================

@app.on_event("startup")
async def on_startup():
    await chain.ensure_genesis(db)
    # indexes
    await db.users.create_index("wallet_address", unique=True)
    await db.users.create_index("email", unique=True)
    await db.files.create_index("id", unique=True)
    await db.blocks.create_index("number", unique=True)
    await db.transactions.create_index("tx_hash", unique=True)
    logger.info("ObsidianVault ready. Genesis ensured.")


@app.on_event("shutdown")
async def on_shutdown():
    client.close()


app.include_router(api)
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)
