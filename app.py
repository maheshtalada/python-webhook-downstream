from flask import Flask, request, jsonify
from datetime import datetime
import json
import os
import logging

from config import DB_CONFIG, WEBHOOK_SECRET, LOG_ONLY

if not LOG_ONLY:
    import psycopg2
    import psycopg2.extras

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def get_db_connection():
    return psycopg2.connect(**DB_CONFIG)


def parse_payload(req) -> tuple[dict | None, str]:
    """
    Accepts the customer payload in any of these forms sent by the upstream:

      1. Proper JSON body          – Content-Type: application/json
                                     body: { "customer_id": "...", ... }

      2. Stringified JSON (dump)   – Content-Type: application/json  OR  text/plain
                                     body: "{\"customer_id\": \"...\", ...}"

      3. Wrapped stringified JSON  – body: { "data": "{\"customer_id\": ...}" }
                                           { "payload": "{...}" }
                                           { "body": "{...}" }

    Returns (parsed_dict, error_message).
    """
    # ── attempt 1: standard JSON parse ───────────────────────────────────────
    data = req.get_json(silent=True, force=True)

    if isinstance(data, dict):
        # ── attempt 2: wrapper key contains a stringified JSON value ─────────
        for wrapper_key in ("data", "payload", "body", "message", "record"):
            inner = data.get(wrapper_key)
            if isinstance(inner, str):
                try:
                    parsed = json.loads(inner)
                    if isinstance(parsed, dict):
                        logger.info("Unwrapped stringified JSON from key '%s'", wrapper_key)
                        return parsed, ""
                except (json.JSONDecodeError, ValueError):
                    pass
        return data, ""

    # ── attempt 3: raw body is a JSON string (json.dumps output) ─────────────
    if isinstance(data, str):
        try:
            parsed = json.loads(data)
            if isinstance(parsed, dict):
                logger.info("Parsed double-encoded JSON string body")
                return parsed, ""
        except (json.JSONDecodeError, ValueError):
            pass

    # ── attempt 4: body came in as text/plain containing JSON ─────────────────
    try:
        raw = req.get_data(as_text=True).strip()
        if raw:
            # strip surrounding quotes if the upstream sent json.dumps of a string
            if raw.startswith('"') and raw.endswith('"'):
                raw = json.loads(raw)          # un-escape the outer string
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                logger.info("Parsed JSON from raw text body")
                return parsed, ""
    except (json.JSONDecodeError, ValueError):
        pass

    return None, "Could not parse request body as JSON. Expected a JSON object or a JSON-stringified object."


def validate_payload(data: dict) -> tuple[bool, str]:
    required_fields = ["customer_id", "first_name", "last_name", "email"]
    missing = [f for f in required_fields if not data.get(f)]
    if missing:
        return False, f"Missing required fields: {', '.join(missing)}"
    return True, ""


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "timestamp": datetime.utcnow().isoformat()})


@app.route("/webhook/customer", methods=["POST"])
def receive_customer():
    # Optional secret header validation
    if WEBHOOK_SECRET:
        secret = request.headers.get("X-Webhook-Secret")
        if secret != WEBHOOK_SECRET:
            return jsonify({"error": "Unauthorized"}), 401

    data, parse_error = parse_payload(request)
    if data is None:
        logger.warning("Unparseable payload: %s", parse_error)
        return jsonify({"error": parse_error}), 400

    valid, msg = validate_payload(data)
    if not valid:
        return jsonify({"error": msg}), 422

    if LOG_ONLY:
        logger.info("LOG_ONLY mode — payload received:\n%s", json.dumps(data, indent=2))
        return jsonify({
            "message": "Customer received (log-only mode, not persisted)",
            "customer_id": data.get("customer_id"),
            "received_at": datetime.utcnow().isoformat(),
        }), 200

    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

        cur.execute(
            """
            INSERT INTO customers (
                customer_id, first_name, last_name, email, phone,
                address_line1, address_line2, city, state, zip_code, country,
                status, source_system, raw_payload, received_at
            )
            VALUES (
                %(customer_id)s, %(first_name)s, %(last_name)s, %(email)s, %(phone)s,
                %(address_line1)s, %(address_line2)s, %(city)s, %(state)s,
                %(zip_code)s, %(country)s, %(status)s, %(source_system)s,
                %(raw_payload)s, NOW()
            )
            ON CONFLICT (customer_id)
            DO UPDATE SET
                first_name     = EXCLUDED.first_name,
                last_name      = EXCLUDED.last_name,
                email          = EXCLUDED.email,
                phone          = EXCLUDED.phone,
                address_line1  = EXCLUDED.address_line1,
                address_line2  = EXCLUDED.address_line2,
                city           = EXCLUDED.city,
                state          = EXCLUDED.state,
                zip_code       = EXCLUDED.zip_code,
                country        = EXCLUDED.country,
                status         = EXCLUDED.status,
                source_system  = EXCLUDED.source_system,
                raw_payload    = EXCLUDED.raw_payload,
                updated_at     = NOW()
            RETURNING id, customer_id, received_at, updated_at
            """,
            {
                "customer_id":   data.get("customer_id"),
                "first_name":    data.get("first_name"),
                "last_name":     data.get("last_name"),
                "email":         data.get("email"),
                "phone":         data.get("phone"),
                "address_line1": data.get("address", {}).get("line1") if isinstance(data.get("address"), dict) else data.get("address_line1"),
                "address_line2": data.get("address", {}).get("line2") if isinstance(data.get("address"), dict) else data.get("address_line2"),
                "city":          data.get("address", {}).get("city") if isinstance(data.get("address"), dict) else data.get("city"),
                "state":         data.get("address", {}).get("state") if isinstance(data.get("address"), dict) else data.get("state"),
                "zip_code":      data.get("address", {}).get("zip") if isinstance(data.get("address"), dict) else data.get("zip_code"),
                "country":       data.get("address", {}).get("country", "US") if isinstance(data.get("address"), dict) else data.get("country", "US"),
                "status":        data.get("status", "active"),
                "source_system": data.get("source_system", "upstream"),
                "raw_payload":   psycopg2.extras.Json(data),
            },
        )

        row = cur.fetchone()
        conn.commit()
        cur.close()
        conn.close()

        logger.info("Upserted customer %s (db id=%s)", data["customer_id"], row["id"])
        return jsonify({
            "message": "Customer received and stored",
            "id": row["id"],
            "customer_id": row["customer_id"],
            "received_at": row["received_at"].isoformat() if row["received_at"] else None,
            "updated_at":  row["updated_at"].isoformat() if row["updated_at"] else None,
        }), 200

    except psycopg2.Error as e:
        logger.error("DB error: %s", e)
        return jsonify({"error": "Database error", "detail": str(e)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=False)
