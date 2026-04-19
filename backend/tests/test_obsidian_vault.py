"""ObsidianVault — comprehensive backend API tests.

Tests cover:
 - Auth (nonce, register admin/non-admin, invalid signature, login, me)
 - Admin user management (list, approve)
 - Vault file CRUD (upload, list, access control, download/watermark, update access, delete)
 - Access requests (create + admin decide flow -> enables download)
 - Audit logs (filter by action/status, admin sees all)
 - Chain explorer (stats, blocks, transactions, accounts)
 - Chain integrity (parent_hash linkage)
 - Notifications
"""
from __future__ import annotations

import io
import json
import os
import time

import pytest
import requests
from eth_account import Account
from eth_account.messages import encode_defunct
from pymongo import MongoClient
from pypdf import PdfReader

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "shriyadwivedi29@gmail.com")
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "obsidianvault")


# ----------------- helpers -----------------
def _nonce_and_sign(acct):
    wallet = acct.address.lower()
    r = requests.post(f"{BASE_URL}/auth/nonce", json={"wallet_address": wallet}, timeout=20)
    assert r.status_code == 200, f"nonce failed: {r.status_code} {r.text}"
    body = r.json()
    msg = body["message"]
    nonce = body["nonce"]
    signed = Account.sign_message(encode_defunct(text=msg), private_key=acct.key)
    sig = signed.signature.hex()
    if not sig.startswith("0x"):
        sig = "0x" + sig
    return wallet, nonce, sig


def _register(acct, email, name="Tester", role="employee"):
    wallet, nonce, sig = _nonce_and_sign(acct)
    return requests.post(f"{BASE_URL}/auth/register", json={
        "wallet_address": wallet, "email": email, "name": name,
        "role": role, "signature": sig, "nonce": nonce,
    }, timeout=20)


def _login(acct):
    wallet, nonce, sig = _nonce_and_sign(acct)
    return requests.post(f"{BASE_URL}/auth/login", json={
        "wallet_address": wallet, "signature": sig, "nonce": nonce,
    }, timeout=20)


# ----------------- fixtures -----------------
@pytest.fixture(scope="session", autouse=True)
def _reset_db():
    """Drop collections so admin-email registration works clean."""
    mc = MongoClient(MONGO_URL)
    db = mc[DB_NAME]
    for coll in ("users", "nonces", "files", "audit_logs", "notifications",
                 "access_requests", "blocks", "transactions"):
        db[coll].delete_many({})
    mc.close()
    # let backend re-create genesis on next chain op (submit_tx calls ensure_genesis)
    yield


@pytest.fixture(scope="session")
def admin_ctx():
    acct = Account.create()
    r = _register(acct, ADMIN_EMAIL, "Admin Tester", "admin")
    assert r.status_code == 200, f"admin register failed: {r.status_code} {r.text}"
    data = r.json()
    assert data["status"] == "approved"
    assert "token" in data
    return {"acct": acct, "token": data["token"], "user": data["user"],
            "headers": {"Authorization": f"Bearer {data['token']}"}}


@pytest.fixture(scope="session")
def employee_ctx():
    acct = Account.create()
    email = f"employee_{acct.address[:8].lower()}@test.com"
    r = _register(acct, email, "Employee", "employee")
    assert r.status_code == 200, f"employee register failed: {r.status_code} {r.text}"
    data = r.json()
    assert data["status"] == "pending"
    assert "token" not in data
    return {"acct": acct, "email": email, "user": data["user"]}


