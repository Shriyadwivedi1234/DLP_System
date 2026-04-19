# ObsidianVault

Blockchain-based Data Leak Prevention System — secure document vault with wallet-based auth, encryption, watermarking, and a tamper-evident audit ledger.

## Quick links
- 📖 **[Deployment guide](./DEPLOY.md)** — step-by-step Vercel + Railway + MongoDB Atlas
- 🧪 **[Test credentials / auth helper](./memory/test_credentials.md)**
- 📋 **[PRD / backlog](./memory/PRD.md)**

## Stack
- **Frontend**: React + Tailwind + ethers v6 (MetaMask)
- **Backend**: FastAPI + Motor (async MongoDB) + Fernet + pypdf + Pillow
- **Auth**: MetaMask wallet signatures (EIP-191) + JWT
- **Ledger**: Simulated EVM (blocks + txs with SHA-256 hash chain in MongoDB)
- **Email**: Resend

## Local dev
```bash
# Backend
cd backend
pip install -r requirements.txt
cp .env.example .env  # edit with your values
uvicorn server:app --reload --host 0.0.0.0 --port 8001

# Frontend
cd frontend
yarn install
cp .env.example .env
yarn start
```

## Architecture
```
MetaMask (signs)                        Resend
    │                                     ▲
    ▼                                     │
  React (Vercel) ──── /api ────► FastAPI (Railway) ─┬─► MongoDB (Atlas)
                                                   │     ├── users
                                                   │     ├── files (encrypted)
                                                   │     ├── blocks + transactions
                                                   │     ├── audit_logs
                                                   │     └── notifications
                                                   │
                                                   └─ Fernet encrypt / pypdf watermark
```
