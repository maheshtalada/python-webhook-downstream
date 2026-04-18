# Customer Webhook – Downstream Service

A Python/Flask webhook that receives customer data from an upstream system and persists it to PostgreSQL.

---

## Architecture

```
         ┌─────────────────────┐
         │  Upstream System    │
         │  (CRM / Producer)   │
         └──────────┬──────────┘
                    │  HTTPS POST /webhook/customer
                    │  (+ X-Webhook-Secret header)
                    ▼
         ┌─────────────────────┐
         │       Nginx         │  ← TLS termination, rate limiting
         │    (port 443)       │
         └──────────┬──────────┘
                    │  HTTP (localhost)
                    ▼
         ┌─────────────────────┐
         │                     │  ← server
         │  (127.0.0.1:8000)   │
         └──────────┬──────────┘
                    │
                    ▼
         ┌─────────────────────┐
         │    Flask App        │
         │  ┌───────────────┐  │
         │  │ parse_payload │  │  ← handles JSON, stringified JSON,
         │  │ validate      │  │    wrapped payloads
         │  │ upsert        │  │
         │  └───────────────┘  │
         └──────────┬──────────┘
                    │  psycopg2
                    ▼
         ┌─────────────────────┐
         │     PostgreSQL      │
         │   customers table   │  ← upsert on customer_id
         │   (+ raw_payload)   │
         └─────────────────────┘
```

**Request lifecycle**

1. Upstream posts a customer record (any supported format — see §8).
2. Nginx terminates TLS and forwards to Gunicorn over localhost.
3. Flask validates the optional `X-Webhook-Secret`, parses the body, checks required fields.
4. App upserts into `customers` keyed on `customer_id`; full original payload is stored in `raw_payload` (JSONB) for auditability.
5. Response returns the DB id, `customer_id`, and timestamps.

**Log-only mode** (`LOG_ONLY=true`): steps 4–5 are replaced by a console log and a 200 response — useful for local dev without a database.

---

## Project Structure

```
python-webhook-downstream/
├── app.py                   # Flask webhook application
├── config.py                # DB + secret config (reads from .env)
├── schema.sql               # PostgreSQL table definition and indexes
├── requirements.txt         # Python dependencies
├── .env.example             # Environment variable template
├── postman_collection.json  # Postman test collection (9 requests)
└── README.md                # This file
```

---

## Prerequisites

| Tool       | Version | Install                                     |
| ---------- | ------- | ------------------------------------------- |
| Python     | 3.10+   | https://python.org                          |
| PostgreSQL | 13+     | https://postgresql.org                      |
| pip        | latest  | bundled with Python                         |
| Postman    | any     | https://postman.com (optional, for testing) |

---

## 1. Clone / Download the Project

```bash
git clone <your-repo-url>
cd python-webhook-downstream
```

---

## 2. Set Up a Python Virtual Environment

### macOS / Linux

```bash
python3 -m venv venv
source venv/bin/activate
```

### Windows (PowerShell)

```powershell
python -m venv venv
venv\Scripts\activate
```

> If PowerShell blocks activation, run once:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

---

## 3. Install Dependencies

```bash
pip install -r requirements.txt
```

---

## 4. Configure Environment Variables

### macOS / Linux

```bash
cp .env.example .env
```

### Windows (PowerShell / CMD)

```powershell
copy .env.example .env
notepad .env
```

Open `.env` and fill in your values:

```env
DB_HOST=localhost
DB_PORT=5432
DB_NAME=webhook_db
DB_USER=webhook_user
DB_PASSWORD=changeme
WEBHOOK_SECRET=                  # leave blank — auth disabled
PORT=5000
```

| Variable         | Description                                                                          | Default              |
| ---------------- | ------------------------------------------------------------------------------------ | -------------------- |
| `DB_HOST`        | PostgreSQL host                                                                      | `localhost`          |
| `DB_PORT`        | PostgreSQL port                                                                      | `5432`               |
| `DB_NAME`        | Database name                                                                        | `webhook_db`         |
| `DB_USER`        | Database user                                                                        | `webhook_user`       |
| `DB_PASSWORD`    | Database password                                                                    | `changeme`           |
| `WEBHOOK_SECRET` | Shared secret checked via `X-Webhook-Secret` header. **Leave blank to disable auth** | _(blank = disabled)_ |
| `PORT`           | Port the Flask app listens on                                                        | `5000`               |

---

## 5. Set Up PostgreSQL

### Create the database and user

macOS / Linux:

```bash
psql -U postgres
```

