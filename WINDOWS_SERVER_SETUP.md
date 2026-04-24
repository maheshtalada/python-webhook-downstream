# Windows Server Setup Guide — Python Webhook Downstream

This guide walks through deploying the Flask webhook service (`app.py`) on a **Windows Server** (2019 / 2022) as a production-grade, auto-starting service.

**Stack used:**
- Python 3.11+
- Waitress (production WSGI server — pure Python, Windows-native)
- NSSM (runs the app as a Windows Service)
- PostgreSQL (datastore — optional if `LOG_ONLY=true`)
- IIS + URL Rewrite + ARR (optional reverse proxy for HTTPS)

---

## 1. Prerequisites

Install the following on the Windows Server (run installers as Administrator):

| Software | Download | Notes |
|---|---|---|
| Python 3.11+ | https://www.python.org/downloads/windows/ | Check **"Add python.exe to PATH"** during install |
| PostgreSQL 14+ | https://www.postgresql.org/download/windows/ | Remember the `postgres` user password |
| Git for Windows | https://git-scm.com/download/win | Optional, for cloning the repo |
| NSSM | https://nssm.cc/download | Extract `nssm.exe` to `C:\Tools\nssm\` and add to PATH |

Verify from an elevated PowerShell:

```powershell
python --version
psql --version
nssm --version
```

---

## 2. Deploy the application code

```powershell
# Create an apps directory
New-Item -ItemType Directory -Path C:\apps -Force
Set-Location C:\apps

# Clone (or copy) the project
git clone <your-repo-url> python-webhook-downstream
Set-Location C:\apps\python-webhook-downstream

# Create a virtual environment
python -m venv venv

# Activate and install dependencies
.\venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
pip install waitress
```

If PowerShell blocks activation, run once as Admin:
```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

---

## 3. Configure the database

### 3a. Create DB and user

Open **SQL Shell (psql)** and run:

```sql
CREATE DATABASE webhook_db;
CREATE USER webhook_user WITH PASSWORD 'ChangeMe!';
GRANT ALL PRIVILEGES ON DATABASE webhook_db TO webhook_user;
```

### 3b. Apply the schema

From PowerShell, in the project folder:

```powershell
psql -U webhook_user -d webhook_db -h localhost -f schema.sql
```

Skip this section entirely if running in `LOG_ONLY=true` mode.

---

## 4. Configure environment variables

Create `C:\apps\python-webhook-downstream\.env`:

```ini
# Database
DB_HOST=localhost
DB_PORT=5432
DB_NAME=webhook_db
DB_USER=webhook_user
DB_PASSWORD=ChangeMe!

# Optional: if set, incoming requests must send this in X-Webhook-Secret header
WEBHOOK_SECRET=super-secret-value

# Set to true to skip DB writes (useful for first deploy / smoke testing)
LOG_ONLY=false

# Port Waitress will bind to
PORT=5000
```

> The same values can alternatively be set in the NSSM service Environment tab (see §6).

---

## 5. Smoke test with Waitress

Before installing as a service, verify it runs manually:

```powershell
.\venv\Scripts\Activate.ps1
waitress-serve --listen=0.0.0.0:5000 app:app
```

In another PowerShell window:

```powershell
curl http://localhost:5000/health
```

Expected response:
```json
{"status": "ok", "timestamp": "..."}
```

Stop with `Ctrl+C` once confirmed.

---

## 6. Install as a Windows Service (NSSM)

### 6a. Install the service

Run PowerShell **as Administrator**:

```powershell
nssm install WebhookDownstream
```

An NSSM dialog opens. Fill in these tabs:

**Application tab:**
| Field | Value |
|---|---|
| Path | `C:\apps\python-webhook-downstream\venv\Scripts\waitress-serve.exe` |
| Startup directory | `C:\apps\python-webhook-downstream` |
| Arguments | `--listen=0.0.0.0:5000 app:app` |

**Details tab:**
| Field | Value |
|---|---|
| Display name | `Webhook Downstream Service` |
| Description | `Flask webhook receiver for customer payloads` |
| Startup type | `Automatic` |

**I/O tab** — capture logs to disk:
| Field | Value |
|---|---|
| Output (stdout) | `C:\apps\python-webhook-downstream\logs\stdout.log` |
| Error (stderr) | `C:\apps\python-webhook-downstream\logs\stderr.log` |

Create the log folder first:
```powershell
New-Item -ItemType Directory -Path C:\apps\python-webhook-downstream\logs -Force
```

**File Rotation tab** (recommended):
- Tick "Rotate files"
- Rotate when larger than `10485760` bytes (10 MB)

**Environment tab** — paste the env vars (one per line):
```
DB_HOST=localhost
DB_PORT=5432
DB_NAME=webhook_db
DB_USER=webhook_user
DB_PASSWORD=ChangeMe!
WEBHOOK_SECRET=super-secret-value
LOG_ONLY=false
PORT=5000
```

Click **Install service**.

### 6b. Start and verify

```powershell
nssm start WebhookDownstream
Get-Service WebhookDownstream
curl http://localhost:5000/health
```

Useful NSSM commands:
```powershell
nssm stop    WebhookDownstream
nssm restart WebhookDownstream
nssm edit    WebhookDownstream      # re-open the config dialog
nssm remove  WebhookDownstream      # uninstall
```

---

## 7. Firewall

Allow inbound traffic to the port (skip if fronting with IIS on 443):

```powershell
New-NetFirewallRule `
  -DisplayName "Webhook Downstream 5000" `
  -Direction Inbound `
  -Protocol TCP `
  -LocalPort 5000 `
  -Action Allow
```

