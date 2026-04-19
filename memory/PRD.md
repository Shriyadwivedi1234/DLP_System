# ObsidianVault — PRD

## Original Problem Statement
Build a **Blockchain-based Data Leak Prevention System** (ObsidianVault) — a secure, role-based document management system combining:
- Encryption + Watermarking
- Blockchain (simulated EVM) for integrity
- Role-Based Access Control (RBAC)
- MetaMask authentication (no passwords)
- Admin monitoring dashboard

Every file access, upload, and download must be **traceable, immutable, and accountable**.

## Architecture (as built)
```
React (Vite/CRA + Tailwind)  ←→  FastAPI  ←→  MongoDB
                                    │
                                    ├── Simulated EVM ledger (blocks + txs in Mongo, SHA-256 hash chain)
                                    ├── Fernet (AES) file encryption
                                    ├── pypdf + reportlab + Pillow watermarking
                                    ├── eth_account EIP-191 signature verification
                                    ├── JWT sessions
                                    └── Resend email notifications
```

## User Personas
- **Admin (Head Manager)** — approves registrations, uploads/assigns files, monitors everything.
- **Manager / HR** — can upload & access assigned docs.
- **Employee** — can only access docs assigned to role/wallet; can request access otherwise.

## Core Requirements (static)
1. MetaMask wallet login via signed nonce (no passwords).
2. Pending-approval registration, admin auto-approval for configured email.
3. Upload → encrypt → hash → on-chain tx; metadata stored in Mongo.
4. Download → watermark with wallet + email + timestamp (PDF, image, text+metadata) → tx on chain → email alert to admin.
5. RBAC: per-file `allowed_roles` + `allowed_wallets`; admin override.
6. Access request flow (employee requests → admin approves).
7. Blockchain explorer (blocks + txs with hash chain integrity).
8. Audit trail with filters.
9. Ganache panel with per-wallet simulated balances + tx counts.
10. Email notifications (Resend): new registration, approval, download alert.

## What's Implemented (v1.0 — 2026-02-19)
- ✅ MetaMask connect + EIP-191 sign-in (ethers v6)
- ✅ Register / login / me / JWT / pending page
- ✅ Admin auto-approval for configured `ADMIN_EMAIL`
- ✅ Secure Vault (upload, search, classification filter, download, delete)
- ✅ Per-file RBAC (roles + wallets) + Access Control Matrix
- ✅ Access Requests (create, approve, deny)
- ✅ Watermarking: PDF overlay, image diagonal+strip, text metadata
- ✅ Blockchain Explorer (blocks, transactions, details panel)
- ✅ Audit Trail with search + filters
- ✅ Admin Center with pending/approved/rejected tabs + role editor
- ✅ Ganache-style panel (accounts, balances, live blocks & txs)
- ✅ Resend email: registration, approval, download alerts
- ✅ Swiss high-contrast dark UI with IBM Plex fonts, 100% data-testid coverage on interactive elements
- ✅ 33/33 backend tests passing

## Prioritized Backlog
### P0 (blockers for v1)
- None remaining.

### P1
- WebSocket live feed for activity + chain pulse.
- IPFS / object storage for large files (currently base64 in Mongo doc; capped at 25 MB).
- Real Ethereum testnet (Sepolia) option for organizations wanting actual on-chain proof.
- Dashboard time-series charts (recharts) for downloads / uploads per day.
- Export audit trail as signed CSV/JSON.

### P2
- Per-org multi-tenant.
- File versioning with diffing.
- AI anomaly detection on download patterns.
- SSO / WebAuthn alongside MetaMask.

## Integrations & Keys
- **Resend** (email) — key set in `/app/backend/.env`.
- **MetaMask / ethers v6** — client-only.
- **Emergent LLM key** — not used yet (reserved for future anomaly detection).

## Next Tasks
1. (Optional) Migrate FastAPI `on_event` → `lifespan` context.
2. (Optional) Verify Resend sender domain for production delivery.
3. Share the app with the admin (shriyadwivedi29@gmail.com) and iterate on feedback.