Windows: open **SQL Shell (psql)** from the Start menu, or run `psql -U postgres` in PowerShell.
If `psql` isn't found on Windows, add `C:\Program Files\PostgreSQL\<version>\bin` to your PATH.

```sql
CREATE DATABASE webhook_db;
CREATE USER webhook_user WITH PASSWORD 'changeme';
GRANT ALL PRIVILEGES ON DATABASE webhook_db TO webhook_user;
\c webhook_db
GRANT ALL ON SCHEMA public TO webhook_user;
\q
```

### Run the schema

```bash
psql -U webhook_user -d webhook_db -f schema.sql
```

This creates the `customers` table with the following columns:

| Column          | Type                | Notes                                  |
| --------------- | ------------------- | -------------------------------------- |
| `id`            | SERIAL (PK)         | Auto-increment surrogate key           |
| `customer_id`   | VARCHAR(100) UNIQUE | Business key — upsert target           |
| `first_name`    | VARCHAR(100)        | **Required**                           |
| `last_name`     | VARCHAR(100)        | **Required**                           |
| `email`         | VARCHAR(255)        | **Required**, indexed                  |
| `phone`         | VARCHAR(30)         | Optional                               |
| `address_line1` | VARCHAR(255)        | Optional                               |
| `address_line2` | VARCHAR(255)        | Optional                               |
| `city`          | VARCHAR(100)        | Optional                               |
| `state`         | VARCHAR(100)        | Optional                               |
| `zip_code`      | VARCHAR(20)         | Optional                               |
| `country`       | CHAR(2)             | Default: `US`                          |
| `status`        | VARCHAR(50)         | `active` / `inactive` / `suspended`    |
| `source_system` | VARCHAR(100)        | Which upstream system sent the record  |
| `raw_payload`   | JSONB               | Full original payload for auditability |
| `received_at`   | TIMESTAMPTZ         | Set on first insert                    |
| `updated_at`    | TIMESTAMPTZ         | Set on every upsert update             |

---

## 5b. (Optional) Log-Only Mode — Skip the Database

For quick local testing without installing PostgreSQL, set `LOG_ONLY=true` in your `.env`.

The webhook will:

- ✅ Accept and validate the payload
- ✅ Log the full payload to the console
- ❌ Skip the DB write entirely

```env
LOG_ONLY=true
```

In this mode you can ignore all `DB_*` variables and skip section 5 above.

---

## 6. Start the Webhook Server

```bash
python app.py
```

The server starts on `http://localhost:5000` by default.

```
 * Running on http://0.0.0.0:5000
```

---

## 7. API Endpoints

### `GET /health`

Health check — verify the server is running.

```bash
curl http://localhost:5000/health
```

**Response**

```json
{ "status": "ok", "timestamp": "2026-04-18T10:00:00.000000" }
```

---

### `POST /webhook/customer`

Receives a single customer record and inserts/updates it in the database.

**Headers**

| Header             | Required                                  | Description                                                        |
| ------------------ | ----------------------------------------- | ------------------------------------------------------------------ |
| `Content-Type`     | Yes                                       | `application/json` or `text/plain`                                 |
| `X-Webhook-Secret` | Only if `WEBHOOK_SECRET` is set in `.env` | Shared secret for request authentication (not required by default) |

**Required fields in payload**

```
customer_id, first_name, last_name, email
```

**Success response (200)**

```json
{
  "message": "Customer received and stored",
  "id": 1,
  "customer_id": "CUST-001",
  "received_at": "2026-04-18T10:00:00+00:00",
  "updated_at": null
}
```

**Error responses**

| Status | Reason                              |
| ------ | ----------------------------------- |
| `400`  | Missing or unparseable JSON body    |
| `401`  | Wrong or missing `X-Webhook-Secret` |
| `422`  | Payload missing required fields     |
| `500`  | Database error                      |

---

## 8. Supported Payload Formats (JSON Dump Handling)

The webhook auto-detects and parses all of these formats sent by the upstream system:

### Format 1 — Standard JSON (normal case)

```http
POST /webhook/customer
Content-Type: application/json

{
  "customer_id": "CUST-001",
  "first_name": "Jane",
  "last_name": "Doe",
  "email": "jane.doe@example.com",
  "phone": "+1-555-123-4567",
  "address": {
    "line1": "123 Main St",
    "city": "Austin",
    "state": "TX",
    "zip": "78701",
    "country": "US"
  },
  "status": "active",
  "source_system": "upstream-crm"
}
```

### Format 2 — Flat address fields