---

## 8. (Recommended) IIS reverse proxy for HTTPS

Exposing Waitress directly to the internet is fine for internal traffic, but for public HTTPS use IIS in front.

### 8a. Install IIS + required modules

```powershell
Install-WindowsFeature -Name Web-Server -IncludeManagementTools
```

Then download and install:
- **URL Rewrite Module** — https://www.iis.net/downloads/microsoft/url-rewrite
- **Application Request Routing (ARR)** — https://www.iis.net/downloads/microsoft/application-request-routing

### 8b. Enable ARR proxy

1. Open **IIS Manager** → select the server node (top level)
2. Double-click **Application Request Routing Cache**
3. Click **Server Proxy Settings** (right panel)
4. Tick **Enable proxy** → Apply

### 8c. Create the site and rewrite rule

1. In IIS Manager, create a new Site (e.g. `webhook`) bound to port `443` with your TLS certificate
2. Select the site → open **URL Rewrite** → **Add Rule(s)** → **Blank rule**
3. Configure:
   - **Match URL** → Pattern: `(.*)`
   - **Action** → Type: `Rewrite`, Rewrite URL: `http://localhost:5000/{R:1}`
   - Tick **Append query string**

4. Restart the site

Now: only port 443 is exposed; Waitress stays on `localhost:5000`. Adjust firewall rules accordingly — remove the 5000 inbound rule.

---

## 9. Post-deploy verification

From another machine:

```powershell
# Health check
curl https://<server-hostname>/health

# Sample webhook POST (adjust secret + payload as needed)
curl -X POST https://<server-hostname>/webhook/customer `
  -H "Content-Type: application/json" `
  -H "X-Webhook-Secret: super-secret-value" `
  -d '{\"customer_id\":\"C001\",\"first_name\":\"Jane\",\"last_name\":\"Doe\",\"email\":\"jane@example.com\"}'
```

Expected: `200 OK` with `"message": "Customer received and stored"`.

---

## 10. Updating the application

```powershell
Set-Location C:\apps\python-webhook-downstream
nssm stop WebhookDownstream

git pull
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

nssm start WebhookDownstream
```

---

## 11. Troubleshooting

| Symptom | Check |
|---|---|
| Service won't start | `C:\apps\python-webhook-downstream\logs\stderr.log` |
| `ModuleNotFoundError` | Venv path in NSSM is wrong, or `pip install -r requirements.txt` skipped |
| DB connection errors | `pg_hba.conf` allows local connections; firewall on port 5432 if remote DB |
| 401 Unauthorized | `X-Webhook-Secret` header missing or mismatched |
| 502 from IIS | Waitress service not running, or ARR proxy not enabled |
| Port already in use | `Get-NetTCPConnection -LocalPort 5000` to find the holder |

View recent service logs:
```powershell
Get-Content C:\apps\python-webhook-downstream\logs\stdout.log -Tail 100 -Wait
```

---

## Quick reference — file layout

```
C:\apps\python-webhook-downstream\
├── app.py
├── config.py
├── requirements.txt
├── schema.sql
├── .env
├── venv\
└── logs\
    ├── stdout.log
    └── stderr.log
```
