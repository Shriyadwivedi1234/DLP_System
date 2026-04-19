# Deploying ObsidianVault

This app has three pieces that need to run in production:

| Piece | Recommended host | Why |
|---|---|---|
| **MongoDB** | MongoDB Atlas (free M0 tier) | Managed, 512 MB free, global |
| **FastAPI backend** | Railway (or Render / Fly.io) | Supports Docker + long-running Python |
| **React frontend** | Vercel | Fastest static-site host, free tier |

Total monthly cost at idle scale: **$0**.

---

## Step 1 — MongoDB Atlas (2 min)

1. Sign up: <https://www.mongodb.com/cloud/atlas/register>
2. Build a Database → **M0 (Free)** → pick a region close to your Railway region → Create.
3. **Security → Database Access** → Add New User → username/password → `Read and write to any database`.
4. **Security → Network Access** → Add IP Address → `0.0.0.0/0` (allow from anywhere).
5. **Database → Connect → Drivers (Python)** → copy the URI. It looks like:
   ```
   mongodb+srv://<user>:<password>@cluster0.xxxxx.mongodb.net/?retryWrites=true&w=majority
   ```
   Replace `<user>` and `<password>` with your values. **Save this string** — you'll paste it into Railway.

---

## Step 2 — Backend on Railway (5 min)

### 2a. Generate production secrets locally

```bash
# JWT secret
python -c "import secrets; print(secrets.token_urlsafe(48))"

# Fernet encryption key  (keep this safe — changing it breaks existing file decryption!)
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### 2b. Push the code to GitHub
Push the `/app` repo to GitHub. Railway deploys from a Git repo.

### 2c. Create the Railway service

1. Sign up / in at <https://railway.app>.
2. **New Project → Deploy from GitHub repo** → pick your repo.
3. When prompted for root directory, choose `/backend`.
   (Railway auto-detects the `Dockerfile`.)
4. Go to the service → **Variables** tab → add these env vars:

   | Key | Value |
   |---|---|
   | `MONGO_URL` | the Atlas URI from Step 1 |
   | `DB_NAME` | `obsidianvault` |
   | `CORS_ORIGINS` | leave blank for now — we'll come back after Vercel deploy |
   | `JWT_SECRET` | the secret from Step 2a |
   | `JWT_ALGORITHM` | `HS256` |
   | `ENCRYPTION_KEY` | the Fernet key from Step 2a |
   | `RESEND_API_KEY` | `re_gZNGKnaT_MNpe9DZpQ39sAhXAAkc7K5aP` (your key) |
   | `SENDER_EMAIL` | `onboarding@resend.dev` |
   | `ADMIN_EMAIL` | `shriyadwivedi29@gmail.com` |

5. **Settings → Networking → Generate Domain** → Railway gives you something like `obsidian-backend-production.up.railway.app`.
6. **Save this URL** — it's your backend base URL.
7. Test it: `curl https://<your-domain>/api/health` should return `{"status":"ok",...}`.

---

## Step 3 — Frontend on Vercel (3 min)

1. Sign up / in at <https://vercel.com>.
2. **Add New → Project** → import the same GitHub repo.
3. Set **Root Directory** to `frontend`.
4. Framework preset: **Create React App** (auto-detected).
5. Under **Environment Variables**, add:

   | Key | Value |
   |---|---|
   | `REACT_APP_BACKEND_URL` | your Railway URL (no trailing slash), e.g. `https://obsidian-backend-production.up.railway.app` |

6. Click **Deploy**. Vercel gives you a URL like `https://obsidian-vault.vercel.app`.

---

## Step 4 — Wire CORS back to the frontend URL

1. Back on Railway, update the `CORS_ORIGINS` env var to your Vercel URL:
   ```
   CORS_ORIGINS=https://obsidian-vault.vercel.app
   ```
   (To allow previews too: `https://obsidian-vault.vercel.app,https://*.vercel.app`)
2. Railway auto-redeploys.

---

## Step 5 — Sign in as admin

1. Open your Vercel URL in a browser with MetaMask installed.
2. **Connect MetaMask** → approve in the extension.
3. Click **Sign in with wallet** → you'll be prompted to register (first time).
4. Register with email `shriyadwivedi29@gmail.com` (your configured admin email) → auto-approved as admin.

---

## Alternative hosts

### Render (instead of Railway)
- New → Web Service → Docker → point at `/backend`.
- Set env vars identically.
- Health check path: `/api/health`.
- Free tier sleeps after inactivity; first request takes ~30 s to wake.

### Fly.io (instead of Railway)
- Install `flyctl` → `fly launch` inside `/backend` → accept Dockerfile detection.
- `fly secrets set MONGO_URL=...` for each env var.
- `fly deploy`.

### Netlify (instead of Vercel)
- Works the same as Vercel; use `frontend` as base directory, build command `yarn build`, publish `build`.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| CORS error in browser console | `CORS_ORIGINS` on Railway doesn't include Vercel URL | Add it, wait for redeploy |
| "Network error" on login | `REACT_APP_BACKEND_URL` wrong or missing on Vercel | Check, redeploy frontend |
| 500 on any /api call | Mongo connection failed | Verify Atlas IP whitelist = `0.0.0.0/0` and URI password is URL-encoded |
| Previously uploaded files can't decrypt | `ENCRYPTION_KEY` changed | Restore original key or accept files are lost |
| Emails not arriving | Resend sandbox only delivers to verified addresses | Verify your domain in Resend dashboard |
| MetaMask not detected | User is on mobile or doesn't have extension | Instruct to use desktop with MetaMask, or MetaMask mobile browser |

---

## Going further

- **Verify a custom domain** in Vercel and Railway (both support free custom domains).
- **Switch JWT to a rotating key** for better security hygiene.
- **Move file storage to S3/R2** if you expect files >25 MB.
- **Add HTTPS-only cookies** if you swap JWT-in-localStorage for cookie sessions.