# ================= AUTH =================
class TestAuth:
    def test_nonce_valid(self):
        acct = Account.create()
        r = requests.post(f"{BASE_URL}/auth/nonce",
                          json={"wallet_address": acct.address.lower()}, timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert "nonce" in d and "message" in d
        assert d["wallet_address"] == acct.address.lower()
        assert d["nonce"] in d["message"]

    def test_nonce_invalid_wallet(self):
        r = requests.post(f"{BASE_URL}/auth/nonce",
                          json={"wallet_address": "0xshort"}, timeout=20)
        assert r.status_code == 400

    def test_register_admin_auto_approves(self, admin_ctx):
        assert admin_ctx["user"]["role"] == "admin"
        assert admin_ctx["user"]["status"] == "approved"
        assert admin_ctx["token"]

    def test_register_nonadmin_is_pending(self, employee_ctx):
        assert employee_ctx["user"]["status"] == "pending"
        assert employee_ctx["user"]["role"] == "employee"

    def test_register_invalid_signature_rejected(self):
        acct = Account.create()
        wallet = acct.address.lower()
        rn = requests.post(f"{BASE_URL}/auth/nonce",
                           json={"wallet_address": wallet}, timeout=20).json()
        bad_sig = "0x" + "ab" * 65  # 130 hex chars
        r = requests.post(f"{BASE_URL}/auth/register", json={
            "wallet_address": wallet, "email": "bad@test.com",
            "name": "Bad", "role": "employee",
            "signature": bad_sig, "nonce": rn["nonce"],
        }, timeout=20)
        assert r.status_code == 401

    def test_login_pending_forbidden(self, employee_ctx):
        r = _login(employee_ctx["acct"])
        assert r.status_code == 403

    def test_me_requires_token(self):
        r = requests.get(f"{BASE_URL}/auth/me", timeout=20)
        assert r.status_code == 401

    def test_me_returns_user(self, admin_ctx):
        r = requests.get(f"{BASE_URL}/auth/me", headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        assert r.json()["user"]["email"] == ADMIN_EMAIL


# ================= ADMIN USERS =================
class TestAdminUsers:
    def test_list_users_admin(self, admin_ctx, employee_ctx):
        r = requests.get(f"{BASE_URL}/admin/users", headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        users = r.json()["users"]
        emails = [u["email"] for u in users]
        assert ADMIN_EMAIL in emails
        assert employee_ctx["email"] in emails

    def test_approve_employee(self, admin_ctx, employee_ctx):
        uid = employee_ctx["user"]["id"]
        r = requests.post(f"{BASE_URL}/admin/users/{uid}/approve",
                          headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        assert r.json()["ok"] is True
        # verify persistence
        r2 = requests.get(f"{BASE_URL}/admin/users", headers=admin_ctx["headers"], timeout=20)
        found = next(u for u in r2.json()["users"] if u["id"] == uid)
        assert found["status"] == "approved"

    def test_employee_login_after_approval(self, employee_ctx):
        # Depends on test_approve_employee (pytest runs methods in order within a class)
        r = _login(employee_ctx["acct"])
        assert r.status_code == 200, r.text
        data = r.json()
        assert "token" in data
        employee_ctx["token"] = data["token"]
        employee_ctx["headers"] = {"Authorization": f"Bearer {data['token']}"}

    def test_non_admin_cannot_list_users(self, employee_ctx):
        assert "headers" in employee_ctx, "employee must be logged in"
        r = requests.get(f"{BASE_URL}/admin/users",
                         headers=employee_ctx["headers"], timeout=20)
        assert r.status_code == 403


# ================= VAULT =================
_PDF_MIN = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 300]/Contents 4 0 R>>endobj\n"
    b"4 0 obj<</Length 44>>stream\nBT /F1 24 Tf 50 150 Td (Hello Vault) Tj ET\nendstream endobj\n"
    b"xref\n0 5\n0000000000 65535 f \n0000000010 00000 n \n0000000060 00000 n \n"
    b"0000000110 00000 n \n0000000180 00000 n \ntrailer<</Size 5/Root 1 0 R>>\nstartxref\n260\n%%EOF\n"
)


class TestVault:
    def test_upload_requires_privileged_role(self, employee_ctx):
        files = {"file": ("test.pdf", io.BytesIO(_PDF_MIN), "application/pdf")}
        meta = json.dumps({"classification": "internal",
                           "description": "emp upload attempt",
                           "allowed_roles": ["admin"]})
        r = requests.post(f"{BASE_URL}/vault/upload",
                          headers=employee_ctx["headers"],
                          files=files, data={"meta": meta}, timeout=30)
        assert r.status_code == 403

    def test_admin_upload_ok(self, admin_ctx):
        files = {"file": ("secret.pdf", io.BytesIO(_PDF_MIN), "application/pdf")}
        meta = json.dumps({"classification": "confidential",
                           "description": "TEST confidential upload",
                           "allowed_roles": ["admin"],
                           "allowed_wallets": []})
        r = requests.post(f"{BASE_URL}/vault/upload",
                          headers=admin_ctx["headers"],
                          files=files, data={"meta": meta}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["file"]["filename"] == "secret.pdf"
        assert d["file"]["classification"] == "confidential"
        assert d["tx_hash"].startswith("0x")
        assert d["file"]["block_number"] is not None
        TestVault.file_id = d["file"]["id"]
        TestVault.tx_hash = d["tx_hash"]

    def test_list_files_and_filters(self, admin_ctx):
        r = requests.get(f"{BASE_URL}/vault/files",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        files = r.json()["files"]
        assert any(f["id"] == TestVault.file_id for f in files)
        # filter classification
        r = requests.get(f"{BASE_URL}/vault/files?classification=confidential",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        assert all(f["classification"] == "confidential" for f in r.json()["files"])
        # q search
        r = requests.get(f"{BASE_URL}/vault/files?q=secret",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        assert any("secret" in f["filename"] for f in r.json()["files"])

    def test_employee_download_denied(self, employee_ctx):
        r = requests.get(f"{BASE_URL}/vault/files/{TestVault.file_id}/download",
                         headers=employee_ctx["headers"], timeout=30)
        assert r.status_code == 403

    def test_admin_download_watermarked_pdf(self, admin_ctx):
        r = requests.get(f"{BASE_URL}/vault/files/{TestVault.file_id}/download",
                         headers=admin_ctx["headers"], timeout=30)
        assert r.status_code == 200
        assert "X-Obsidian-TxHash" in r.headers
        assert r.headers["X-Obsidian-TxHash"].startswith("0x")
        # verify it's a valid PDF and has metadata watermark
        reader = PdfReader(io.BytesIO(r.content))
        meta = reader.metadata or {}
        # pypdf returns keys prefixed with /
        assert "/ObsidianWallet" in meta or "/ObsidianUser" in meta, f"meta={meta}"

    def test_update_access_as_admin(self, admin_ctx, employee_ctx):
        # Add employee role to allowed_roles
        payload = {"allowed_roles": ["admin", "employee"]}
        r = requests.put(f"{BASE_URL}/vault/files/{TestVault.file_id}/access",
                         headers=admin_ctx["headers"], json=payload, timeout=20)
        assert r.status_code == 200
        assert r.json()["ok"] is True
        # now employee should be able to download
        r2 = requests.get(f"{BASE_URL}/vault/files/{TestVault.file_id}/download",
                          headers=employee_ctx["headers"], timeout=30)
        assert r2.status_code == 200
        # revert
        requests.put(f"{BASE_URL}/vault/files/{TestVault.file_id}/access",
                     headers=admin_ctx["headers"],
                     json={"allowed_roles": ["admin"], "allowed_wallets": []}, timeout=20)

    def test_update_access_non_admin_forbidden(self, employee_ctx):
        r = requests.put(f"{BASE_URL}/vault/files/{TestVault.file_id}/access",
                         headers=employee_ctx["headers"],
                         json={"allowed_roles": ["employee"]}, timeout=20)
        assert r.status_code == 403


# ================= ACCESS REQUESTS =================
class TestAccessRequests:
    def test_employee_creates_request(self, employee_ctx):
        r = requests.post(f"{BASE_URL}/access-requests",
                          headers=employee_ctx["headers"],
                          json={"file_id": TestVault.file_id,
                                "reason": "I need this file"}, timeout=20)
        assert r.status_code == 200, r.text
        req = r.json()["request"]
        assert req["status"] == "pending"
        TestAccessRequests.req_id = req["id"]

    def test_admin_approves_request(self, admin_ctx, employee_ctx):
        r = requests.post(
            f"{BASE_URL}/access-requests/{TestAccessRequests.req_id}/decide",
            headers=admin_ctx["headers"],
            json={"decision": "approved"}, timeout=20)
        assert r.status_code == 200
        # employee wallet should now be in allowed_wallets → can download
        d = requests.get(f"{BASE_URL}/vault/files/{TestVault.file_id}/download",
                         headers=employee_ctx["headers"], timeout=30)
        assert d.status_code == 200


# ================= AUDIT =================
class TestAudit:
    def test_admin_sees_all(self, admin_ctx):
        r = requests.get(f"{BASE_URL}/audit?limit=500",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        logs = r.json()["logs"]
        actions = {l["action"] for l in logs}
        assert {"REGISTER", "UPLOAD", "DOWNLOAD"}.issubset(actions)

    def test_filter_by_action(self, admin_ctx):
        r = requests.get(f"{BASE_URL}/audit?action=DOWNLOAD",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        logs = r.json()["logs"]
        assert len(logs) >= 1
        assert all(l["action"] == "DOWNLOAD" for l in logs)
        assert any(l["tx_hash"].startswith("0x") for l in logs)

    def test_filter_by_status_failure(self, admin_ctx):
        r = requests.get(f"{BASE_URL}/audit?status=failure",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        # earlier employee denied download should appear
        assert all(l["status"] == "failure" for l in r.json()["logs"])

    def test_non_admin_sees_own_only(self, employee_ctx):
        r = requests.get(f"{BASE_URL}/audit",
                         headers=employee_ctx["headers"], timeout=20)
        assert r.status_code == 200
        logs = r.json()["logs"]
        wallet = employee_ctx["acct"].address.lower()
        assert all(l["actor_wallet"] == wallet for l in logs)


# ================= CHAIN =================
class TestChain:
    def test_stats(self, admin_ctx):
        r = requests.get(f"{BASE_URL}/chain/stats",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        s = r.json()
        assert s["blocks"] >= 2 and s["transactions"] >= 1
        assert s["chain_id"] == 1337

    def test_blocks_integrity(self, admin_ctx):
        r = requests.get(f"{BASE_URL}/chain/blocks?limit=500",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        blocks = r.json()["blocks"]
        assert blocks, "expected at least one block"
        # Sorted desc by number
        blocks_sorted = sorted(blocks, key=lambda b: b["number"])
        for i in range(1, len(blocks_sorted)):
            prev, cur = blocks_sorted[i - 1], blocks_sorted[i]
            assert cur["parent_hash"] == prev["hash"], (
                f"chain break at block {cur['number']}: "
                f"parent_hash {cur['parent_hash']} != prev.hash {prev['hash']}")

    def test_single_block(self, admin_ctx):
        r = requests.get(f"{BASE_URL}/chain/blocks/0",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        assert r.json()["block"]["number"] == 0

    def test_transactions_filter(self, admin_ctx):
        wallet = admin_ctx["acct"].address.lower()
        r = requests.get(f"{BASE_URL}/chain/transactions?wallet={wallet}",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        txs = r.json()["transactions"]
        assert txs
        assert all(t["from_wallet"] == wallet or t["to_wallet"] == wallet for t in txs)

    def test_accounts(self, admin_ctx):
        r = requests.get(f"{BASE_URL}/chain/accounts",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        accs = r.json()["accounts"]
        assert accs
        assert all("tx_count" in a and "balance_eth" in a for a in accs)


# ================= NOTIFICATIONS =================
class TestNotifications:
    def test_admin_feed(self, admin_ctx):
        r = requests.get(f"{BASE_URL}/notifications",
                         headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        kinds = {n["kind"] for n in r.json()["notifications"]}
        # we've uploaded + downloaded + user registered
        assert kinds & {"UPLOAD", "DOWNLOAD_ALERT", "USER_REGISTERED"}


# ================= DELETE (run last) =================
class TestDelete:
    def test_non_owner_non_admin_cannot_delete(self, employee_ctx):
        r = requests.delete(f"{BASE_URL}/vault/files/{TestVault.file_id}",
                            headers=employee_ctx["headers"], timeout=20)
        assert r.status_code == 403

    def test_admin_deletes(self, admin_ctx):
        r = requests.delete(f"{BASE_URL}/vault/files/{TestVault.file_id}",
                            headers=admin_ctx["headers"], timeout=20)
        assert r.status_code == 200
        # verify 404 on subsequent fetch
        r2 = requests.get(f"{BASE_URL}/vault/files/{TestVault.file_id}",
                          headers=admin_ctx["headers"], timeout=20)
        assert r2.status_code == 404
