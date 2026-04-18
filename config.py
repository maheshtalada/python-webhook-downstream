import os
from dotenv import load_dotenv

load_dotenv()

# ── PostgreSQL connection ─────────────────────────────────────────────────────
DB_CONFIG = {
    "host":     os.getenv("DB_HOST",     "localhost"),
    "port":     int(os.getenv("DB_PORT", "5432")),
    "dbname":   os.getenv("DB_NAME",     "webhook_db"),
    "user":     os.getenv("DB_USER",     "webhook_user"),
    "password": os.getenv("DB_PASSWORD", "changeme"),
}

# ── Optional shared secret for upstream caller ────────────────────────────────
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")   # leave blank to disable auth

# ── Log-only mode: skip DB entirely and just log the payload ──────────────────
LOG_ONLY = os.getenv("LOG_ONLY", "false").lower() in ("1", "true", "yes")
