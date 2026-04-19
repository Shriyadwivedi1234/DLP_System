# ObsidianVault — Test Credentials

## Admin auto-approval
Any user who registers with the email below is automatically approved and assigned the **admin** role:

- `ADMIN_EMAIL`: **shriyadwivedi29@gmail.com**
- This value is read from `/app/backend/.env` → `ADMIN_EMAIL`.

## Authentication model
There are **no passwords**. Auth uses MetaMask wallet signatures (EIP-191).

### Flow
1. `POST /api/auth/nonce` with `{"wallet_address": "0x..."}` → returns `{nonce, message}`.
2. Sign the returned `message` with the wallet's private key (EIP-191 personal_sign).
3. `POST /api/auth/login` or `POST /api/auth/register` with `{wallet_address, signature, nonce[, email, name, role]}`.
4. Response includes a **JWT token** to use as `Authorization: Bearer <token>`.

### Python test helper using eth-account
```python
from eth_account import Account
from eth_account.messages import encode_defunct
import requests, json

BASE = "https://data-shield-75.preview.emergentagent.com/api"

acct = Account.create()  # Or Account.from_key("0x...")
wallet = acct.address.lower()

# Step 1 — nonce
n = requests.post(f"{BASE}/auth/nonce", json={"wallet_address": wallet}).json()
msg = n["message"]; nonce = n["nonce"]

# Step 2 — sign
signed = Account.sign_message(encode_defunct(text=msg), private_key=acct.key)
sig = signed.signature.hex()
if not sig.startswith("0x"): sig = "0x" + sig

# Step 3 — register (admin-email path auto-approves)
r = requests.post(f"{BASE}/auth/register", json={
    "wallet_address": wallet,
    "email": "shriyadwivedi29@gmail.com",  # admin auto-approve email
    "name": "Test Admin",
    "role": "admin",
    "signature": sig,
    "nonce": nonce,
}).json()
token = r["token"]  # JWT for admin
```

To create a **non-admin** user, use a different email — they will be stuck in `pending` until an admin approves via `POST /api/admin/users/{id}/approve`.

## Integrations
- **Resend** email notifications: key set in `/app/backend/.env` as `RESEND_API_KEY`. In testing mode, emails only deliver to verified addresses. Failed email sends are non-blocking and should NOT fail tests.
- **Simulated blockchain**: every write mints a tx and a block automatically. Genesis block is created on startup.
