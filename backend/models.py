"""Pydantic models for ObsidianVault."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import List, Optional, Literal
from pydantic import BaseModel, Field, ConfigDict, EmailStr
import uuid


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


Role = Literal["admin", "manager", "hr", "employee"]
Classification = Literal["public", "internal", "confidential", "restricted"]
UserStatus = Literal["pending", "approved", "rejected", "suspended"]


# ================= USER =================
class User(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=_uuid)
    wallet_address: str  # lowercased 0x...
    email: EmailStr
    name: str = ""
    role: Role = "employee"
    status: UserStatus = "pending"
    created_at: str = Field(default_factory=_now)
    approved_at: Optional[str] = None
    approved_by: Optional[str] = None  # wallet of admin


class NonceRequest(BaseModel):
    wallet_address: str


class RegisterRequest(BaseModel):
    wallet_address: str
    email: EmailStr
    name: str
    role: Role = "employee"
    signature: str
    nonce: str


class LoginRequest(BaseModel):
    wallet_address: str
    signature: str
    nonce: str


# ================= FILE =================
class VaultFile(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=_uuid)
    filename: str
    content_type: str
    size: int
    classification: Classification = "internal"
    description: str = ""
    sha256: str  # hash of encrypted content
    plain_sha256: str  # hash of plain content
    uploaded_by: str  # wallet
    uploaded_at: str = Field(default_factory=_now)
    allowed_roles: List[Role] = Field(default_factory=lambda: ["admin"])
    allowed_wallets: List[str] = Field(default_factory=list)
    tx_hash: str = ""  # blockchain tx hash
    block_number: Optional[int] = None


class UploadMeta(BaseModel):
    classification: Classification = "internal"
    description: str = ""
    allowed_roles: List[Role] = Field(default_factory=lambda: ["admin"])
    allowed_wallets: List[str] = Field(default_factory=list)


class UpdateAccessRequest(BaseModel):
    allowed_roles: Optional[List[Role]] = None
    allowed_wallets: Optional[List[str]] = None


# ================= BLOCKCHAIN =================
class Transaction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tx_hash: str
    tx_type: Literal["USER_REGISTER", "USER_APPROVE", "FILE_UPLOAD", "FILE_DOWNLOAD", "FILE_ACCESS_UPDATE", "FILE_DELETE"]
    from_wallet: str
    to_wallet: str = "0x0000000000000000000000000000000000000000"
    payload: dict = Field(default_factory=dict)
    gas: int = 21000
    nonce: int = 0
    timestamp: str = Field(default_factory=_now)
    block_number: Optional[int] = None


class Block(BaseModel):
    model_config = ConfigDict(extra="ignore")
    number: int
    hash: str
    parent_hash: str
    timestamp: str
    miner: str = "0x0000000000000000000000000000000000000000"
    tx_count: int = 0
    tx_hashes: List[str] = Field(default_factory=list)
    merkle_root: str = ""


# ================= AUDIT =================
class AuditLog(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=_uuid)
    action: str  # e.g., LOGIN, UPLOAD, DOWNLOAD, APPROVE, DENY, REJECT
    actor_wallet: str
    actor_email: str = ""
    target_id: str = ""  # file or user id
    target_name: str = ""
    status: Literal["success", "failure"] = "success"
    metadata: dict = Field(default_factory=dict)
    tx_hash: str = ""
    ip: str = ""
    timestamp: str = Field(default_factory=_now)


# ================= NOTIFICATIONS =================
class Notification(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=_uuid)
    kind: Literal["DOWNLOAD_ALERT", "USER_REGISTERED", "SUSPICIOUS", "UPLOAD", "APPROVAL"]
    title: str
    body: str
    target_role: Role = "admin"
    read: bool = False
    created_at: str = Field(default_factory=_now)


# ================= ACCESS REQUEST =================
class AccessRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=_uuid)
    file_id: str
    filename: str
    requester_wallet: str
    requester_email: str
    reason: str = ""
    status: Literal["pending", "approved", "rejected"] = "pending"
    decided_by: str = ""
    decided_at: Optional[str] = None
    created_at: str = Field(default_factory=_now)


class AccessRequestCreate(BaseModel):
    file_id: str
    reason: str = ""


class AccessRequestDecision(BaseModel):
    decision: Literal["approved", "rejected"]