```json
{
  "customer_id": "CUST-002",
  "first_name": "John",
  "last_name": "Smith",
  "email": "john.smith@example.com",
  "address_line1": "456 Oak Ave",
  "city": "Dallas",
  "state": "TX",
  "zip_code": "75201"
}
```

### Format 3 — Stringified JSON dump (`json.dumps()` output)

```http
POST /webhook/customer
Content-Type: text/plain

"{\"customer_id\": \"CUST-005\", \"first_name\": \"Emma\", ...}"
```

### Format 4 — Stringified JSON inside a wrapper key

```json
{
  "data": "{\"customer_id\": \"CUST-006\", \"first_name\": \"Liam\", ...}"
}
```

> Supported wrapper keys: `data`, `payload`, `body`, `message`, `record`

---

## 9. Testing with Postman

1. Open Postman
2. Click **Import** → select `postman_collection.json`
3. Set the collection variables if needed:
   - `base_url` → `http://localhost:5000`
   - `webhook_secret` → leave blank (auth is disabled by default)
4. Run the requests in order

| Request                                      | Expected Status |
| -------------------------------------------- | --------------- |
| Health Check                                 | 200             |
| POST Customer – Full Payload                 | 200             |
| POST Customer – Flat Address Fields          | 200             |
| POST Customer – Missing Required Fields      | 422             |
| POST Customer – Wrong Secret                 | 401             |
| POST Customer – Upsert Existing              | 200             |
| POST Customer – JSON Dump (stringified body) | 200             |
| POST Customer – JSON Dump in wrapper key     | 200             |
| POST Customer – Double-encoded JSON string   | 200             |

---

## 10. Testing with cURL

### macOS / Linux

```bash
# Health check
curl http://localhost:5000/health

# Send a customer record (no secret required — auth disabled)
curl -X POST http://localhost:5000/webhook/customer \
  -H "Content-Type: application/json" \
  -d '{
    "customer_id": "CUST-001",
    "first_name": "Jane",
    "last_name": "Doe",
    "email": "jane.doe@example.com",
    "phone": "+1-555-123-4567",
    "status": "active",
    "source_system": "upstream-crm"
  }'

# Send a JSON-dumped string (simulating upstream json.dumps())
curl -X POST http://localhost:5000/webhook/customer \
  -H "Content-Type: text/plain" \
  -d '"{\"customer_id\": \"CUST-005\", \"first_name\": \"Emma\", \"last_name\": \"Brown\", \"email\": \"emma@example.com\"}"'
```

### Windows (PowerShell)

```powershell
# Health check
Invoke-RestMethod http://localhost:5000/health

# Send a customer record (no secret required — auth disabled)
Invoke-RestMethod -Uri http://localhost:5000/webhook/customer `
  -Method POST `
  -ContentType "application/json" `
  -Body '{"customer_id":"CUST-001","first_name":"Jane","last_name":"Doe","email":"jane.doe@example.com","phone":"+1-555-123-4567","status":"active","source_system":"upstream-crm"}'
```

---

## 11. Verify Data in PostgreSQL

```bash
psql -U webhook_user -d webhook_db
```

```sql
-- View all customers
SELECT id, customer_id, first_name, last_name, email, status, received_at
FROM customers
ORDER BY received_at DESC;

-- View raw payload
SELECT customer_id, raw_payload
FROM customers
WHERE customer_id = 'CUST-001';
```

---

## Troubleshooting

| Problem                                  | Fix                                                                                        |
| ---------------------------------------- | ------------------------------------------------------------------------------------------ |
| `psycopg2.OperationalError` on startup   | Check DB is running and `.env` credentials are correct                                     |
| `401 Unauthorized`                       | Check `X-Webhook-Secret` header matches `WEBHOOK_SECRET` in `.env`                         |
| `400 Could not parse body`               | Ensure body is valid JSON or a JSON-stringified string                                     |
| `422 Missing required fields`            | Payload must include `customer_id`, `first_name`, `last_name`, `email`                     |
| Port already in use (macOS/Linux)        | Change `PORT` in `.env` or kill the existing process: `lsof -ti:5000 \| xargs kill`        |
| Port already in use (Windows)            | Change `PORT` in `.env`, or: `netstat -ano \| findstr :5000` then `taskkill /PID <pid> /F` |
| Windows: `venv\Scripts\activate` blocked | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` in PowerShell                    |
| Windows: `psql` not recognized           | Add `C:\Program Files\PostgreSQL\<version>\bin` to PATH                                    |
| Windows: Postgres not responding         | Open `services.msc` and verify `postgresql-x64-<version>` is running                       |
