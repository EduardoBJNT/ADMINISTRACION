import io
import json
import os
import re
import sqlite3
import uuid
import zipfile
import csv
import hashlib
from threading import Lock, Thread
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from xml.etree import ElementTree as ET

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, request, send_from_directory
from pypdf import PdfReader

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

FRONTEND_DIR = BASE_DIR / "frontend"
DB_PATH = Path(os.getenv("DB_PATH", BASE_DIR / "data" / "cxp_data.db"))
APP_API_KEY = os.getenv("APP_API_KEY", "").strip()
ALLOW_SANDBOX = os.getenv("ALLOW_SANDBOX", "false").lower() == "true"
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "64"))
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("ALLOWED_ORIGINS", "http://localhost:5070,http://127.0.0.1:5070").split(",")
    if origin.strip()
]

app = Flask(__name__, static_folder=str(FRONTEND_DIR), static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
sat_download_lock = Lock()


@app.after_request
def add_cors_headers(response):
    origin = request.headers.get("Origin")
    if origin and origin in ALLOWED_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type,Authorization,X-API-Key"
    response.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
    return response


def require_api_key(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if request.method == "OPTIONS":
            return ("", 204)
        if APP_API_KEY:
            provided = request.headers.get("X-API-Key") or request.headers.get("Authorization", "").replace("Bearer ", "")
            if provided != APP_API_KEY:
                return jsonify({"error": "No autorizado"}), 401
        return fn(*args, **kwargs)

    return wrapper


def db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def cleanup_stale_sat_jobs(max_age_minutes=30):
    cutoff = (datetime.now() - timedelta(minutes=max_age_minutes)).strftime("%Y-%m-%d %H:%M:%S")
    with db() as conn:
        conn.execute(
            """
            UPDATE sat_download_jobs
            SET status='ERROR',
                error_message=COALESCE(error_message, 'Trabajo interrumpido o sin respuesta del SAT. Inicia una nueva descarga.'),
                progress_message=COALESCE(progress_message, 'Trabajo interrumpido o sin respuesta del SAT.'),
                completed_at=COALESCE(completed_at, ?)
            WHERE completed_at IS NULL
              AND status IN ('PROCESSING', 'CONNECTING', 'REQUESTED', 'VERIFYING', 'DOWNLOADING', 'IMPORTING')
              AND created_at < ?
            """,
            (now(), cutoff),
        )


def init_db():
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS invoices (
                uuid TEXT PRIMARY KEY,
                filename TEXT,
                supplier_rfc TEXT,
                supplier_name TEXT,
                receiver_rfc TEXT,
                receiver_name TEXT,
                folio TEXT,
                issued_at TEXT,
                currency TEXT,
                exchange_rate REAL,
                subtotal REAL,
                total REAL,
                xml_content TEXT,
                parsed_json TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS invoice_items (
                id TEXT PRIMARY KEY,
                invoice_uuid TEXT NOT NULL,
                item_code TEXT,
                description TEXT,
                qty REAL,
                unit_price REAL,
                amount REAL,
                FOREIGN KEY(invoice_uuid) REFERENCES invoices(uuid) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS purchase_orders (
                id TEXT PRIMARY KEY,
                oc_number TEXT UNIQUE,
                supplier_rfc TEXT,
                supplier_name TEXT,
                currency TEXT,
                exchange_rate REAL,
                total_amount REAL,
                status TEXT,
                source TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS purchase_order_items (
                id TEXT PRIMARY KEY,
                purchase_order_id TEXT NOT NULL,
                item_code TEXT,
                description TEXT,
                qty_ordered REAL,
                unit_price REAL,
                FOREIGN KEY(purchase_order_id) REFERENCES purchase_orders(id) ON DELETE CASCADE
            );

            CREATE UNIQUE INDEX IF NOT EXISTS idx_po_item_unique
            ON purchase_order_items (purchase_order_id, item_code, description);

            CREATE TABLE IF NOT EXISTS receipts (
                id TEXT PRIMARY KEY,
                receipt_number TEXT UNIQUE,
                purchase_order_id TEXT,
                supplier_rfc TEXT,
                supplier_name TEXT,
                status TEXT,
                source TEXT,
                received_at TEXT,
                FOREIGN KEY(purchase_order_id) REFERENCES purchase_orders(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS receipt_items (
                id TEXT PRIMARY KEY,
                receipt_id TEXT NOT NULL,
                item_code TEXT,
                description TEXT,
                qty_received REAL,
                unit_price REAL,
                FOREIGN KEY(receipt_id) REFERENCES receipts(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reconciliation_results (
                id TEXT PRIMARY KEY,
                invoice_uuid TEXT UNIQUE,
                purchase_order_id TEXT,
                receipt_id TEXT,
                score REAL,
                status TEXT,
                diff_amount REAL,
                diff_qty REAL,
                details TEXT,
                created_at TEXT,
                FOREIGN KEY(invoice_uuid) REFERENCES invoices(uuid) ON DELETE CASCADE,
                FOREIGN KEY(purchase_order_id) REFERENCES purchase_orders(id) ON DELETE SET NULL,
                FOREIGN KEY(receipt_id) REFERENCES receipts(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS reconciliation_settings (
                key TEXT PRIMARY KEY,
                value TEXT
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id TEXT PRIMARY KEY,
                user TEXT,
                action TEXT,
                document TEXT,
                changes TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS import_history (
                id TEXT PRIMARY KEY,
                import_type TEXT,
                file_name TEXT,
                file_sha256 TEXT UNIQUE,
                summary_json TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS po_status_overrides (
                purchase_order_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                reason TEXT,
                updated_by TEXT,
                updated_at TEXT,
                FOREIGN KEY(purchase_order_id) REFERENCES purchase_orders(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS sat_download_jobs (
                id TEXT PRIMARY KEY,
                request_type TEXT,
                date_from TEXT,
                date_to TEXT,
                status TEXT,
                request_id TEXT,
                packages_count INTEGER DEFAULT 0,
                xmls_imported INTEGER DEFAULT 0,
                cfdis_count INTEGER DEFAULT 0,
                progress_message TEXT,
                last_checked_at TEXT,
                error_message TEXT,
                created_at TEXT,
                completed_at TEXT
            );

            CREATE TABLE IF NOT EXISTS sat_invoice_repository (
                invoice_uuid TEXT PRIMARY KEY,
                last_job_id TEXT,
                request_type TEXT,
                date_from TEXT,
                date_to TEXT,
                sat_downloaded_at TEXT,
                updated_at TEXT,
                FOREIGN KEY(invoice_uuid) REFERENCES invoices(uuid) ON DELETE CASCADE,
                FOREIGN KEY(last_job_id) REFERENCES sat_download_jobs(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS supplier_invoice_pdfs (
                id TEXT PRIMARY KEY,
                filename TEXT,
                supplier_name TEXT,
                supplier_rfc TEXT,
                invoice_number TEXT,
                invoice_date TEXT,
                currency TEXT,
                total REAL,
                detected_oc_number TEXT,
                matched_purchase_order_id TEXT,
                raw_text_preview TEXT,
                created_at TEXT,
                FOREIGN KEY(matched_purchase_order_id) REFERENCES purchase_orders(id) ON DELETE SET NULL
            );
            """
        )
        defaults = {
            "tolerance_price_pct": "1.0",
            "tolerance_qty_diff": "0.0",
            "min_score_auto": "90",
            "min_score_manual": "60",
        }
        for key, value in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO reconciliation_settings (key, value) VALUES (?, ?)",
                (key, value),
            )
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(sat_download_jobs)").fetchall()}
        for column, ddl in {
            "cfdis_count": "ALTER TABLE sat_download_jobs ADD COLUMN cfdis_count INTEGER DEFAULT 0",
            "progress_message": "ALTER TABLE sat_download_jobs ADD COLUMN progress_message TEXT",
            "last_checked_at": "ALTER TABLE sat_download_jobs ADD COLUMN last_checked_at TEXT",
        }.items():
            if column not in columns:
                conn.execute(ddl)
        conn.execute(
            """
            UPDATE sat_download_jobs
            SET status='ERROR',
                error_message=COALESCE(error_message, 'Trabajo SAT interrumpido por reinicio del servidor. Inicia una nueva descarga.'),
                progress_message='Trabajo SAT interrumpido por reinicio del servidor.',
                completed_at=COALESCE(completed_at, ?)
            WHERE completed_at IS NULL
              AND status IN ('PROCESSING', 'CONNECTING', 'REQUESTED', 'VERIFYING', 'DOWNLOADING', 'IMPORTING')
            """,
            (now(),),
        )


init_db()


def strip_ns(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def find_child(node, name):
    for child in list(node):
        if strip_ns(child.tag) == name:
            return child
    return None


def find_children(node, name):
    return [child for child in list(node) if strip_ns(child.tag) == name]


def parse_cfdi(xml_bytes):
    parser = ET.XMLParser()
    root = ET.fromstring(xml_bytes, parser=parser)
    emisor = find_child(root, "Emisor")
    receptor = find_child(root, "Receptor")
    conceptos_node = find_child(root, "Conceptos")
    complemento = find_child(root, "Complemento")

    timbre = None
    if complemento is not None:
        for child in list(complemento):
            if strip_ns(child.tag) == "TimbreFiscalDigital":
                timbre = child
                break

    serie = root.attrib.get("Serie", "")
    folio = root.attrib.get("Folio", "")
    serie_folio = "-".join([p for p in [serie, folio] if p])
    fiscal_uuid = (timbre.attrib.get("UUID", "") if timbre is not None else "").upper()
    if not fiscal_uuid:
        fiscal_uuid = "SIN-UUID-" + uuid.uuid5(uuid.NAMESPACE_OID, xml_bytes.decode("utf-8", "replace")).hex.upper()

    items = []
    if conceptos_node is not None:
        for c in find_children(conceptos_node, "Concepto"):
            qty = safe_float(c.attrib.get("Cantidad"))
            unit_price = safe_float(c.attrib.get("ValorUnitario"))
            amount = safe_float(c.attrib.get("Importe"))
            items.append(
                {
                    "item_code": c.attrib.get("NoIdentificacion") or c.attrib.get("ClaveProdServ", ""),
                    "sat_code": c.attrib.get("ClaveProdServ", ""),
                    "description": c.attrib.get("Descripcion", ""),
                    "qty": qty,
                    "unit_price": unit_price,
                    "amount": amount,
                }
            )

    return {
        "uuid": fiscal_uuid,
        "supplier_rfc": emisor.attrib.get("Rfc", "") if emisor is not None else "",
        "supplier_name": emisor.attrib.get("Nombre", "") if emisor is not None else "",
        "receiver_rfc": receptor.attrib.get("Rfc", "") if receptor is not None else "",
        "receiver_name": receptor.attrib.get("Nombre", "") if receptor is not None else "",
        "folio": serie_folio or folio,
        "issued_at": root.attrib.get("Fecha", ""),
        "currency": root.attrib.get("Moneda", "MXN"),
        "exchange_rate": safe_float(root.attrib.get("TipoCambio"), 1.0),
        "subtotal": safe_float(root.attrib.get("SubTotal")),
        "total": safe_float(root.attrib.get("Total")),
        "items": items,
    }


def safe_float(value, default=0.0):
    try:
        if value in (None, ""):
            return default
        return float(str(value).replace(",", ""))
    except Exception:
        return default


def parse_date_ddmmyyyy(value):
    raw = (value or "").strip()
    if not raw:
        return ""
    try:
        return datetime.strptime(raw, "%d/%m/%Y").strftime("%Y-%m-%d")
    except Exception:
        return raw


def normalize_header(name):
    text = (name or "").strip().lower()
    replacements = {
        "á": "a",
        "é": "e",
        "í": "i",
        "ó": "o",
        "ú": "u",
        "ñ": "n",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    text = text.replace("\ufeff", "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_rfc(value):
    return re.sub(r"\s+", "", (value or "").upper())


def is_real_rfc(value):
    rfc = normalize_rfc(value)
    if not rfc:
        return False
    if rfc in {"XAXX010101000", "XEXX010101000", "EKU9003173C9", "BAJ100903KC6"}:
        return False
    return bool(re.match(r"^[A-Z&Ñ]{3,4}\d{6}[A-Z0-9]{3}$", rfc))


def is_synthetic_rfc(value):
    rfc = normalize_rfc(value)
    if not rfc:
        return True
    return rfc.startswith("BINDPROV-") or rfc.startswith("CSVRECPROV-") or rfc.startswith("PROV")


def normalize_supplier_key(value):
    text = normalize_header(value)
    if not text:
        return ""
    text = re.sub(r"[^a-z0-9& ]+", " ", text)
    noise_tokens = {
        "sa", "de", "cv", "sadecv", "s", "a", "c", "v", "the", "group", "holding",
        "holdings", "corp", "corporativo", "company", "co", "inc", "llc", "ltd",
    }
    parts = [p for p in re.split(r"\s+", text) if p and p not in noise_tokens]
    return " ".join(parts)


def supplier_names_similar(a, b):
    ak = normalize_supplier_key(a)
    bk = normalize_supplier_key(b)
    if not ak or not bk:
        return False
    return ak == bk or ak in bk or bk in ak


def supplier_match_by_identity(left_name, left_rfc, right_name, right_rfc):
    l_rfc = normalize_rfc(left_rfc)
    r_rfc = normalize_rfc(right_rfc)
    if is_real_rfc(l_rfc) and is_real_rfc(r_rfc):
        return l_rfc == r_rfc
    return supplier_names_similar(left_name, right_name)


def infer_supplier_rfc(conn, supplier_name, provided_rfc=""):
    clean_provided = normalize_rfc(provided_rfc)
    if is_real_rfc(clean_provided):
        return clean_provided

    rows = conn.execute(
        """
        SELECT supplier_rfc, supplier_name, created_at
        FROM invoices
        WHERE supplier_rfc IS NOT NULL AND supplier_rfc <> ''
        ORDER BY created_at DESC
        """
    ).fetchall()
    scores = {}
    for row in rows:
        candidate_rfc = normalize_rfc(row["supplier_rfc"])
        if not is_real_rfc(candidate_rfc):
            continue
        if supplier_names_similar(supplier_name, row["supplier_name"] or ""):
            scores[candidate_rfc] = scores.get(candidate_rfc, 0) + 1
    if scores:
        return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[0][0]

    return clean_provided


def parse_csv_with_normalized_headers(csv_bytes):
    text = csv_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV sin encabezados")

    normalized_map = {}
    for original in reader.fieldnames:
        normalized_map[normalize_header(original)] = original
    rows = list(reader)
    return reader.fieldnames, normalized_map, rows


def get_csv_value(row, normalized_map, aliases):
    for alias in aliases:
        key = normalized_map.get(normalize_header(alias))
        if key is not None:
            return row.get(key)
    return None


def save_invoice(xml_bytes, filename):
    parsed = parse_cfdi(xml_bytes)
    xml_text = xml_bytes.decode("utf-8", "replace")
    with db() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO invoices (
                uuid, filename, supplier_rfc, supplier_name, receiver_rfc, receiver_name,
                folio, issued_at, currency, exchange_rate, subtotal, total,
                xml_content, parsed_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                parsed["uuid"],
                filename,
                parsed["supplier_rfc"],
                parsed["supplier_name"],
                parsed["receiver_rfc"],
                parsed["receiver_name"],
                parsed["folio"],
                parsed["issued_at"],
                parsed["currency"],
                parsed["exchange_rate"],
                parsed["subtotal"],
                parsed["total"],
                xml_text,
                json.dumps(parsed, ensure_ascii=False),
                now(),
            ),
        )
        conn.execute("DELETE FROM invoice_items WHERE invoice_uuid = ?", (parsed["uuid"],))
        for item in parsed["items"]:
            conn.execute(
                """
                INSERT INTO invoice_items (
                    id, invoice_uuid, item_code, description, qty, unit_price, amount
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    parsed["uuid"],
                    item["item_code"],
                    item["description"],
                    item["qty"],
                    item["unit_price"],
                    item["amount"],
                ),
            )
    reconcile_invoice(parsed["uuid"])
    return parsed


def settings():
    with db() as conn:
        return {row["key"]: safe_float(row["value"]) for row in conn.execute("SELECT key, value FROM reconciliation_settings")}


def reconcile_invoice(invoice_uuid):
    cfg = settings()
    tolerance_price = cfg.get("tolerance_price_pct", 1.0) / 100
    tolerance_qty = cfg.get("tolerance_qty_diff", 0.0)
    min_auto = cfg.get("min_score_auto", 90.0)
    min_manual = cfg.get("min_score_manual", 60.0)

    with db() as conn:
        invoice = conn.execute("SELECT * FROM invoices WHERE uuid = ?", (invoice_uuid,)).fetchone()
        if not invoice:
            return None
        invoice_items = conn.execute("SELECT * FROM invoice_items WHERE invoice_uuid = ?", (invoice_uuid,)).fetchall()
        inv_supplier_rfc = normalize_rfc(invoice["supplier_rfc"] or "")
        if is_real_rfc(inv_supplier_rfc):
            pos = conn.execute("SELECT * FROM purchase_orders WHERE UPPER(REPLACE(supplier_rfc,' ','')) = ?", (inv_supplier_rfc,)).fetchall()
        else:
            pos = []
        if not pos:
            all_pos = conn.execute("SELECT * FROM purchase_orders").fetchall()
            pos = [
                po for po in all_pos
                if supplier_match_by_identity(
                    po["supplier_name"] or "",
                    po["supplier_rfc"] or "",
                    invoice["supplier_name"] or "",
                    invoice["supplier_rfc"] or "",
                )
            ]

        if not pos:
            return save_result(conn, invoice_uuid, None, None, 0, "PENDING_OC_MATCH", invoice["total"], 0, {
                "alert": "No existe una orden de compra para el RFC proveedor de esta factura."
            })

        best = None
        for po in pos:
            po_items = conn.execute("SELECT * FROM purchase_order_items WHERE purchase_order_id = ?", (po["id"],)).fetchall()
            po_by_code = {item["item_code"]: item for item in po_items if item["item_code"]}
            score = 0.0
            details = {}

            folio = (invoice["folio"] or "").upper()
            oc_number = (po["oc_number"] or "").upper()
            if oc_number and (oc_number in folio or folio in oc_number):
                score += 35
                details["oc"] = "Coincidencia directa por folio/OC."
            elif invoice["total"] and abs(invoice["total"] - po["total_amount"]) / invoice["total"] <= tolerance_price:
                score += 20
                details["oc"] = "Coincidencia por proveedor e importe."
            else:
                details["oc"] = "Sin coincidencia directa por folio o importe."

            matched_sku = 0
            matched_qty = 0
            matched_price = 0
            for item in invoice_items:
                po_item = po_by_code.get(item["item_code"])
                if not po_item:
                    continue
                matched_sku += 1
                if item["qty"] <= po_item["qty_ordered"] + tolerance_qty:
                    matched_qty += 1
                po_price = po_item["unit_price"] or 0
                if po_price and abs(item["unit_price"] - po_price) / po_price <= tolerance_price:
                    matched_price += 1

            total_items = max(len(invoice_items), 1)
            score += (matched_sku / total_items) * 25
            score += (matched_qty / total_items) * 25
            score += (matched_price / total_items) * 15
            details.update({
                "sku": f"{matched_sku}/{total_items} partidas coinciden.",
                "qty": f"{matched_qty}/{total_items} cantidades dentro de tolerancia.",
                "price": f"{matched_price}/{total_items} precios dentro de tolerancia.",
            })

            if best is None or score > best["score"]:
                best = {"po": po, "score": score, "details": details}

        po = best["po"]
        receipts = conn.execute("SELECT * FROM receipts WHERE purchase_order_id = ? AND status = 'COMPLETED'", (po["id"],)).fetchall()
        receipt_id = receipts[0]["id"] if receipts else None
        if not receipts:
            return save_result(conn, invoice_uuid, po["id"], None, best["score"], "PENDING_RECEIPT", 0, 0, {
                **best["details"],
                "alert": "Existe factura, pero no existe recepción registrada para esta OC.",
            })

        received_by_code = {}
        for receipt in receipts:
            for item in conn.execute("SELECT * FROM receipt_items WHERE receipt_id = ?", (receipt["id"],)):
                received_by_code[item["item_code"]] = received_by_code.get(item["item_code"], 0) + item["qty_received"]

        diff_qty = 0.0
        diff_amount = 0.0
        for item in invoice_items:
            received_qty = received_by_code.get(item["item_code"], 0.0)
            if item["qty"] > received_qty + tolerance_qty:
                diff_qty += item["qty"] - received_qty
            po_item = conn.execute(
                "SELECT * FROM purchase_order_items WHERE purchase_order_id = ? AND item_code = ?",
                (po["id"], item["item_code"]),
            ).fetchone()
            if po_item and po_item["unit_price"]:
                price_diff = abs(item["unit_price"] - po_item["unit_price"])
                if price_diff / po_item["unit_price"] > tolerance_price:
                    diff_amount += price_diff * item["qty"]

        if best["score"] < min_manual:
            status = "PENDING_OC_MATCH"
        elif best["score"] < min_auto:
            status = "PENDING_MANUAL_REVIEW"
        elif diff_qty > 0:
            status = "QTY_DIFFERENCE"
        elif diff_amount > 0:
            status = "PRICE_DIFFERENCE"
        else:
            status = "FULLY_MATCHED"

        details = {**best["details"], "alert": status}
        return save_result(conn, invoice_uuid, po["id"], receipt_id, best["score"], status, diff_amount, diff_qty, details)


def save_result(conn, invoice_uuid, po_id, receipt_id, score, status, diff_amount, diff_qty, details):
    existing = conn.execute("SELECT id FROM reconciliation_results WHERE invoice_uuid = ?", (invoice_uuid,)).fetchone()
    rec_id = existing["id"] if existing else str(uuid.uuid4())
    if existing:
        conn.execute(
            """
            UPDATE reconciliation_results
            SET purchase_order_id = ?, receipt_id = ?, score = ?, status = ?,
                diff_amount = ?, diff_qty = ?, details = ?, created_at = ?
            WHERE id = ?
            """,
            (po_id, receipt_id, score, status, diff_amount, diff_qty, json.dumps(details, ensure_ascii=False), now(), rec_id),
        )
    else:
        conn.execute(
            """
            INSERT INTO reconciliation_results (
                id, invoice_uuid, purchase_order_id, receipt_id, score, status,
                diff_amount, diff_qty, details, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (rec_id, invoice_uuid, po_id, receipt_id, score, status, diff_amount, diff_qty, json.dumps(details, ensure_ascii=False), now()),
        )
    return status


def parse_bind_pdf(file_stream):
    reader = PdfReader(file_stream)
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    normalized = re.sub(r"\s+", " ", text)
    lower = normalized.lower()
    is_receipt = "recepción" in lower or "recepcion" in lower or "rec-" in lower

    if is_receipt:
        doc_match = re.search(r"\bREC\s*-\s*([A-Za-z0-9-]+)", normalized, re.I)
        doc_number = f"REC-{doc_match.group(1).strip()}" if doc_match else f"REC-{uuid.uuid4().hex[:6].upper()}"
    else:
        doc_match = re.search(r"(?:\bOC\b|Orden de compra|Folio)\s*-?\s*([A-Za-z0-9-]+)", normalized, re.I)
        raw = doc_match.group(1).strip() if doc_match else uuid.uuid4().hex[:6].upper()
        doc_number = raw if raw.upper().startswith("OC-") else f"OC-{raw.upper()}"

    rfcs = re.findall(r"\b([A-Z&Ñ]{3,4}\d{6}[A-Z0-9]{3})\b", normalized, re.I)
    supplier_rfc = next((r.upper() for r in rfcs if r.upper() not in {"BAJ100903KC6", "EKU9003173C9"}), "PROV9909228A2")
    total_match = re.search(r"Total:?\s*\$?\s*([0-9,]+\.\d{2})", normalized, re.I)
    total = safe_float(total_match.group(1)) if total_match else 0.0
    currency = "USD" if any(word in normalized.upper() for word in ["USD", "DLLS", "DOLAR"]) else "MXN"
    rate_match = re.search(r"(?:Tipo de cambio|T\.C\.|TC):?\s*([0-9.]+)", normalized, re.I)
    exchange_rate = safe_float(rate_match.group(1), 1.0) if rate_match else 1.0
    supplier_name = "Proveedor importado desde PDF"

    item_area = normalized.split("Importe", 1)[1] if "Importe" in normalized else normalized
    item_match = re.search(
        r"\b([A-Z0-9][A-Z0-9\s/-]{2,}?)\s+([0-9]+(?:\.[0-9]+)?)\s+"
        r"(?:Pieza|PZA|UNIDAD|SERVICIO|SER)\s+(.+?)\s+002\s+IVA.+?Tasa:?\s*[0-9.]+\s+([0-9,]+\.\d{2})",
        item_area,
        re.I,
    )
    if item_match:
        item_code = re.sub(r"\s+", "", item_match.group(1).strip())
        items = [{
            "item_code": item_code,
            "qty": safe_float(item_match.group(2), 1.0),
            "description": item_match.group(3).strip()[:180],
            "unit_price": safe_float(item_match.group(4)),
        }]
    else:
        items = [{
            "item_code": "PENDIENTE",
            "qty": 1.0,
            "description": "Partida pendiente de captura/validacion desde PDF",
            "unit_price": total,
        }]

    return {
        "is_receipt": is_receipt,
        "doc_number": doc_number,
        "supplier_rfc": supplier_rfc,
        "supplier_name": supplier_name,
        "currency": currency,
        "exchange_rate": exchange_rate,
        "total": total,
        "items": items,
        "raw_text_preview": normalized[:1000],
    }


def parse_supplier_invoice_pdf(file_stream, filename):
    reader = PdfReader(file_stream)
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    normalized = re.sub(r"\s+", " ", text).strip()
    upper = normalized.upper()

    # OC detection with flexible patterns (no fixed location in supplier PDFs).
    oc_patterns = [
        r"(?:ORDEN\s*DE\s*COMPRA|O\.C\.|OC)\s*[:#\-]?\s*([A-Z]{2,6}\s*-?\s*\d{4,8})",
        r"\b((?:TIJ|MXL|MEX|CRP|CRPM|OC)\s*-?\s*\d{4,8})\b",
    ]
    detected_oc = ""
    for pattern in oc_patterns:
        m = re.search(pattern, upper, re.I)
        if m:
            detected_oc = re.sub(r"\s+", "", m.group(1).upper())
            detected_oc = detected_oc.replace("OC", "") if detected_oc.startswith("OC-OC") else detected_oc
            break

    # Invoice number
    invoice_number = ""
    inv_patterns = [
        r"(?:FACTURA|INVOICE)\s*(?:NO|NUM|#|NRO|NÚM)?\s*[:#\-]?\s*([A-Z0-9/\-]{4,40})",
        r"(?:FACTURA|INVOICE|FOLIO)\s*(?:NO|NUM|#|NRO|NÚM)?\s*[:#\-]?\s*([A-Z0-9\-]{4,30})",
    ]
    for pattern in inv_patterns:
        m = re.search(pattern, upper, re.I)
        if m:
            invoice_number = m.group(1).strip().replace("/", "-")
            break
    if not invoice_number or invoice_number.upper() in {"FISCAL", "FACTURA", "INVOICE"}:
        invoice_number = Path(filename).stem[:40]

    # Supplier RFC and name heuristics
    rfcs = [r.upper() for r in re.findall(r"\b([A-Z&Ñ]{3,4}\d{6}[A-Z0-9]{3})\b", upper, re.I)]
    rfcs_unique = []
    for r in rfcs:
        if r not in rfcs_unique:
            rfcs_unique.append(r)
    own_rfcs = {"BAJ100903KC6", "EKU9003173C9", "XAXX010101000", "XEXX010101000"}
    supplier_rfc = ""
    supplier_name = ""
    with db() as conn:
        known_supplier_rfcs = {
            normalize_rfc(row["supplier_rfc"])
            for row in conn.execute("SELECT DISTINCT supplier_rfc FROM invoices WHERE supplier_rfc IS NOT NULL AND supplier_rfc <> ''").fetchall()
            if is_real_rfc(row["supplier_rfc"])
        }
        if not known_supplier_rfcs:
            known_supplier_rfcs = {
                normalize_rfc(row["supplier_rfc"])
                for row in conn.execute("SELECT DISTINCT supplier_rfc FROM purchase_orders WHERE supplier_rfc IS NOT NULL AND supplier_rfc <> ''").fetchall()
                if is_real_rfc(row["supplier_rfc"])
            }

        # 1) Prefer RFCs already known as supplier RFCs in system.
        for r in rfcs_unique:
            if r in own_rfcs:
                continue
            if is_real_rfc(r) and r in known_supplier_rfcs:
                supplier_rfc = r
                break
        # 2) Otherwise pick first valid non-own RFC.
        if not supplier_rfc:
            for r in rfcs_unique:
                if r in own_rfcs:
                    continue
                if is_real_rfc(r):
                    supplier_rfc = r
                    break

        if supplier_rfc:
            inv = conn.execute(
                "SELECT supplier_name FROM invoices WHERE UPPER(REPLACE(supplier_rfc,' ',''))=? ORDER BY created_at DESC LIMIT 1",
                (supplier_rfc,),
            ).fetchone()
            if inv and inv["supplier_name"]:
                supplier_name = inv["supplier_name"] or ""
            if not supplier_name:
                po = conn.execute(
                    "SELECT supplier_name FROM purchase_orders WHERE UPPER(REPLACE(supplier_rfc,' ',''))=? ORDER BY created_at DESC LIMIT 1",
                    (supplier_rfc,),
                ).fetchone()
                if po:
                    supplier_name = po["supplier_name"] or ""

    # Optional textual fallback for supplier name in PDF.
    if not supplier_name:
        for pat in [
            r"(?:PROVEEDOR|EMISOR|RAZON\s+SOCIAL)\s*[:\-]\s*([A-Z0-9&Ñ.,\-\s]{6,90})",
        ]:
            m = re.search(pat, upper, re.I)
            if m:
                supplier_name = m.group(1).strip()
                break

    # Total and currency
    total = 0.0
    total_match = re.search(r"(?:TOTAL\s*(?:A\s*PAGAR)?|IMPORTE\s*TOTAL)\s*[:$]?\s*([0-9][0-9,]*\.\d{2})", upper, re.I)
    if total_match:
        total = safe_float(total_match.group(1), 0.0)
    currency = "USD" if any(token in upper for token in ["USD", "DOLAR", "DLLS"]) else "MXN"

    # Date
    invoice_date = ""
    date_match = re.search(r"\b(\d{2}/\d{2}/\d{4})\b", upper)
    if date_match:
        invoice_date = parse_date_ddmmyyyy(date_match.group(1))
    else:
        date_iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", upper)
        if date_iso:
            invoice_date = date_iso.group(1)

    return {
        "filename": Path(filename).name,
        "supplier_name": supplier_name,
        "supplier_rfc": supplier_rfc,
        "invoice_number": (invoice_number or Path(filename).stem[:40])[:40],
        "invoice_date": invoice_date,
        "currency": currency,
        "total": total,
        "detected_oc_number": detected_oc,
        "raw_text_preview": normalized[:1600],
    }


def save_supplier_invoice_pdf(parsed):
    with db() as conn:
        po_id = None
        oc = (parsed.get("detected_oc_number") or "").replace(" ", "")
        if oc:
            po = conn.execute(
                "SELECT id FROM purchase_orders WHERE REPLACE(UPPER(oc_number), ' ', '') = ? LIMIT 1",
                (oc.upper().replace("OC-", "").replace("OC", "") if oc.startswith("OC") else oc.upper(),),
            ).fetchone()
            if not po:
                po = conn.execute(
                    "SELECT id FROM purchase_orders WHERE REPLACE(UPPER(oc_number), ' ', '') = ? LIMIT 1",
                    (oc.upper(),),
                ).fetchone()
            if po:
                po_id = po["id"]
        supplier_name = parsed.get("supplier_name") or ""
        supplier_rfc = normalize_rfc(parsed.get("supplier_rfc") or "")
        if po_id and (not supplier_name or not is_real_rfc(supplier_rfc)):
            po_row = conn.execute(
                "SELECT supplier_name, supplier_rfc FROM purchase_orders WHERE id = ?",
                (po_id,),
            ).fetchone()
            if po_row:
                if not supplier_name:
                    supplier_name = po_row["supplier_name"] or supplier_name
                if not is_real_rfc(supplier_rfc) and po_row["supplier_rfc"]:
                    supplier_rfc = normalize_rfc(po_row["supplier_rfc"])

        entry_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO supplier_invoice_pdfs (
                id, filename, supplier_name, supplier_rfc, invoice_number, invoice_date, currency, total,
                detected_oc_number, matched_purchase_order_id, raw_text_preview, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry_id,
                parsed.get("filename") or "",
                supplier_name,
                supplier_rfc,
                parsed.get("invoice_number") or "",
                parsed.get("invoice_date") or "",
                parsed.get("currency") or "MXN",
                float(parsed.get("total") or 0.0),
                parsed.get("detected_oc_number") or "",
                po_id,
                parsed.get("raw_text_preview") or "",
                now(),
            ),
        )
    return {"id": entry_id, "matched_purchase_order_id": po_id, **parsed}


def save_parsed_document(parsed):
    with db() as conn:
        if parsed["is_receipt"]:
            po = conn.execute(
                "SELECT * FROM purchase_orders WHERE supplier_rfc = ? ORDER BY created_at DESC",
                (parsed["supplier_rfc"],),
            ).fetchone()
            receipt_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT OR REPLACE INTO receipts (
                    id, receipt_number, purchase_order_id, supplier_rfc, supplier_name,
                    status, source, received_at
                ) VALUES (?, ?, ?, ?, ?, 'COMPLETED', 'PDF', ?)
                """,
                (receipt_id, parsed["doc_number"], po["id"] if po else None, parsed["supplier_rfc"], parsed["supplier_name"], now()),
            )
            for item in parsed["items"]:
                conn.execute(
                    """
                    INSERT INTO receipt_items (
                        id, receipt_id, item_code, description, qty_received, unit_price
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (str(uuid.uuid4()), receipt_id, item["item_code"], item["description"], item["qty"], item["unit_price"]),
                )
        else:
            po_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT OR REPLACE INTO purchase_orders (
                    id, oc_number, supplier_rfc, supplier_name, currency, exchange_rate,
                    total_amount, status, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'APPROVED', 'PDF', ?)
                """,
                (po_id, parsed["doc_number"], parsed["supplier_rfc"], parsed["supplier_name"], parsed["currency"], parsed["exchange_rate"], parsed["total"], now()),
            )
            for item in parsed["items"]:
                conn.execute(
                    """
                    INSERT INTO purchase_order_items (
                        id, purchase_order_id, item_code, description, qty_ordered, unit_price
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (str(uuid.uuid4()), po_id, item["item_code"], item["description"], item["qty"], item["unit_price"]),
                )


def import_oc_report_csv(csv_bytes, filename):
    headers, normalized_map, rows = parse_csv_with_normalized_headers(csv_bytes)

    required_aliases = {
        "oc": ["OC", "Orden de compra", "OrdenDeCompra"],
        "codigo": ["Codigo", "Código", "Producto", "No. Parte", "No Parte"],
        "descripcion": ["Descripcion", "Descripción"],
        "cantidad": ["Cantidad"],
        "precio": ["Precio", "Costo", "Subtotal"],
        "total_original": ["Moneda original", "Moneda Original"],
        "total": ["Total"],
        "proveedor": ["Proveedor"],
        "rfc": ["RFC", "Rfc", "R.F.C.", "RFC Proveedor", "RFC proveedor"],
        "estatus": ["Estatus", "Estado"],
        "sucursal": ["Sucursal", "Almacen", "Almacén"],
        "creacion": ["Creacion", "Creación", "Fecha de Documento"],
        "vencimiento": ["Vencimiento"],
    }

    missing = []
    optional_fields = {"rfc"}
    for field, aliases in required_aliases.items():
        if field in optional_fields:
            continue
        if not any(normalize_header(alias) in normalized_map for alias in aliases):
            missing.append(field)
    if missing:
        raise ValueError(f"CSV de OC incompleto. Faltan columnas clave: {', '.join(missing)}")

    processed_rows = 0
    inserted_oc = 0
    updated_oc = 0
    inserted_items = 0
    updated_items = 0
    skipped_rows = 0

    with db() as conn:
        for row in rows:
            processed_rows += 1
            oc_number = (get_csv_value(row, normalized_map, required_aliases["oc"]) or "").strip()
            if not oc_number:
                skipped_rows += 1
                continue

            supplier_name = (get_csv_value(row, normalized_map, required_aliases["proveedor"]) or "").strip() or "Proveedor sin nombre"
            status = (get_csv_value(row, normalized_map, required_aliases["estatus"]) or "").strip() or "PENDIENTE"
            branch = (get_csv_value(row, normalized_map, required_aliases["sucursal"]) or "").strip()
            source = f"BIND_CSV:{branch}" if branch else "BIND_CSV"
            total_original_amount = safe_float(get_csv_value(row, normalized_map, required_aliases["total_original"]), 0.0)
            total_amount_csv = safe_float(get_csv_value(row, normalized_map, required_aliases["total"]), 0.0)
            total_amount = total_original_amount if total_original_amount > 0 else total_amount_csv
            created = parse_date_ddmmyyyy(get_csv_value(row, normalized_map, required_aliases["creacion"]))
            due = parse_date_ddmmyyyy(get_csv_value(row, normalized_map, required_aliases["vencimiento"]))
            created_at = created or now()[:10]
            supplier_ref = (get_csv_value(row, normalized_map, ["NoProveedor", "No Proveedor", "Proveedor ID"]) or "").strip()
            supplier_rfc_raw = (get_csv_value(row, normalized_map, required_aliases["rfc"]) or "").strip()
            inferred_rfc = infer_supplier_rfc(conn, supplier_name, supplier_rfc_raw)
            # BIND report usually has no RFC. Keep deterministic key only when RFC cannot be inferred.
            supplier_rfc = inferred_rfc if inferred_rfc else (f"BINDPROV-{supplier_ref}" if supplier_ref else f"BINDPROV-{supplier_name.upper()[:30]}")

            existing_po = conn.execute("SELECT * FROM purchase_orders WHERE oc_number = ?", (oc_number,)).fetchone()
            if existing_po:
                conn.execute(
                    """
                    UPDATE purchase_orders
                    SET supplier_name = ?, supplier_rfc = ?, currency = ?, exchange_rate = ?,
                        total_amount = ?, status = ?, source = ?
                    WHERE id = ?
                    """,
                    (supplier_name, supplier_rfc, "MXN", 1.0, total_amount, status, source, existing_po["id"]),
                )
                po_id = existing_po["id"]
                updated_oc += 1
            else:
                po_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO purchase_orders (
                        id, oc_number, supplier_rfc, supplier_name, currency, exchange_rate,
                        total_amount, status, source, created_at
                    ) VALUES (?, ?, ?, ?, 'MXN', 1.0, ?, ?, ?, ?)
                    """,
                    (po_id, oc_number, supplier_rfc, supplier_name, total_amount, status, source, created_at),
                )
                inserted_oc += 1

            code = (get_csv_value(row, normalized_map, required_aliases["codigo"]) or "").strip() or "SIN-CODIGO"
            description = (get_csv_value(row, normalized_map, required_aliases["descripcion"]) or "").strip() or "Sin descripcion"
            qty_ordered = safe_float(get_csv_value(row, normalized_map, required_aliases["cantidad"]), 0.0)
            unit_price = safe_float(get_csv_value(row, normalized_map, required_aliases["precio"]), 0.0)

            existing_item = conn.execute(
                """
                SELECT * FROM purchase_order_items
                WHERE purchase_order_id = ? AND item_code = ? AND description = ?
                """,
                (po_id, code, description),
            ).fetchone()
            if existing_item:
                conn.execute(
                    """
                    UPDATE purchase_order_items
                    SET qty_ordered = ?, unit_price = ?
                    WHERE id = ?
                    """,
                    (qty_ordered, unit_price, existing_item["id"]),
                )
                updated_items += 1
            else:
                conn.execute(
                    """
                    INSERT INTO purchase_order_items (
                        id, purchase_order_id, item_code, description, qty_ordered, unit_price
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (str(uuid.uuid4()), po_id, code, description, qty_ordered, unit_price),
                )
                inserted_items += 1

            if due:
                conn.execute(
                    """
                    INSERT INTO audit_logs (id, user, action, document, changes, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid.uuid4()),
                        "sistema",
                        "OC_CSV_ROW",
                        oc_number,
                        f"Actualizacion desde CSV BIND. Vencimiento: {due}",
                        now(),
                    ),
                )

    return {
        "processed_rows": processed_rows,
        "skipped_rows": skipped_rows,
        "inserted_oc": inserted_oc,
        "updated_oc": updated_oc,
        "inserted_items": inserted_items,
        "updated_items": updated_items,
        "file": Path(filename).name,
    }


def import_receipts_report_csv(csv_bytes, filename):
    headers, normalized_map, rows = parse_csv_with_normalized_headers(csv_bytes)
    required_aliases = {
        "proveedor": ["Proveedor"],
        "rfc": ["RFC", "Rfc", "R.F.C.", "RFC Proveedor", "RFC proveedor"],
        "uuid": ["Folio Fiscal", "UUID", "Uuid"],
        "pendiente": ["Pendiente"],
        "total_original": ["Moneda original", "Moneda Original"],
    }
    missing = []
    optional_fields = {"rfc"}
    for field, aliases in required_aliases.items():
        if field in optional_fields:
            continue
        if not any(normalize_header(alias) in normalized_map for alias in aliases):
            missing.append(field)
    if missing:
        raise ValueError(f"CSV de recepciones incompleto. Faltan columnas clave: {', '.join(missing)}")

    processed_rows = 0
    skipped_rows = 0
    inserted_receipts = 0
    updated_receipts = 0
    inserted_items = 0
    updated_items = 0

    with db() as conn:
        for row in rows:
            processed_rows += 1

            supplier_name = (get_csv_value(row, normalized_map, required_aliases["proveedor"]) or "").strip()
            supplier_rfc_raw = (get_csv_value(row, normalized_map, required_aliases["rfc"]) or "").strip()
            invoice_uuid = (get_csv_value(row, normalized_map, required_aliases["uuid"]) or "").strip().lower()
            pending_amount = safe_float(get_csv_value(row, normalized_map, required_aliases["pendiente"]), 0.0)
            total_original = safe_float(get_csv_value(row, normalized_map, required_aliases["total_original"]), 0.0)
            receipt_number = (get_csv_value(row, normalized_map, ["No.", "No", "Recepcion", "Recepción"]) or "").strip()
            oc_number = (get_csv_value(row, normalized_map, ["OrdenDeCompra", "Orden de compra", "OC"]) or "").strip()
            received_at = parse_date_ddmmyyyy((get_csv_value(row, normalized_map, ["Recepcion", "Recepción"]) or "").split(" ")[0])
            currency = (get_csv_value(row, normalized_map, ["Moneda"]) or "MXN").strip().upper() or "MXN"
            product_code = (get_csv_value(row, normalized_map, ["Producto", "Codigo", "Código"]) or "").strip()
            product_desc = (get_csv_value(row, normalized_map, ["Producto", "Descripcion", "Descripción"]) or "").strip()
            qty_received = safe_float(get_csv_value(row, normalized_map, ["Cantidad"]), 1.0) or 1.0
            unit_price = safe_float(get_csv_value(row, normalized_map, ["Costo"]), 0.0)
            if unit_price <= 0:
                subtotal = safe_float(get_csv_value(row, normalized_map, ["Subtotal"]), 0.0)
                if subtotal > 0 and qty_received > 0:
                    unit_price = subtotal / qty_received
            if unit_price <= 0:
                unit_price = total_original if total_original > 0 else pending_amount

            if not supplier_name:
                skipped_rows += 1
                continue

            if not invoice_uuid:
                # Keep row for reception traceability even without UUID, using receipt number or synthetic key.
                invoice_uuid = "SIN-UUID"

            if not receipt_number:
                receipt_number = f"REC-CSV-{invoice_uuid[:12]}-{processed_rows}"
            receipt_number = re.sub(r"\s+", "", receipt_number.upper())

            supplier_rfc = infer_supplier_rfc(conn, supplier_name, supplier_rfc_raw)
            po_id = None
            if oc_number:
                oc_clean = re.sub(r"\s+", "", oc_number.upper())
                po = conn.execute("SELECT id FROM purchase_orders WHERE REPLACE(UPPER(oc_number), ' ', '') = ?", (oc_clean,)).fetchone()
                if po:
                    po_id = po["id"]
                    po_row = conn.execute("SELECT supplier_rfc, supplier_name FROM purchase_orders WHERE id = ?", (po_id,)).fetchone()
                    if po_row:
                        if is_real_rfc(po_row["supplier_rfc"]):
                            supplier_rfc = normalize_rfc(po_row["supplier_rfc"])
                        if not supplier_name:
                            supplier_name = po_row["supplier_name"] or supplier_name

            if invoice_uuid and invoice_uuid != "SIN-UUID":
                inv = conn.execute("SELECT supplier_rfc, supplier_name FROM invoices WHERE uuid = ?", (invoice_uuid,)).fetchone()
                if inv:
                    if is_real_rfc(inv["supplier_rfc"]):
                        supplier_rfc = normalize_rfc(inv["supplier_rfc"])
                    if not supplier_name:
                        supplier_name = inv["supplier_name"] or supplier_name

            if not supplier_rfc:
                supplier_rfc = f"CSVRECPROV-{supplier_name.upper()[:30]}"

            existing_receipt = conn.execute("SELECT * FROM receipts WHERE receipt_number = ?", (receipt_number,)).fetchone()
            if existing_receipt:
                conn.execute(
                    """
                    UPDATE receipts
                    SET purchase_order_id = COALESCE(?, purchase_order_id),
                        supplier_rfc = ?, supplier_name = ?, status = 'COMPLETED', source = 'CSV_RECEPCIONES',
                        received_at = ?
                    WHERE id = ?
                    """,
                    (po_id, supplier_rfc, supplier_name, received_at or now()[:10], existing_receipt["id"]),
                )
                receipt_id = existing_receipt["id"]
                updated_receipts += 1
            else:
                receipt_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO receipts (
                        id, receipt_number, purchase_order_id, supplier_rfc, supplier_name, status, source, received_at
                    ) VALUES (?, ?, ?, ?, ?, 'COMPLETED', 'CSV_RECEPCIONES', ?)
                    """,
                    (receipt_id, receipt_number, po_id, supplier_rfc, supplier_name, received_at or now()[:10]),
                )
                inserted_receipts += 1

            item_code = product_code or f"UUID-{invoice_uuid[:12].upper()}"
            item_desc = product_desc or f"Recepcion CSV UUID {invoice_uuid.upper()} | Pendiente {pending_amount:.2f} | Moneda original {total_original:.2f} {currency}"

            existing_item = conn.execute(
                """
                SELECT id FROM receipt_items
                WHERE receipt_id = ? AND item_code = ? AND description = ?
                """,
                (receipt_id, item_code, item_desc),
            ).fetchone()
            if existing_item:
                conn.execute(
                    """
                    UPDATE receipt_items
                    SET qty_received = ?, unit_price = ?
                    WHERE id = ?
                    """,
                    (qty_received, unit_price, existing_item["id"]),
                )
                updated_items += 1
            else:
                conn.execute(
                    """
                    INSERT INTO receipt_items (
                        id, receipt_id, item_code, description, qty_received, unit_price
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (str(uuid.uuid4()), receipt_id, item_code, item_desc, qty_received, unit_price),
                )
                inserted_items += 1

            conn.execute(
                """
                INSERT INTO audit_logs (id, user, action, document, changes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    "sistema",
                    "RECEIPT_CSV_ROW",
                    receipt_number,
                    f"Proveedor: {supplier_name}; UUID: {invoice_uuid}; Pendiente: {pending_amount}; TotalOriginal: {total_original}",
                    now(),
                ),
            )

    return {
        "processed_rows": processed_rows,
        "skipped_rows": skipped_rows,
        "inserted_receipts": inserted_receipts,
        "updated_receipts": updated_receipts,
        "inserted_items": inserted_items,
        "updated_items": updated_items,
        "file": Path(filename).name,
    }


def process_import_file(filename, file_bytes):
    ext = Path(filename).suffix.lower()
    if ext == ".xml":
        parsed = save_invoice(file_bytes, Path(filename).name)
        return {"type": "xml", "ok": True, "name": Path(filename).name, "id": parsed["uuid"]}
    if ext == ".pdf":
        # Auto-route PDF: if it looks like supplier invoice, store in supplier invoice bucket.
        supplier_candidate = parse_supplier_invoice_pdf(io.BytesIO(file_bytes), Path(filename).name)
        preview_upper = (supplier_candidate.get("raw_text_preview") or "").upper()
        looks_like_supplier_invoice = (
            ("FACTURA" in preview_upper or "CFDI" in preview_upper or "FOLIO FISCAL" in preview_upper)
            and (is_real_rfc(supplier_candidate.get("supplier_rfc")) or bool(supplier_candidate.get("invoice_number")))
            and float(supplier_candidate.get("total") or 0.0) > 0
        )
        if looks_like_supplier_invoice:
            saved = save_supplier_invoice_pdf(supplier_candidate)
            return {"type": "supplier_invoice_pdf", "ok": True, "name": Path(filename).name, "id": saved["id"], "entry": saved}

        parsed_doc = parse_bind_pdf(io.BytesIO(file_bytes))
        save_parsed_document(parsed_doc)
        return {"type": "pdf", "ok": True, "name": Path(filename).name, "id": parsed_doc["doc_number"], "is_receipt": parsed_doc["is_receipt"]}
    if ext == ".csv":
        _, normalized_map, _ = parse_csv_with_normalized_headers(file_bytes)
        headers = set(normalized_map.keys())
        is_receipts_csv = normalize_header("Folio Fiscal") in headers and normalize_header("Moneda original") in headers
        if is_receipts_csv:
            summary = import_receipts_report_csv(file_bytes, filename)
            return {"type": "receipt_csv", "ok": True, "name": Path(filename).name, "summary": summary}
        summary = import_oc_report_csv(file_bytes, filename)
        return {"type": "oc_csv", "ok": True, "name": Path(filename).name, "summary": summary}
    return {"type": "unsupported", "ok": False, "name": Path(filename).name, "error": f"Extension no soportada: {ext or 'sin extension'}"}


def process_zip_file(filename, file_bytes):
    imported = []
    errors = []
    with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
        for item in zf.infolist():
            if item.is_dir():
                continue
            inner_name = item.filename
            if inner_name.startswith("__MACOSX/") or inner_name.endswith("/.DS_Store"):
                continue
            inner_bytes = zf.read(item)
            result = process_import_file(inner_name, inner_bytes)
            if result["ok"]:
                imported.append(result)
            else:
                errors.append(result)
    return imported, errors


def parse_bool_flag(value):
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "si", "on"}


@app.route("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/health")
def health():
    return jsonify({"ok": True, "app": "cuentas-por-pagar", "db": str(DB_PATH)})


@app.route("/api/upload-xml", methods=["POST"])
@require_api_key
def upload_xml():
    file = request.files.get("xml_file")
    if not file or not file.filename.lower().endswith(".xml"):
        return jsonify({"error": "Carga un archivo XML valido"}), 400
    parsed = save_invoice(file.read(), file.filename)
    return jsonify({"ok": True, "invoice": parsed})


@app.route("/api/upload-xml-batch", methods=["POST"])
@require_api_key
def upload_xml_batch():
    files = request.files.getlist("xml_files")
    saved = []
    for file in files:
        if file.filename.lower().endswith(".xml"):
            saved.append(save_invoice(file.read(), file.filename))
    return jsonify({"ok": True, "total": len(saved), "invoices": saved})


@app.route("/api/upload-document-pdf", methods=["POST"])
@require_api_key
def upload_document_pdf():
    file = request.files.get("pdf_file")
    if not file or not file.filename.lower().endswith(".pdf"):
        return jsonify({"error": "Carga un archivo PDF valido"}), 400
    parsed = parse_bind_pdf(io.BytesIO(file.read()))
    save_parsed_document(parsed)

    run_global_reconciliation()
    return jsonify({"ok": True, "document": parsed})


@app.route("/api/import-supplier-invoice-pdf", methods=["POST"])
@require_api_key
def import_supplier_invoice_pdf():
    files = request.files.getlist("supplier_invoice_files")
    force_reimport = parse_bool_flag(request.form.get("force_reimport"))
    if not files:
        return jsonify({"error": "No se recibieron PDFs de factura proveedor"}), 400

    imported = []
    errors = []

    def import_pdf_bytes(inner_name, payload):
        parsed = parse_supplier_invoice_pdf(io.BytesIO(payload), inner_name)
        saved = save_supplier_invoice_pdf(parsed)
        imported.append({"type": "supplier_invoice_pdf", "ok": True, "name": Path(inner_name).name, "entry": saved})

    for file in files:
        if not file or not file.filename:
            continue
        filename = file.filename
        payload = file.read()
        ext = Path(filename).suffix.lower()
        file_hash = hashlib.sha256(payload).hexdigest()
        try:
            with db() as conn:
                already = conn.execute("SELECT id FROM import_history WHERE file_sha256 = ?", (file_hash,)).fetchone()
            if already and not force_reimport:
                imported.append({"type": "duplicate_skip", "ok": True, "name": Path(filename).name, "id": "SKIP", "message": "Archivo ya procesado anteriormente."})
                continue

            if ext == ".zip":
                with zipfile.ZipFile(io.BytesIO(payload)) as zf:
                    zip_ok = 0
                    zip_err = 0
                    for item in zf.infolist():
                        if item.is_dir():
                            continue
                        inner_name = item.filename
                        if inner_name.startswith("__MACOSX/") or inner_name.endswith("/.DS_Store"):
                            continue
                        if Path(inner_name).suffix.lower() != ".pdf":
                            zip_err += 1
                            errors.append({"type": "unsupported", "ok": False, "name": Path(inner_name).name, "error": "Solo se aceptan PDF para esta opcion"})
                            continue
                        inner_bytes = zf.read(item)
                        import_pdf_bytes(inner_name, inner_bytes)
                        zip_ok += 1
                with db() as conn:
                    conn.execute(
                        """
                        INSERT INTO import_history (id, import_type, file_name, file_sha256, summary_json, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(uuid.uuid4()),
                            "supplier_invoice_pdf_zip_force" if force_reimport else "supplier_invoice_pdf_zip",
                            Path(filename).name,
                            file_hash,
                            json.dumps({"imported": zip_ok, "errors": zip_err}, ensure_ascii=False),
                            now(),
                        ),
                    )
            elif ext == ".pdf":
                import_pdf_bytes(filename, payload)
                with db() as conn:
                    conn.execute(
                        """
                        INSERT INTO import_history (id, import_type, file_name, file_sha256, summary_json, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(uuid.uuid4()),
                            "supplier_invoice_pdf_force" if force_reimport else "supplier_invoice_pdf",
                            Path(filename).name,
                            file_hash,
                            json.dumps(imported[-1], ensure_ascii=False),
                            now(),
                        ),
                    )
            else:
                errors.append({"type": "unsupported", "ok": False, "name": Path(filename).name, "error": "Solo se aceptan PDF o ZIP"})
        except Exception as exc:
            errors.append({"type": "error", "ok": False, "name": Path(filename).name, "error": str(exc)})

    run_global_reconciliation()
    return jsonify(
        {
            "ok": True,
            "summary": {"total_received": len(files), "imported": len(imported), "failed": len(errors)},
            "imported": imported,
            "errors": errors,
        }
    )


@app.route("/api/import-batch", methods=["POST"])
@require_api_key
def import_batch():
    files = request.files.getlist("import_files")
    force_reimport = parse_bool_flag(request.form.get("force_reimport"))
    if not files:
        return jsonify({"error": "No se recibieron archivos para importar"}), 400

    imported = []
    errors = []
    for file in files:
        if not file or not file.filename:
            continue
        filename = file.filename
        payload = file.read()
        file_hash = hashlib.sha256(payload).hexdigest()
        ext = Path(filename).suffix.lower()
        try:
            with db() as conn:
                already = conn.execute("SELECT id FROM import_history WHERE file_sha256 = ?", (file_hash,)).fetchone()
            if already and not force_reimport:
                imported.append({"type": "duplicate_skip", "ok": True, "name": Path(filename).name, "id": "SKIP", "message": "Archivo ya procesado anteriormente, se omite para evitar duplicados."})
                continue

            if ext == ".zip":
                zip_imported, zip_errors = process_zip_file(filename, payload)
                imported.extend(zip_imported)
                errors.extend(zip_errors)
                with db() as conn:
                    conn.execute(
                        """
                        INSERT INTO import_history (id, import_type, file_name, file_sha256, summary_json, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(uuid.uuid4()),
                            "zip_batch_force" if force_reimport else "zip_batch",
                            Path(filename).name,
                            file_hash,
                            json.dumps({"imported": len(zip_imported), "errors": len(zip_errors)}, ensure_ascii=False),
                            now(),
                        ),
                    )
            else:
                result = process_import_file(filename, payload)
                if result["ok"]:
                    imported.append(result)
                    with db() as conn:
                        conn.execute(
                            """
                            INSERT INTO import_history (id, import_type, file_name, file_sha256, summary_json, created_at)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                str(uuid.uuid4()),
                                f"{result.get('type', 'file')}_force" if force_reimport else result.get("type", "file"),
                                Path(filename).name,
                                file_hash,
                                json.dumps(result, ensure_ascii=False),
                                now(),
                            ),
                        )
                else:
                    errors.append(result)
        except Exception as exc:
            errors.append({"type": "error", "ok": False, "name": Path(filename).name, "error": str(exc)})

    run_global_reconciliation()
    return jsonify({
        "ok": True,
        "summary": {
            "total_received": len(files),
            "imported": len(imported),
            "failed": len(errors),
        },
        "imported": imported,
        "errors": errors,
    })


def run_global_reconciliation():
    with db() as conn:
        uuids = [row["uuid"] for row in conn.execute("SELECT uuid FROM invoices")]
    for invoice_uuid in uuids:
        reconcile_invoice(invoice_uuid)


def build_po_document(po_id):
    with db() as conn:
        po = conn.execute("SELECT * FROM purchase_orders WHERE id = ?", (po_id,)).fetchone()
        if not po:
            return None
        items = conn.execute(
            """
            SELECT item_code, description, qty_ordered, unit_price
            FROM purchase_order_items
            WHERE purchase_order_id = ?
            ORDER BY description
            """,
            (po_id,),
        ).fetchall()
    item_rows = []
    for row in items:
        qty = float(row["qty_ordered"] or 0.0)
        price = float(row["unit_price"] or 0.0)
        item_rows.append({
            "item_code": row["item_code"] or "",
            "description": row["description"] or "",
            "qty": qty,
            "unit_price": price,
            "amount": qty * price,
        })
    return {
        "kind": "po",
        "id": po["id"],
        "number": po["oc_number"] or "",
        "supplier_name": po["supplier_name"] or "",
        "supplier_rfc": po["supplier_rfc"] or "",
        "date": po["created_at"] or "",
        "currency": po["currency"] or "MXN",
        "status": po["status"] or "",
        "total": float(po["total_amount"] or 0.0),
        "items": item_rows,
        "source": po["source"] or "",
    }


def build_receipt_document(receipt_id):
    with db() as conn:
        receipt = conn.execute(
            """
            SELECT rc.*, po.oc_number
            FROM receipts rc
            LEFT JOIN purchase_orders po ON po.id = rc.purchase_order_id
            WHERE rc.id = ?
            """,
            (receipt_id,),
        ).fetchone()
        if not receipt:
            return None
        items = conn.execute(
            """
            SELECT item_code, description, qty_received, unit_price
            FROM receipt_items
            WHERE receipt_id = ?
            ORDER BY description
            """,
            (receipt_id,),
        ).fetchall()
    item_rows = []
    total = 0.0
    for row in items:
        qty = float(row["qty_received"] or 0.0)
        price = float(row["unit_price"] or 0.0)
        amount = qty * price
        total += amount
        item_rows.append({
            "item_code": row["item_code"] or "",
            "description": row["description"] or "",
            "qty": qty,
            "unit_price": price,
            "amount": amount,
        })
    return {
        "kind": "receipt",
        "id": receipt["id"],
        "number": receipt["receipt_number"] or "",
        "supplier_name": receipt["supplier_name"] or "",
        "supplier_rfc": receipt["supplier_rfc"] or "",
        "date": receipt["received_at"] or "",
        "currency": "MXN",
        "status": receipt["status"] or "",
        "oc_number": receipt["oc_number"] or "",
        "total": total,
        "items": item_rows,
        "source": receipt["source"] or "",
    }


CFDI_PAYMENT_FORMS = {
    "01": "Efectivo",
    "02": "Cheque nominativo",
    "03": "Transferencia electrónica",
    "04": "Tarjeta de crédito",
    "28": "Tarjeta de débito",
    "99": "Por definir",
}

CFDI_PAYMENT_METHODS = {
    "PUE": "Pago en una sola exhibición",
    "PPD": "Pago en parcialidades o diferido",
}

CFDI_TYPES = {
    "I": "Ingreso",
    "E": "Egreso",
    "T": "Traslado",
    "N": "Nómina",
    "P": "Pago",
}

CFDI_REGIMEN = {
    "601": "General de Ley Personas Morales",
}

CFDI_USO = {
    "G01": "Adquisición de mercancías",
}

CFDI_IMPUESTO = {
    "001": "ISR",
    "002": "IVA",
    "003": "IEPS",
}

CFDI_MONEDA = {
    "MXN": "Peso Mexicano",
    "USD": "Dólar Americano",
    "EUR": "Euro",
}


def cfdi_label(code, mapping):
    code_text = str(code or "").strip()
    if not code_text:
        return "-"
    return f"{code_text} — {mapping.get(code_text, code_text)}"


def _invoice_total_words(amount, currency):
    units = {
        0: "cero", 1: "uno", 2: "dos", 3: "tres", 4: "cuatro", 5: "cinco",
        6: "seis", 7: "siete", 8: "ocho", 9: "nueve", 10: "diez", 11: "once",
        12: "doce", 13: "trece", 14: "catorce", 15: "quince", 16: "dieciséis",
        17: "diecisiete", 18: "dieciocho", 19: "diecinueve", 20: "veinte",
        21: "veintiuno", 22: "veintidós", 23: "veintitrés", 24: "veinticuatro",
        25: "veinticinco", 26: "veintiséis", 27: "veintisiete", 28: "veintiocho", 29: "veintinueve",
    }
    tens = {
        30: "treinta", 40: "cuarenta", 50: "cincuenta",
        60: "sesenta", 70: "setenta", 80: "ochenta", 90: "noventa",
    }
    hundreds = {
        100: "cien", 200: "doscientos", 300: "trescientos", 400: "cuatrocientos",
        500: "quinientos", 600: "seiscientos", 700: "setecientos",
        800: "ochocientos", 900: "novecientos",
    }

    def to_words(n):
        n = int(n)
        if n < 30:
            return units[n]
        if n < 100:
            base = (n // 10) * 10
            rem = n % 10
            return tens[base] if rem == 0 else f"{tens[base]} y {to_words(rem)}"
        if n == 100:
            return "cien"
        if n < 200:
            return f"ciento {to_words(n - 100)}"
        if n < 1000:
            base = (n // 100) * 100
            rem = n % 100
            return hundreds[base] if rem == 0 else f"{hundreds[base]} {to_words(rem)}"
        if n < 2000:
            rem = n % 1000
            return "mil" if rem == 0 else f"mil {to_words(rem)}"
        if n < 1000000:
            thousands = n // 1000
            rem = n % 1000
            prefix = f"{to_words(thousands)} mil"
            return prefix if rem == 0 else f"{prefix} {to_words(rem)}"
        return str(n)

    total = float(amount or 0.0)
    integer = int(total)
    cents = int(round((total - integer) * 100))
    currency_text = (currency or "MXN").upper()
    if currency_text == "MXN":
        return f"{to_words(integer).upper()} PESOS {cents:02d}/100 M.N."
    if currency_text == "USD":
        return f"{to_words(integer).upper()} DÓLARES {cents:02d}/100 USD"
    return f"{to_words(integer).upper()} {cents:02d}/100 {currency_text}"


def _cfdi_qr_url(payload):
    total = float(payload.get("total") or 0.0)
    sello = str(payload.get("sello_emisor") or "")
    fe = sello[-8:] if len(sello) >= 8 else sello
    tt = f"{total:.6f}"
    return (
        "https://verificacfdi.facturaelectronica.sat.gob.mx/default.aspx"
        f"?id={payload.get('uuid') or ''}"
        f"&re={payload.get('supplier_rfc') or ''}"
        f"&rr={payload.get('receiver_rfc') or ''}"
        f"&tt={tt}"
        f"&fe={fe}"
    )


def build_invoice_document(invoice_uuid):
    with db() as conn:
        invoice = conn.execute("SELECT * FROM invoices WHERE uuid = ?", (invoice_uuid,)).fetchone()
        if not invoice:
            return None
        items = conn.execute(
            """
            SELECT item_code, description, qty, unit_price, amount
            FROM invoice_items
            WHERE invoice_uuid = ?
            ORDER BY description
            """,
            (invoice_uuid,),
        ).fetchall()
    xml_content = invoice["xml_content"] or ""
    ns = {"cfdi": "http://www.sat.gob.mx/cfd/4", "tfd": "http://www.sat.gob.mx/TimbreFiscalDigital"}
    comprobante = emisor = receptor = timbre = impuestos = None
    conceptos_xml = []
    if xml_content:
        try:
            comprobante = ET.fromstring(xml_content)
            emisor = comprobante.find("cfdi:Emisor", ns)
            receptor = comprobante.find("cfdi:Receptor", ns)
            timbre = comprobante.find("cfdi:Complemento/tfd:TimbreFiscalDigital", ns)
            impuestos = comprobante.find("cfdi:Impuestos", ns)
            conceptos_xml = comprobante.findall("cfdi:Conceptos/cfdi:Concepto", ns)
        except ET.ParseError:
            comprobante = None
    item_rows = []
    for idx, row in enumerate(items):
        concept_xml = conceptos_xml[idx] if idx < len(conceptos_xml) else None
        taxes = []
        if concept_xml is not None:
            for traslado in concept_xml.findall("cfdi:Impuestos/cfdi:Traslados/cfdi:Traslado", ns):
                taxes.append({
                    "type": "Traslado",
                    "tax": cfdi_label(traslado.attrib.get("Impuesto"), CFDI_IMPUESTO),
                    "factor_type": traslado.attrib.get("TipoFactor") or "-",
                    "rate": f"{float(traslado.attrib.get('TasaOCuota') or 0.0) * 100:.2f}%",
                    "base": float(traslado.attrib.get("Base") or 0.0),
                    "amount": float(traslado.attrib.get("Importe") or 0.0),
                })
        item_rows.append({
            "index": idx + 1,
            "item_code": row["item_code"] or (concept_xml.attrib.get("ClaveProdServ") if concept_xml is not None else ""),
            "unit_code": concept_xml.attrib.get("ClaveUnidad", "") if concept_xml is not None else "",
            "unit": concept_xml.attrib.get("Unidad", "") if concept_xml is not None else "",
            "description": row["description"] or (concept_xml.attrib.get("Descripcion") if concept_xml is not None else ""),
            "qty": float(row["qty"] or (concept_xml.attrib.get("Cantidad") if concept_xml is not None else 0.0) or 0.0),
            "unit_price": float(row["unit_price"] or (concept_xml.attrib.get("ValorUnitario") if concept_xml is not None else 0.0) or 0.0),
            "amount": float(row["amount"] or (concept_xml.attrib.get("Importe") if concept_xml is not None else 0.0) or 0.0),
            "taxes": taxes,
        })
    tax_breakdown = []
    if impuestos is not None:
        for traslado in impuestos.findall("cfdi:Traslados/cfdi:Traslado", ns):
            tax_breakdown.append({
                "type": "Traslado",
                "tax": cfdi_label(traslado.attrib.get("Impuesto"), CFDI_IMPUESTO),
                "factor_type": traslado.attrib.get("TipoFactor") or "-",
                "rate": f"{float(traslado.attrib.get('TasaOCuota') or 0.0) * 100:.2f}%",
                "base": float(traslado.attrib.get("Base") or 0.0),
                "amount": float(traslado.attrib.get("Importe") or 0.0),
            })
    serie = comprobante.attrib.get("Serie", "") if comprobante is not None else ""
    folio = comprobante.attrib.get("Folio", "") if comprobante is not None else ""
    number = invoice["folio"] or f"{serie}-{folio}".strip("-") or invoice["uuid"]
    subtotal = float((comprobante.attrib.get("SubTotal") if comprobante is not None else 0.0) or 0.0)
    total = float(invoice["total"] or 0.0)
    invoice_type_code = comprobante.attrib.get("TipoDeComprobante", "") if comprobante is not None else ""
    payment_method_code = comprobante.attrib.get("MetodoPago") if comprobante is not None else ""
    payment_form_code = comprobante.attrib.get("FormaPago") if comprobante is not None else ""
    currency_code = (invoice["currency"] or "MXN").upper()
    certifier_rfc = timbre.attrib.get("RfcProvCertif", "") if timbre is not None else ""
    timbrado_date = timbre.attrib.get("FechaTimbrado", "") if timbre is not None else ""
    sello_emisor = comprobante.attrib.get("Sello", "") if comprobante is not None else ""
    sello_sat = timbre.attrib.get("SelloSAT", "") if timbre is not None else ""
    tax_rate = next((item["rate"] for item in tax_breakdown if item.get("rate")), "0.00%")
    cadena_tfd = (
        f"||1.1|{invoice['uuid']}|{timbrado_date}|{certifier_rfc}|{sello_emisor}|{timbre.attrib.get('NoCertificadoSAT', '') if timbre is not None else ''}||"
        if timbre is not None
        else ""
    )
    return {
        "kind": "invoice",
        "id": invoice["uuid"],
        "number": number,
        "series": serie,
        "folio": folio,
        "supplier_name": invoice["supplier_name"] or "",
        "supplier_rfc": invoice["supplier_rfc"] or "",
        "date": invoice["issued_at"] or "",
        "currency": invoice["currency"] or "MXN",
        "status": "FACTURA",
        "subtotal": subtotal,
        "total": total,
        "uuid": invoice["uuid"],
        "items": item_rows,
        "source": invoice["filename"] or "",
        "receiver_name": invoice["receiver_name"] or (receptor.attrib.get("Nombre") if receptor is not None else ""),
        "receiver_rfc": invoice["receiver_rfc"] or (receptor.attrib.get("Rfc") if receptor is not None else ""),
        "payment_method": cfdi_label(payment_method_code, CFDI_PAYMENT_METHODS),
        "payment_method_code": payment_method_code or "",
        "payment_form": cfdi_label(payment_form_code, CFDI_PAYMENT_FORMS),
        "payment_form_code": payment_form_code or "",
        "invoice_type": CFDI_TYPES.get(invoice_type_code, "Factura"),
        "invoice_type_code": invoice_type_code,
        "issuer_regimen": cfdi_label(emisor.attrib.get("RegimenFiscal") if emisor is not None else "", CFDI_REGIMEN),
        "receiver_regimen": cfdi_label(receptor.attrib.get("RegimenFiscalReceptor") if receptor is not None else "", CFDI_REGIMEN),
        "receiver_zip": receptor.attrib.get("DomicilioFiscalReceptor", "") if receptor is not None else "",
        "cfdi_use": cfdi_label(receptor.attrib.get("UsoCFDI") if receptor is not None else "", CFDI_USO),
        "place_of_issue": comprobante.attrib.get("LugarExpedicion", "") if comprobante is not None else "",
        "no_certificado": comprobante.attrib.get("NoCertificado", "") if comprobante is not None else "",
        "no_certificado_sat": timbre.attrib.get("NoCertificadoSAT", "") if timbre is not None else "",
        "timbrado_date": timbrado_date,
        "certifier_rfc": certifier_rfc,
        "sello_emisor": sello_emisor,
        "sello_sat": sello_sat,
        "cadena_tfd": cadena_tfd,
        "qr_url": _cfdi_qr_url({
            "uuid": invoice["uuid"],
            "supplier_rfc": invoice["supplier_rfc"] or "",
            "receiver_rfc": invoice["receiver_rfc"] or (receptor.attrib.get("Rfc") if receptor is not None else ""),
            "total": total,
            "sello_emisor": sello_emisor,
        }),
        "currency_label": CFDI_MONEDA.get(currency_code, currency_code),
        "tax_breakdown": tax_breakdown,
        "iva_total": sum(item["amount"] for item in tax_breakdown if "IVA" in item["tax"]),
        "tax_rate": tax_rate,
        "total_words": _invoice_total_words(total, invoice["currency"] or "MXN"),
    }


def build_document(kind, document_id):
    if kind == "po":
        return build_po_document(document_id)
    if kind == "receipt":
        return build_receipt_document(document_id)
    if kind == "invoice":
        return build_invoice_document(document_id)
    return None


def kind_title(kind):
    if kind == "po":
        return "Orden de Compra"
    if kind == "receipt":
        return "Recepcion de Mercancia"
    return "Factura CFDI"


def generate_document_pdf_bytes(payload):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import letter
        from reportlab.graphics import renderPDF
        from reportlab.graphics.barcode import qr
        from reportlab.graphics.shapes import Drawing
        from reportlab.pdfgen import canvas
    except Exception as exc:
        raise RuntimeError("Falta dependencia reportlab para generar PDF.") from exc

    if payload.get("kind") == "invoice":
        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=letter)
        width, height = letter
        
        # Colors matching Factura1.pdf
        dark = colors.HexColor("#1d2738") # Dark blue for headers
        blue = colors.HexColor("#3a76e8") # Blue for important text
        blue_bg = colors.HexColor("#eef4ff") # Light blue bg
        border_c = colors.HexColor("#dce6f5") # Light border
        muted = colors.HexColor("#697e99")
        dark_text = colors.HexColor("#18253a")
        black = colors.black
        white = colors.white
        
        margin = 28
        content_w = width - (margin * 2)

        def money_text(value):
            return f"${float(value or 0):,.2f}"

        def split_lines(text, max_len=120):
            raw = str(text or "").strip()
            if not raw:
                return ["-"]
            chunks = []
            line = ""
            for word in raw.split():
                candidate = word if not line else f"{line} {word}"
                if len(candidate) <= max_len:
                    line = candidate
                else:
                    if line:
                        chunks.append(line)
                    line = word
            if line:
                chunks.append(line)
            return chunks or ["-"]

        def wrap_text(text, font_name, font_size, max_width, max_lines=None):
            raw = str(text or "").strip()
            if not raw:
                return ["-"]

            def split_long_word(word):
                pieces = []
                current = ""
                for ch in word:
                    candidate = f"{current}{ch}"
                    if pdf.stringWidth(candidate, font_name, font_size) <= max_width:
                        current = candidate
                        continue
                    if current:
                        pieces.append(current)
                    current = ch
                if current:
                    pieces.append(current)
                return pieces

            lines = []
            for paragraph in raw.splitlines():
                current = ""
                for word in paragraph.split():
                    if pdf.stringWidth(word, font_name, font_size) > max_width:
                        if current:
                            lines.append(current)
                            current = ""
                        lines.extend(split_long_word(word))
                        continue
                    candidate = word if not current else f"{current} {word}"
                    if pdf.stringWidth(candidate, font_name, font_size) <= max_width:
                        current = candidate
                        continue
                    if current:
                        lines.append(current)
                    current = word
                if current:
                    lines.append(current)
            if max_lines:
                return lines[:max_lines] or ["-"]
            return lines or ["-"]

        def draw_box(x, y, w, h, fill=white, stroke=border_c, radius=6):
            pdf.setFillColor(fill)
            pdf.setStrokeColor(stroke)
            pdf.setLineWidth(1)
            pdf.roundRect(x, y - h, w, h, radius, stroke=1, fill=1)

        def draw_qr(url, x, y_top, size=78):
            widget = qr.QrCodeWidget(url or "https://verificacfdi.facturaelectronica.sat.gob.mx")
            bounds = widget.getBounds()
            bw = bounds[2] - bounds[0]
            bh = bounds[3] - bounds[1]
            drawing = Drawing(size, size, transform=[size / bw, 0, 0, size / bh, 0, 0])
            drawing.add(widget)
            renderPDF.draw(drawing, pdf, x, y_top - size)

        pdf.setTitle(f"CFDI {payload.get('number') or payload.get('uuid') or 'factura'}")

        # HEADER Left
        y = height - 40
        pdf.setFillColor(dark_text)
        pdf.setFont("Helvetica-Bold", 9)
        supplier_lines = wrap_text((payload.get("supplier_name") or "FACTURA").upper(), "Helvetica-Bold", 9, content_w * .5, 2)
        for idx, line in enumerate(supplier_lines):
            pdf.drawString(margin, y - (idx * 10), line)
        
        y -= 14 + ((len(supplier_lines) - 1) * 10)
        pdf.setFillColor(blue)
        pdf.setFont("Helvetica-Bold", 11)
        pdf.drawString(margin, y, f"RFC: {payload.get('supplier_rfc') or '-'}")
        
        y -= 14
        pdf.setFillColor(muted)
        pdf.setFont("Helvetica", 9)
        pdf.drawString(margin, y, f"Régimen Fiscal: {payload.get('issuer_regimen') or '-'}")

        # HEADER Right
        y_right = height - 40
        pdf.setFillColor(dark)
        pdf.roundRect(width - margin - 150, y_right - 10, 150, 24, 4, stroke=0, fill=1)
        pdf.setFillColor(white)
        pdf.setFont("Helvetica-Bold", 11)
        invoice_type = (payload.get("invoice_type") or "INGRESO").upper()
        pdf.drawCentredString(width - margin - 75, y_right - 2, f"{invoice_type} — {payload.get('number') or '-'}")
        
        y_right -= 26
        pdf.setFillColor(muted)
        pdf.setFont("Helvetica", 9)
        date_str = (payload.get('date') or '-').replace('T', ' ')[:19]
        pdf.drawRightString(width - margin, y_right, f"Fecha: {date_str}")
        
        y_right -= 14
        pdf.drawRightString(width - margin, y_right, f"Lugar de Expedición: {payload.get('place_of_issue') or '-'}")
        
        # Divider
        y = min(y, y_right) - 16
        pdf.setStrokeColor(dark)
        pdf.setLineWidth(2)
        pdf.line(margin, y, width - margin, y)

        # UUID / Cert SAT / Uso CFDI
        y -= 16
        draw_box(margin, y, content_w, 40, fill=blue_bg, stroke=colors.HexColor("#b9d1fa"))
        pdf.setFillColor(blue)
        pdf.setFont("Helvetica", 6)
        col_w = content_w / 3
        pdf.drawString(margin + 12, y - 14, "FOLIO FISCAL (UUID)")
        pdf.drawString(margin + col_w + 10, y - 14, "NO. CERTIFICADO SAT")
        pdf.drawString(margin + (col_w * 2) + 10, y - 14, "USO CFDI")
        
        pdf.setFillColor(dark_text)
        pdf.setFont("Courier", 8)
        pdf.drawString(margin + 12, y - 30, payload.get("uuid") or "-")
        pdf.drawString(margin + col_w + 10, y - 30, payload.get("no_certificado_sat") or "-")
        pdf.setFont("Helvetica", 8)
        pdf.drawString(margin + (col_w * 2) + 10, y - 30, payload.get("cfdi_use") or "-")

        # 4 boxes
        y -= 52
        box_w = (content_w - 30) / 4
        labels = ["FORMA DE PAGO", "MÉTODO DE PAGO", "MONEDA", "NO. CERTIFICADO EMISOR"]
        vals = [
            payload.get("payment_form") or "-",
            payload.get("payment_method") or "-",
            f"{payload.get('currency') or 'MXN'} — {payload.get('currency_label') or 'Peso Mexicano'}",
            payload.get("no_certificado") or "-"
        ]
        for i in range(4):
            bx = margin + i * (box_w + 10)
            draw_box(bx, y, box_w, 36)
            pdf.setFillColor(muted)
            pdf.setFont("Helvetica-Bold", 7)
            pdf.drawString(bx + 8, y - 12, labels[i])
            pdf.setFillColor(dark_text)
            pdf.setFont("Helvetica-Bold", 8)
            v = vals[i]
            if len(v) > 25:
                pdf.drawString(bx + 8, y - 24, v[:25])
                pdf.drawString(bx + 8, y - 32, v[25:50])
            else:
                pdf.drawString(bx + 8, y - 26, v)

        # Emisor / Receptor
        y -= 48
        party_w = (content_w - 12) / 2
        draw_box(margin, y, party_w, 90)
        draw_box(margin + party_w + 12, y, party_w, 90)
        
        pdf.setFillColor(muted)
        pdf.setFont("Helvetica-Bold", 8)
        pdf.drawString(margin + 10, y - 14, "EMISOR")
        pdf.drawString(margin + party_w + 22, y - 14, "RECEPTOR")
        
        pdf.setStrokeColor(border_c)
        pdf.setLineWidth(1)
        pdf.line(margin, y - 20, margin + party_w, y - 20)
        pdf.line(margin + party_w + 12, y - 20, margin + party_w*2 + 12, y - 20)
        
        def draw_party_row(x, y_row, label, value):
            pdf.setFillColor(muted)
            pdf.setFont("Helvetica", 6)
            pdf.drawString(x, y_row, label)
            pdf.setFillColor(dark_text)
            pdf.setFont("Helvetica", 6)
            val_str = str(value or "-")
            value_x = x + 78
            available_w = (party_w - 88) if x < (margin + party_w) else (party_w - 88)
            lines = wrap_text(val_str, "Helvetica", 6, available_w, 3)
            for idx, line in enumerate(lines):
                pdf.drawString(value_x, y_row - (idx * 6), line)
            return max(7, 3 + (len(lines) * 6))

        ey = y - 34
        ey -= draw_party_row(margin + 10, ey, "RFC", payload.get("supplier_rfc"))
        ey -= draw_party_row(margin + 10, ey, "RAZÓN SOCIAL", payload.get("supplier_name"))
        ey -= draw_party_row(margin + 10, ey, "RÉGIMEN FISCAL", payload.get("issuer_regimen"))
        
        ry = y - 34
        rx = margin + party_w + 22
        ry -= draw_party_row(rx, ry, "RFC", payload.get("receiver_rfc"))
        ry -= draw_party_row(rx, ry, "RAZÓN SOCIAL", payload.get("receiver_name"))
        ry -= draw_party_row(rx, ry, "DOMICILIO FISCAL", payload.get("receiver_zip"))
        ry -= draw_party_row(rx, ry, "RÉGIMEN FISCAL", payload.get("receiver_regimen"))

        # CONCEPTOS
        y -= 106
        pdf.setFillColor(dark_text)
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(margin, y, "CONCEPTOS")
        y -= 16
        
        pdf.setFillColor(dark)
        pdf.rect(margin, y - 14, content_w, 14, stroke=0, fill=1)
        pdf.setFillColor(white)
        pdf.setFont("Helvetica-Bold", 7)
        col = {
            "idx": margin + 6,
            "clave": margin + 26,
            "desc": margin + 74,
            "cant": margin + 282,
            "unidad": margin + 318,
            "punit": margin + 404,
            "descuento": margin + 474,
            "importe": margin + content_w - 6,
        }
        headers = [
            ("#", col["idx"]),
            ("CLAVE", col["clave"]),
            ("DESCRIPCIÓN", col["desc"]),
            ("CANT.", col["cant"] - 16),
            ("UNIDAD", col["unidad"]),
            ("P. UNITARIO", col["punit"] - 58),
            ("DESCUENTO", col["descuento"] - 62),
            ("IMPORTE", col["importe"] - 52),
        ]
        for text, offset in headers:
            pdf.drawString(offset, y - 10, text)
        y -= 22
        
        for item in payload.get("items", []):
            if y < 150:
                pdf.showPage()
                y = height - 50
            pdf.setFillColor(dark_text)
            pdf.setFont("Helvetica", 8)
            
            pdf.drawString(col["idx"], y, str(item.get("index") or "-"))
            pdf.drawString(col["clave"], y, str(item.get("item_code") or "-")[:10])
            
            desc_width = col["cant"] - col["desc"] - 12
            desc_lines = wrap_text(item.get("description") or "-", "Helvetica", 8, desc_width, 4)
            for i, line in enumerate(desc_lines):
                pdf.drawString(col["desc"], y - (i * 9), line)
                
            y_next = y - (len(desc_lines) * 9)
            
            for tax in item.get("taxes", [])[:2]:
                pdf.setFillColor(muted)
                pdf.setFont("Helvetica", 7)
                for tax_line in wrap_text(f"↳ {tax.get('tax')} {tax.get('rate')}: {money_text(tax.get('amount'))}", "Helvetica", 7, desc_width, 2):
                    pdf.drawString(col["desc"], y_next, tax_line)
                    y_next -= 8
            
            pdf.setFillColor(dark_text)
            pdf.setFont("Helvetica", 8)
            pdf.drawRightString(col["cant"], y, f"{float(item.get('qty') or 0):.2f}".rstrip("0").rstrip("."))
            pdf.drawString(col["unidad"], y, str(item.get("unit_code") or item.get("unit") or "-")[:8])
            pdf.drawRightString(col["punit"], y, money_text(item.get("unit_price")))
            pdf.drawRightString(col["descuento"], y, "$0.00")
            pdf.drawRightString(col["importe"], y, money_text(item.get("amount")))
            
            y = min(y - 16, y_next)
            pdf.setStrokeColor(border_c)
            pdf.line(margin, y, margin + content_w, y)
            y -= 10

        if y < 150:
            pdf.showPage()
            y = height - 50
            
        pdf.setFillColor(dark_text)
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(margin, y, "DESGLOSE DE IMPUESTOS")
        y -= 16
        
        pdf.setFillColor(colors.HexColor("#f8fbff"))
        pdf.rect(margin, y - 14, content_w, 14, stroke=0, fill=1)
        pdf.setStrokeColor(border_c)
        pdf.line(margin, y, margin + content_w, y)
        pdf.line(margin, y - 14, margin + content_w, y - 14)
        
        pdf.setFillColor(muted)
        pdf.setFont("Helvetica-Bold", 7)
        tax_col = {
            "tipo": margin + 6,
            "impuesto": margin + 72,
            "factor": margin + 190,
            "tasa": margin + 286,
            "base": margin + 424,
            "importe": margin + content_w - 6,
        }
        tax_h = [
            ("TIPO", tax_col["tipo"]),
            ("IMPUESTO", tax_col["impuesto"]),
            ("TIPO FACTOR", tax_col["factor"]),
            ("TASA", tax_col["tasa"]),
            ("BASE", tax_col["base"] - 36),
            ("IMPORTE", tax_col["importe"] - 48),
        ]
        for text, offset in tax_h:
            pdf.drawString(offset, y - 10, text)
            
        y -= 24
        for tax in payload.get("tax_breakdown", []):
            pdf.setFillColor(dark_text)
            pdf.setFont("Helvetica", 8)
            pdf.drawString(tax_col["tipo"], y, str(tax.get("type") or "-")[:10])
            pdf.drawString(tax_col["impuesto"], y, str(tax.get("tax") or "-")[:18])
            pdf.drawString(tax_col["factor"], y, str(tax.get("factor_type") or "-")[:8])
            pdf.drawString(tax_col["tasa"], y, tax.get("rate") or "-")
            pdf.drawRightString(tax_col["base"], y, money_text(tax.get("base")))
            pdf.drawRightString(tax_col["importe"], y, money_text(tax.get("amount")))
            y -= 12
            
        pdf.setStrokeColor(border_c)
        pdf.line(margin, y + 6, margin + content_w, y + 6)
        
        y -= 8
        pdf.setFillColor(muted)
        pdf.setFont("Helvetica-Oblique", 8)
        words = payload.get('total_words') or '-'
        words_lines = wrap_text(f"Total con letra: {words}", "Helvetica-Oblique", 8, content_w - 210, 3)
        for idx, line in enumerate(words_lines):
            pdf.drawString(margin, y - (idx * 10), line)
        
        tot_x = margin + content_w - 180
        pdf.setFillColor(dark_text)
        pdf.setFont("Helvetica", 9)
        pdf.drawString(tot_x, y, "Subtotal")
        pdf.drawRightString(margin + content_w - 6, y, money_text(payload.get("subtotal")))
        
        y -= 14
        pdf.drawString(tot_x, y, f"IVA ({payload.get('tax_rate') or '0.00%'})")
        pdf.drawRightString(margin + content_w - 6, y, money_text(payload.get("iva_total")))
        
        y -= 16
        pdf.setFillColor(dark)
        pdf.rect(tot_x - 10, y - 6, 196, 20, stroke=0, fill=1)
        pdf.setFillColor(white)
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(tot_x, y, "TOTAL")
        pdf.drawRightString(margin + content_w - 6, y, money_text(payload.get("total")))

        y = y - 34 - (max(len(words_lines) - 1, 0) * 10)
        if y < 190:
            pdf.showPage()
            y = height - 50

        qr_size = 96
        draw_qr(payload.get("qr_url"), margin, y, qr_size)

        text_x = margin + qr_size + 16
        text_w = content_w - qr_size - 16
        pdf.setFillColor(blue)
        pdf.setFont("Helvetica-Bold", 7)
        
        ty = y - 2
        pdf.drawString(text_x, ty, "SELLO DIGITAL DEL EMISOR")
        ty -= 8
        pdf.setFillColor(muted)
        pdf.setFont("Courier", 5.5)
        for line in wrap_text(payload.get("sello_emisor"), "Courier", 5.5, text_w, 5):
            pdf.drawString(text_x, ty, line)
            ty -= 6
            
        ty -= 4
        pdf.setFillColor(blue)
        pdf.setFont("Helvetica-Bold", 7)
        pdf.drawString(text_x, ty, "SELLO DIGITAL DEL SAT")
        ty -= 8
        pdf.setFillColor(muted)
        pdf.setFont("Courier", 5.5)
        for line in wrap_text(payload.get("sello_sat"), "Courier", 5.5, text_w, 5):
            pdf.drawString(text_x, ty, line)
            ty -= 6
            
        ty -= 4
        pdf.setFillColor(blue)
        pdf.setFont("Helvetica-Bold", 7)
        pdf.drawString(text_x, ty, "CADENA ORIGINAL DEL COMPLEMENTO DE CERTIFICACIÓN DEL SAT")
        ty -= 8
        pdf.setFillColor(muted)
        pdf.setFont("Courier", 5.5)
        for line in wrap_text(payload.get("cadena_tfd"), "Courier", 5.5, text_w, 5):
            pdf.drawString(text_x, ty, line)
            ty -= 6
            
        ty -= 4
        pdf.setFillColor(blue)
        pdf.setFont("Helvetica-Bold", 7)
        pdf.drawString(text_x, ty, "FECHA DE TIMBRADO")
        pdf.drawString(text_x + 150, ty, "RFC PROVEEDOR DE CERTIFICACIÓN")
        ty -= 8
        pdf.setFillColor(muted)
        pdf.setFont("Courier", 6)
        pdf.drawString(text_x, ty, (payload.get("timbrado_date") or "-").replace("T", " ")[:19])
        pdf.drawString(text_x + 150, ty, payload.get("certifier_rfc") or "-")
        
        pdf.setFillColor(muted)
        pdf.setFont("Helvetica-Oblique", 7)
        pdf.drawCentredString(width / 2, 20, "Este documento es una representación impresa de un CFDI")
        pdf.drawCentredString(width / 2, 12, "Generado por CFDI PDF Generator — Verificable en https://verificacfdi.facturaelectronica.sat.gob.mx")
        
        pdf.save()
        buffer.seek(0)
        return buffer.getvalue()


    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    
    # Colores Bajanet
    bajanet_blue = colors.HexColor("#0096C7")
    light_gray = colors.HexColor("#F2F2F2")
    text_dark = colors.HexColor("#333333")
    
    kind_text = kind_title(payload.get('kind', ''))
    number_text = payload.get('number', '-')
    title_str = f"{kind_text} {number_text}"

    # Header Right Bar
    pdf.setFillColor(bajanet_blue)
    pdf.rect(width/2 - 20, height - 60, width/2 + 20, 20, stroke=0, fill=1)
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica", 12)
    pdf.drawRightString(width - 40, height - 55, title_str)
    
    # Fake Logo Left
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica-Bold", 24)
    pdf.drawString(40, height - 70, "BAJANET")
    pdf.setFillColor(bajanet_blue)
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(40, height - 82, "SOLUCIONES TECNOLÓGICAS")

    # Header Right Text
    pdf.setFillColor(text_dark)
    pdf.setFont("Helvetica", 9)
    y_info = height - 75
    pdf.drawRightString(width - 40, y_info, "BAJANET")
    pdf.drawRightString(width - 40, y_info - 12, "RFC: BAJ100903KC6")
    pdf.drawRightString(width - 40, y_info - 24, "Tel.: 6643314515")
    pdf.drawRightString(width - 40, y_info - 36, "Monterrey, Nuevo León, México")

    y = height - 160
    
    # Blocks
    pdf.setFillColor(light_gray)
    pdf.rect(40, y, width/2 - 50, 70, stroke=0, fill=1)
    pdf.rect(width/2, y, width/2 - 40, 70, stroke=0, fill=1)
    
    # Left Block: Proveedor
    pdf.setFillColor(bajanet_blue)
    pdf.setFont("Helvetica", 11)
    pdf.drawString(45, y + 55, "Proveedor")
    pdf.setFillColor(text_dark)
    pdf.setFont("Helvetica", 9)
    pdf.drawString(45, y + 40, (payload.get("supplier_name") or "-")[:50])
    pdf.drawString(45, y + 28, f"RFC: {(payload.get('supplier_rfc') or '-')[:30]}")
    
    # Right Block: Control info
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(width/2 + 10, y + 55, "Fecha de creación:" if payload.get('kind') == 'receipt' else "Elaborado por:")
    pdf.drawString(width/2 + 10, y + 40, "Elaborado Por:" if payload.get('kind') == 'receipt' else "Aprobado por:")
    pdf.drawString(width/2 + 10, y + 25, "Estatus:")
    pdf.drawString(width/2 + 10, y + 10, "Almacen:" if payload.get('kind') == 'receipt' else "Almacén:")
    
    pdf.setFont("Helvetica", 9)
    date_val = str(payload.get("date") or "-")[:20]
    user_val = "Alvaro Rivera Petriz"
    pdf.drawRightString(width - 45, y + 55, date_val if payload.get('kind') == 'receipt' else f"{user_val} ({date_val})")
    pdf.drawRightString(width - 45, y + 40, f"{user_val} ({date_val})" if payload.get('kind') == 'receipt' else f"{user_val} ({date_val})")
    pdf.drawRightString(width - 45, y + 25, payload.get('status', 'Aprobada'))
    pdf.drawRightString(width - 45, y + 10, payload.get('source', 'PROYECTOS'))
    
    # Table Header
    y -= 30
    pdf.setFillColor(bajanet_blue)
    pdf.rect(40, y, width - 80, 16, stroke=0, fill=1)
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(45, y + 4, "Cód.")
    pdf.drawCentredString(120, y + 4, "Cantidad")
    pdf.drawCentredString(170, y + 4, "Unidad")
    pdf.drawCentredString(300, y + 4, "Descripción")
    pdf.drawCentredString(430, y + 4, "Precio Unitario")
    pdf.drawCentredString(490, y + 4, "Descuento")
    pdf.drawRightString(width - 45, y + 4, "Importe")
    
    y -= 14
    pdf.setFillColor(text_dark)
    pdf.setFont("Helvetica", 9)
    
    total_val = float(payload.get('total', 0.0))
    subtotal = total_val / 1.16 if payload.get('kind') != 'receipt' else total_val
    iva = total_val - subtotal if payload.get('kind') != 'receipt' else 0.0
    if payload.get('kind') == 'receipt':
        subtotal = total_val
        iva = total_val * 0.16
        total_val = subtotal + iva

    for item in payload.get("items", []):
        if y < 150:
            pdf.showPage()
            y = height - 50
            pdf.setFont("Helvetica", 9)
            pdf.setFillColor(text_dark)
        
        pdf.drawString(45, y, str(item.get("item_code", ""))[:15])
        pdf.drawCentredString(120, y, f"{float(item.get('qty', 0.0)):.2f}")
        pdf.drawCentredString(170, y, "PZA" if payload.get('kind') == 'receipt' else "Pieza")
        
        # Desc puede ser larga
        desc = str(item.get("description", ""))[:60]
        pdf.drawCentredString(300, y, desc)
        
        pdf.drawCentredString(430, y, f"{float(item.get('unit_price', 0.0)):.2f}")
        pdf.drawCentredString(490, y, "$0.00")
        pdf.drawRightString(width - 45, y, f"${float(item.get('amount', 0.0)):,.2f}")
        y -= 14

    y -= 10
    pdf.setStrokeColor(colors.HexColor("#DDDDDD"))
    pdf.line(40, y, width - 40, y)
    y -= 15
    
    # Totals Section
    pdf.setFillColor(light_gray)
    pdf.rect(width - 200, y - 50, 160, 60, stroke=0, fill=1)
    pdf.setStrokeColor(bajanet_blue)
    pdf.setLineWidth(2)
    pdf.line(width - 200, y - 50, width - 200, y + 10)
    
    pdf.setFillColor(text_dark)
    pdf.setFont("Helvetica", 9)
    
    ref = payload.get("uuid") or payload.get("oc_number") or ""
    doc_label = "Factura - " if payload.get('kind') == 'receipt' else "Orden de Compra - "
    
    pdf.drawString(45, y - 5, f"Documento: {doc_label}{payload.get('number', '-')}")
    pdf.drawString(45, y - 20, f"Fecha Documento: {date_val}")
    pdf.drawString(45, y - 35, f"Vencimiento: {date_val}")
    pdf.drawString(45, y - 50, f"Total en letra: TOTAL APROXIMADO EN {payload.get('currency', 'MXN')}")

    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(width - 190, y - 5, "Subtotal:")
    pdf.drawString(width - 190, y - 20, "Descuento:")
    pdf.drawString(width - 190, y - 35, "I.V.A.:")
    pdf.setFillColor(bajanet_blue)
    pdf.drawString(width - 190, y - 50, "Total:")
    
    pdf.setFillColor(text_dark)
    pdf.setFont("Helvetica", 9)
    pdf.drawRightString(width - 45, y - 5, f"${subtotal:,.2f}")
    pdf.drawRightString(width - 45, y - 20, "$0.00")
    pdf.drawRightString(width - 45, y - 35, f"${iva:,.2f}")
    pdf.drawRightString(width - 45, y - 50, f"${total_val:,.2f}")

    # Notas
    y -= 75
    pdf.setFillColor(light_gray)
    pdf.rect(40, y, width - 80, 15, stroke=0, fill=1)
    pdf.setFillColor(bajanet_blue)
    pdf.setFont("Helvetica", 10)
    pdf.drawString(45, y + 4, "Notas")
    
    pdf.setFillColor(text_dark)
    pdf.setFont("Helvetica", 8)
    y -= 12
    pdf.drawString(45, y, "RECIBIDO POR ALMACEN" if payload.get('kind') == 'receipt' else "RL AUTORIZADO")
    
    # Footer
    pdf.setFillColor(text_dark)
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawRightString(width - 40, 20, "Página 1 de 1")
    pdf.setStrokeColor(bajanet_blue)
    pdf.setLineWidth(3)
    pdf.line(40, 35, width - 40, 35)

    pdf.save()
    buffer.seek(0)
    return buffer.getvalue()


def generate_pending_receipt_report_pdf(rows):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas
    except Exception as exc:
        raise RuntimeError("Falta dependencia reportlab para generar PDF.") from exc

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    company_name = "BAJANET, S. DE R.L. DE C.V."

    y = height - 40
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(40, y, company_name)
    y -= 18
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(40, y, "Reporte de OCs Conciliadas Pendientes de Recepcion")
    y -= 14
    pdf.setFont("Helvetica", 9)
    pdf.drawString(40, y, f"Generado: {now()}")
    y -= 18

    headers = ["Proveedor", "OC", "Descripcion", "Importe", "Factura relacionada"]
    col_x = [40, 220, 290, 430, 500]
    row_height = 14

    def draw_header(current_y):
        pdf.setFillColor(colors.HexColor("#F2F6FC"))
        pdf.rect(35, current_y - 3, width - 70, 16, stroke=0, fill=1)
        pdf.setFillColor(colors.HexColor("#274A7F"))
        pdf.setFont("Helvetica-Bold", 8)
        for idx, text in enumerate(headers):
            pdf.drawString(col_x[idx], current_y + 2, text)
        return current_y - row_height

    y = draw_header(y)
    pdf.setFont("Helvetica", 8)
    pdf.setFillColor(colors.black)

    if not rows:
        pdf.drawString(40, y, "No hay ordenes en estatus pendiente de recepcion.")
    else:
        for row in rows:
            if y < 70:
                pdf.showPage()
                y = height - 40
                pdf.setFont("Helvetica-Bold", 14)
                pdf.drawString(40, y, company_name)
                y -= 24
                y = draw_header(y)
                pdf.setFont("Helvetica", 8)
                pdf.setFillColor(colors.black)

            provider = str(row.get("supplier_name") or "-")[:35]
            oc_number = str(row.get("oc_number") or "-")[:12]
            description = str((row.get("details") or {}).get("alert") or "Pendiente de recepcion")[:30]
            amount_txt = f"${float(row.get('total') or 0.0):,.2f}"
            invoice_ref = str(row.get("invoice_relation") or "sin relacion")[:20]

            pdf.drawString(col_x[0], y, provider)
            pdf.drawString(col_x[1], y, oc_number)
            pdf.drawString(col_x[2], y, description)
            pdf.drawRightString(col_x[4] - 10, y, amount_txt)
            pdf.drawString(col_x[4], y, invoice_ref)
            y -= row_height

    pdf.save()
    buffer.seek(0)
    return buffer.getvalue()


def po_reconciliation_results():
    def parse_any_date(raw_value):
        text = (raw_value or "").strip()
        if not text:
            return None
        candidates = [text, text.split(" ")[0]]
        for candidate in candidates:
            try:
                return datetime.fromisoformat(candidate.replace("Z", "+00:00"))
            except Exception:
                pass
            for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
                try:
                    return datetime.strptime(candidate, fmt)
                except Exception:
                    pass
        return None

    def normalize_code(code_value):
        compact = (code_value or "").replace(" ", "").replace("-", "").replace("_", "")
        return normalize_header(compact)

    amount_tolerance = 0.01

    def amount_close(a, b, pct=amount_tolerance):
        if a <= 0 or b <= 0:
            return False
        return abs(a - b) / max(a, b) <= pct

    def amount_in_mxn(amount, currency, exchange_rate):
        value = float(amount or 0.0)
        cur = (currency or "MXN").upper().strip()
        rate = float(exchange_rate or 1.0)
        if value <= 0:
            return 0.0
        if cur in {"MXN", "XXX", ""}:
            return value
        if rate <= 0:
            rate = 1.0
        return value * rate

    with db() as conn:
        pos = conn.execute("SELECT * FROM purchase_orders ORDER BY created_at DESC").fetchall()
        overrides = conn.execute("SELECT * FROM po_status_overrides").fetchall()
        invoices = conn.execute("SELECT * FROM invoices").fetchall()
        supplier_invoice_pdfs = conn.execute("SELECT * FROM supplier_invoice_pdfs").fetchall()
        invoice_items = conn.execute("SELECT * FROM invoice_items").fetchall()
        receipts = conn.execute("SELECT * FROM receipts WHERE status = 'COMPLETED'").fetchall()
        receipt_items = conn.execute("SELECT * FROM receipt_items").fetchall()
        po_items = conn.execute("SELECT * FROM purchase_order_items").fetchall()

    invoice_items_by_uuid = {}
    for row in invoice_items:
        invoice_items_by_uuid.setdefault(row["invoice_uuid"], []).append(row)
    invoices_by_uuid = {row["uuid"].upper(): row for row in invoices if row["uuid"]}
    po_items_by_po = {}
    for row in po_items:
        po_items_by_po.setdefault(row["purchase_order_id"], []).append(row)
    receipts_by_po = {}
    for row in receipts:
        if row["purchase_order_id"]:
            receipts_by_po.setdefault(row["purchase_order_id"], []).append(row)
    receipt_items_by_receipt = {}
    for row in receipt_items:
        receipt_items_by_receipt.setdefault(row["receipt_id"], []).append(row)
    overrides_by_po = {row["purchase_order_id"]: row for row in overrides}
    uuid_pattern = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)

    results = []
    for po in pos:
        po_id = po["id"]
        po_code = (po["oc_number"] or "").upper()
        po_date = parse_any_date(po["created_at"])
        po_total = float(po["total_amount"] or 0.0)
        po_total_mxn = amount_in_mxn(po_total, po["currency"], po["exchange_rate"])
        po_supplier_name = po["supplier_name"] or ""
        po_supplier_rfc = po["supplier_rfc"] or ""
        po_item_rows = po_items_by_po.get(po_id, [])
        po_codes = {normalize_code(i["item_code"]) for i in po_item_rows if i["item_code"]}
        po_prices = {normalize_code(i["item_code"]): float(i["unit_price"] or 0.0) for i in po_item_rows if i["item_code"]}

        supplier_invoices = []
        pointed_invoices = []
        pointed_invoice_ids = set()
        supplier_pdf_invoices = []
        pointed_pdf_invoices = []
        pointed_pdf_ids = set()
        invoice_eval = []

        for inv in invoices:
            inv_uuid = inv["uuid"]
            if not inv_uuid:
                continue
            supplier_match = supplier_match_by_identity(
                po_supplier_name,
                po_supplier_rfc,
                inv["supplier_name"] or "",
                inv["supplier_rfc"] or "",
            )
            if not supplier_match:
                continue
            supplier_invoices.append(inv)

            inv_total = float(inv["total"] or 0.0)
            inv_total_mxn = amount_in_mxn(inv_total, inv["currency"], inv["exchange_rate"])
            inv_date = parse_any_date(inv["issued_at"])
            date_match = bool(inv_date and po_date and inv_date.date() >= po_date.date())
            amount_match = amount_close(po_total_mxn, inv_total_mxn, amount_tolerance)
            inv_folio = (inv["folio"] or "").upper()
            folio_match = bool(po_code and (po_code in inv_folio or inv_folio in po_code))

            inv_item_rows = invoice_items_by_uuid.get(inv_uuid, [])
            inv_codes = {normalize_code(i["item_code"]) for i in inv_item_rows if i["item_code"]}
            overlap_codes = {c for c in (po_codes & inv_codes) if c}
            product_partial = len(overlap_codes) > 0
            product_full = bool(po_codes) and len(overlap_codes) == len(po_codes)

            inv_price_by_code = {normalize_code(i["item_code"]): float(i["unit_price"] or 0.0) for i in inv_item_rows if i["item_code"]}
            compared = 0
            price_match_overlap = True
            for code in overlap_codes:
                po_price = po_prices.get(code, 0.0)
                inv_price = inv_price_by_code.get(code, 0.0)
                if po_price > 0 and inv_price > 0:
                    compared += 1
                    if abs(po_price - inv_price) / max(po_price, inv_price) > 0.02:
                        price_match_overlap = False
            if compared == 0:
                price_match_overlap = False

            points_to_oc = date_match and (folio_match or product_partial or amount_match)
            if points_to_oc and inv_uuid not in pointed_invoice_ids:
                pointed_invoices.append(inv)
                pointed_invoice_ids.add(inv_uuid)

            invoice_eval.append(
                {
                    "invoice": inv,
                    "date_match": date_match,
                    "amount_match": amount_match,
                    "product_partial": product_partial,
                    "product_full": product_full,
                    "price_match_overlap": price_match_overlap,
                    "points_to_oc": points_to_oc,
                }
            )

        po_code_compact = re.sub(r"\s+", "", po_code)
        for pdf_inv in supplier_invoice_pdfs:
            pdf_id = pdf_inv["id"]
            pdf_oc = re.sub(r"\s+", "", (pdf_inv["detected_oc_number"] or "").upper())
            pdf_matched_po = (pdf_inv["matched_purchase_order_id"] or "") == po_id
            pdf_supplier_match = supplier_match_by_identity(
                po_supplier_name,
                po_supplier_rfc,
                pdf_inv["supplier_name"] or "",
                pdf_inv["supplier_rfc"] or "",
            )
            pdf_oc_match = bool(po_code_compact and pdf_oc and (pdf_oc == po_code_compact or pdf_oc == po_code_compact.replace("OC-", "").replace("OC", "")))
            if not (pdf_matched_po or pdf_supplier_match or pdf_oc_match):
                continue
            supplier_pdf_invoices.append(pdf_inv)

            pdf_total = float(pdf_inv["total"] or 0.0)
            pdf_total_mxn = amount_in_mxn(pdf_total, pdf_inv["currency"], 1.0)
            pdf_date = parse_any_date(pdf_inv["invoice_date"] or pdf_inv["created_at"])
            pdf_date_match = bool(pdf_date and po_date and pdf_date.date() >= po_date.date())
            pdf_missing_date = not bool(pdf_inv["invoice_date"])
            if po_date is None:
                pdf_date_match = True
            pdf_amount_match = amount_close(po_total_mxn, pdf_total_mxn, amount_tolerance) if pdf_total > 0 else False
            pdf_points_to_oc = (
                pdf_matched_po
                or pdf_oc_match
                or (pdf_supplier_match and pdf_date_match and pdf_amount_match)
                or (pdf_supplier_match and pdf_missing_date and pdf_amount_match)
            )
            if pdf_points_to_oc and pdf_id not in pointed_pdf_ids:
                pointed_pdf_invoices.append(pdf_inv)
                pointed_pdf_ids.add(pdf_id)

        matched_receipts = receipts_by_po.get(po_id, [])
        for rec in matched_receipts:
            for it in receipt_items_by_receipt.get(rec["id"], []):
                desc = it["description"] or ""
                for m in uuid_pattern.findall(desc):
                    inv = invoices_by_uuid.get(m.upper())
                    if inv and inv["uuid"] not in pointed_invoice_ids:
                        pointed_invoices.append(inv)
                        pointed_invoice_ids.add(inv["uuid"])

        receipt_refs = [(rec["receipt_number"] or "").strip() for rec in matched_receipts[:5] if rec["receipt_number"]]
        receipt_codes = set()
        receipt_total = 0.0
        receipt_supplier_match = False
        for rec in matched_receipts:
            if supplier_match_by_identity(
                po_supplier_name,
                po_supplier_rfc,
                rec["supplier_name"] or "",
                rec["supplier_rfc"] or "",
            ):
                receipt_supplier_match = True
            for it in receipt_items_by_receipt.get(rec["id"], []):
                receipt_total += float(it["qty_received"] or 0.0) * float(it["unit_price"] or 0.0)
                if it["item_code"]:
                    receipt_codes.add(normalize_code(it["item_code"]))

        receipt_overlap = {c for c in (po_codes & receipt_codes) if c}
        receipt_product_full = bool(po_codes) and len(receipt_overlap) == len(po_codes)
        receipt_total_mxn = amount_in_mxn(receipt_total, po["currency"], po["exchange_rate"])
        receipt_amount_match = amount_close(po_total_mxn, receipt_total_mxn, amount_tolerance)
        has_receipt = len(matched_receipts) > 0
        receipt_full_match = has_receipt and receipt_supplier_match and receipt_amount_match and receipt_product_full

        exact_invoice = next(
            (
                x for x in invoice_eval
                if x["date_match"] and x["amount_match"] and x["product_full"] and x["price_match_overlap"]
            ),
            None,
        )
        partial_invoice = next(
            (
                x for x in invoice_eval
                if x["date_match"] and x["product_partial"] and x["price_match_overlap"] and (not x["amount_match"])
            ),
            None,
        )
        rule2_invoice = next(
            (
                x for x in invoice_eval
                if (not x["amount_match"]) and (not x["product_partial"]) and (not x["date_match"])
            ),
            None,
        )

        manual_row = overrides_by_po.get(po_id)
        manual_status = manual_row["status"] if manual_row else None
        po_status_text = (po["status"] or "").strip().lower()
        has_supplier_invoices = len(supplier_invoices) > 0 or len(supplier_pdf_invoices) > 0
        has_pointed_invoices = len(pointed_invoices) > 0 or len(pointed_pdf_invoices) > 0

        if manual_status == "CONCILIATED":
            status = "CONCILIADO"
            alert = "Conciliada manualmente por usuario."
            score = 100.0
            rule = "MANUAL"
        elif po_status_text == "surtida":
            status = "CONCILIADO"
            alert = "OC marcada como surtida en origen, se toma como conciliada."
            score = 100.0
            rule = "SURTIDA_AUTO"
        elif exact_invoice and receipt_full_match:
            status = "CONCILIADO"
            alert = "Conciliacion 100%: proveedor, importe, productos y recepcion coinciden."
            score = 100.0
            rule = "R1_100"
        elif exact_invoice and (not has_receipt):
            status = "CONCILIADO_PENDIENTE_RECEPCION"
            alert = "Factura coincide con la OC, pero falta recepcion."
            score = 88.0
            rule = "R3_PENDING_RECEIPT"
        elif exact_invoice and has_receipt and (not receipt_full_match):
            status = "CONCILIADO_PARCIAL"
            alert = "Factura corresponde a la OC, pero la recepcion aun es parcial."
            score = 76.0
            rule = "PARTIAL_RECEIPT"
        elif has_receipt and has_pointed_invoices:
            status = "CONCILIADO_PARCIAL"
            alert = "Existe factura relacionada y recepcion parcial para la OC."
            score = 60.0
            rule = "PARTIAL_POINTING"
        elif (not exact_invoice) and pointed_pdf_invoices and (not has_receipt):
            status = "CONCILIADO_PENDIENTE_RECEPCION"
            alert = "Existe factura PDF del proveedor apuntando a la OC, pero falta recepcion."
            score = 74.0
            rule = "PDF_PENDING_RECEIPT"
        elif rule2_invoice:
            status = "NO_CONCILIADO"
            alert = "Proveedor coincide, pero no coinciden importe, productos ni fecha valida."
            score = 15.0
            rule = "R2_NO_MATCH"
        elif partial_invoice and has_receipt:
            status = "CONCILIADO_PARCIAL"
            alert = "Existe recepcion y la factura corresponde parcialmente a la OC."
            score = 62.0
            rule = "R4_PARTIAL_WITH_RECEIPT"
        elif partial_invoice and not has_receipt:
            status = "NO_CONCILIADO"
            alert = "La factura coincide parcialmente, pero no cumple conciliacion por importe/producto y no hay recepcion."
            score = 35.0
            rule = "R4_PARTIAL_NO_RECEIPT"
        elif has_receipt and not has_pointed_invoices:
            status = "NO_CONCILIADO"
            alert = "Tiene recepcion, pero no existe factura que apunte a la OC."
            score = 28.0
            rule = "NO_INVOICE_POINTING"
        elif not has_supplier_invoices and not has_receipt:
            status = "NO_CONCILIADO"
            alert = "Existe OC, pero no hay factura del proveedor ni recepcion en el sistema."
            score = 0.0
            rule = "NO_INVOICE_NO_RECEIPT"
        elif has_supplier_invoices and not has_pointed_invoices and not has_receipt:
            status = "NO_CONCILIADO"
            alert = "Hay facturas del proveedor, pero ninguna cumple criterios de conciliacion para esta OC y no hay recepcion."
            score = 10.0
            rule = "SUPPLIER_INVOICE_NOT_MATCHED"
        else:
            status = "NO_CONCILIADO"
            alert = "Existen documentos relacionados, pero sin argumentos suficientes para conciliar."
            score = 35.0
            rule = "UNDETERMINED"

        pointed_invoices_sorted = sorted(pointed_invoices, key=lambda inv: parse_any_date(inv["issued_at"]) or datetime.min, reverse=True)
        pointed_pdf_sorted = sorted(pointed_pdf_invoices, key=lambda inv: parse_any_date(inv["invoice_date"] or inv["created_at"]) or datetime.min, reverse=True)
        invoice_refs = []
        for inv in pointed_invoices_sorted[:5]:
            ref = inv["folio"] or inv["uuid"]
            if ref:
                invoice_refs.append(ref)
        for inv in pointed_pdf_sorted[:5]:
            ref = inv["invoice_number"] or inv["filename"] or inv["id"]
            invoice_refs.append(f"PDF:{ref}")

        invoice_total = sum(float(i["total"] or 0.0) for i in pointed_invoices_sorted) + sum(float(i["total"] or 0.0) for i in pointed_pdf_sorted)
        invoice_count = len(pointed_invoices_sorted) + len(pointed_pdf_sorted)
        ordered_qty = sum(float(i["qty_ordered"] or 0.0) for i in po_item_rows)
        received_qty = sum(float(it["qty_received"] or 0.0) for rec in matched_receipts for it in receipt_items_by_receipt.get(rec["id"], []))
        qty_gap = max(ordered_qty - received_qty, 0.0)

        results.append(
            {
                "id": str(uuid.uuid4()),
                "status": status,
                "score": round(float(score), 2),
                "purchase_order_id": po_id,
                "oc_number": po["oc_number"],
                "supplier_name": po["supplier_name"],
                "supplier_rfc": po["supplier_rfc"],
                "currency": po["currency"] or "MXN",
                "total": po_total,
                "total_mxn": round(po_total_mxn, 2),
                "po_created_at": po["created_at"] or "",
                "po_status": po["status"] or "",
                "invoice_count": invoice_count,
                "invoice_total": invoice_total,
                "invoice_total_mxn": round(
                    sum(amount_in_mxn(i["total"], i["currency"], i["exchange_rate"]) for i in pointed_invoices_sorted)
                    + sum(amount_in_mxn(i["total"], i["currency"], 1.0) for i in pointed_pdf_sorted),
                    2,
                ),
                "invoice_refs": invoice_refs,
                "invoice_uuids": [inv["uuid"] for inv in pointed_invoices_sorted if inv["uuid"]],
                "pdf_invoice_ids": [inv["id"] for inv in pointed_pdf_sorted if inv["id"]],
                "receipt_count": len(matched_receipts),
                "receipt_refs": receipt_refs,
                "receipt_ids": [rec["id"] for rec in matched_receipts if rec["id"]],
                "invoice_relation": invoice_refs[0] if invoice_refs else "sin relacion",
                "receipt_relation": receipt_refs[0] if receipt_refs else "sin relacion",
                "ordered_qty": ordered_qty,
                "received_qty": received_qty,
                "qty_gap": qty_gap,
                "details": {
                    "alert": alert,
                    "scope": "PO_VS_XML_VS_RECEIPT",
                    "rule": rule,
                    "receipt_total": round(receipt_total, 2),
                    "receipt_total_mxn": round(receipt_total_mxn, 2),
                    "receipt_amount_match": receipt_amount_match,
                    "receipt_product_full": receipt_product_full,
                    "receipt_supplier_match": receipt_supplier_match,
                },
                "manual_conciliated": manual_status == "CONCILIATED",
            }
        )

    return results


@app.route("/api/reconciliation/run", methods=["POST"])
@require_api_key
def run_reconciliation():
    payload = request.get_json(silent=True) or {}
    invoice_uuid = payload.get("invoice_uuid")
    if invoice_uuid:
        status = reconcile_invoice(invoice_uuid)
        return jsonify({"ok": True, "invoice_uuid": invoice_uuid, "status": status})
    # Keep legacy invoice reconciliation for compatibility and also return
    # the new PO-centric result count.
    run_global_reconciliation()
    po_results = po_reconciliation_results()
    return jsonify({"ok": True, "po_results": len(po_results)})


@app.route("/api/reconciliation/results")
@require_api_key
def results():
    rows = po_reconciliation_results()
    return jsonify({"results": rows})


@app.route("/api/reconciliation/report/pending-receipt.pdf")
@require_api_key
def reconciliation_pending_receipt_report():
    rows = [
        row
        for row in po_reconciliation_results()
        if row.get("status") == "CONCILIADO_PENDIENTE_RECEPCION"
    ]
    try:
        pdf_bytes = generate_pending_receipt_report_pdf(rows)
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 500
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="reporte-pendiente-recepcion.pdf"',
            "Cache-Control": "no-store",
        },
    )


@app.route("/api/reconciliation/po-audit/<purchase_order_id>")
@require_api_key
def po_audit(purchase_order_id):
    rows = po_reconciliation_results()
    row = next((r for r in rows if r["purchase_order_id"] == purchase_order_id), None)
    if not row:
        return jsonify({"error": "No se encontro la OC para auditoria"}), 404

    invoice_uuids = row.get("invoice_uuids", [])
    receipt_ids = row.get("receipt_ids", [])

    with db() as conn:
        po_items = conn.execute(
            """
            SELECT item_code, description, qty_ordered, unit_price
            FROM purchase_order_items
            WHERE purchase_order_id = ?
            ORDER BY description
            """,
            (purchase_order_id,),
        ).fetchall()
        invoices = []
        invoice_items = []
        if invoice_uuids:
            placeholders = ",".join("?" for _ in invoice_uuids)
            invoices = conn.execute(
                f"""
                SELECT uuid, folio, supplier_name, currency, total, issued_at
                FROM invoices
                WHERE uuid IN ({placeholders})
                ORDER BY issued_at DESC
                """,
                invoice_uuids,
            ).fetchall()
            invoice_items = conn.execute(
                f"""
                SELECT invoice_uuid, item_code, description, qty, unit_price, amount
                FROM invoice_items
                WHERE invoice_uuid IN ({placeholders})
                """,
                invoice_uuids,
            ).fetchall()

        receipts = []
        receipt_items = []
        if receipt_ids:
            placeholders = ",".join("?" for _ in receipt_ids)
            receipts = conn.execute(
                f"""
                SELECT id, receipt_number, status, received_at
                FROM receipts
                WHERE id IN ({placeholders})
                ORDER BY received_at DESC
                """,
                receipt_ids,
            ).fetchall()
            receipt_items = conn.execute(
                f"""
                SELECT receipt_id, item_code, description, qty_received, unit_price
                FROM receipt_items
                WHERE receipt_id IN ({placeholders})
                """,
                receipt_ids,
            ).fetchall()

    def desc_signature(text):
        raw = normalize_header(text or "")
        tokens = [t for t in re.split(r"[^a-z0-9]+", raw) if len(t) >= 3]
        return " ".join(tokens[:4])

    po_codes = {normalize_header(item["item_code"] or "") for item in po_items if item["item_code"]}
    invoice_codes = {normalize_header(item["item_code"] or "") for item in invoice_items if item["item_code"]}
    receipt_codes = {normalize_header(item["item_code"] or "") for item in receipt_items if item["item_code"]}
    po_desc = {desc_signature(item["description"]) for item in po_items if desc_signature(item["description"])}
    invoice_desc = {desc_signature(item["description"]) for item in invoice_items if desc_signature(item["description"])}
    receipt_desc = {desc_signature(item["description"]) for item in receipt_items if desc_signature(item["description"])}

    overlap_invoice_codes = {code for code in (po_codes & invoice_codes) if code}
    overlap_receipt_codes = {code for code in (po_codes & receipt_codes) if code}
    overlap_invoice_desc = {d for d in (po_desc & invoice_desc) if d}
    overlap_receipt_desc = {d for d in (po_desc & receipt_desc) if d}
    overlap_invoice = sorted(list(overlap_invoice_codes | overlap_invoice_desc))
    overlap_receipt = sorted(list(overlap_receipt_codes | overlap_receipt_desc))

    invoice_details = [dict(x) for x in invoices]
    receipt_details = []
    receipt_items_by_id = {}
    for it in receipt_items:
        receipt_items_by_id.setdefault(it["receipt_id"], []).append(it)
    for rc in receipts:
        items = receipt_items_by_id.get(rc["id"], [])
        qty = sum(float(i["qty_received"] or 0.0) for i in items)
        amount = sum(float(i["qty_received"] or 0.0) * float(i["unit_price"] or 0.0) for i in items)
        receipt_details.append(
            {
                **dict(rc),
                "items_count": len(items),
                "received_qty": round(qty, 2),
                "received_amount": round(amount, 2),
            }
        )

    po_items_list = [dict(i) for i in po_items]
    po_items_amount = sum(float(i["qty_ordered"] or 0.0) * float(i["unit_price"] or 0.0) for i in po_items)
    po_amount = float(row.get("total") or 0.0)
    invoice_amount = sum(float(i["total"] or 0.0) for i in invoices)
    receipt_amount = sum(float(i["received_amount"] or 0.0) for i in receipt_details)

    return jsonify(
        {
            "audit": {
                "summary": row,
                "po_items": po_items_list[:80],
                "invoices": invoice_details,
                "receipts": receipt_details,
                "arguments": {
                    "po_items_count": len(po_items_list),
                    "invoice_count": len(invoice_details),
                    "receipt_count": len(receipt_details),
                    "po_amount": round(po_amount, 2),
                    "po_items_amount": round(po_items_amount, 2),
                    "invoice_amount": round(invoice_amount, 2),
                    "receipt_amount": round(receipt_amount, 2),
                    "po_vs_invoice_diff": round(po_amount - invoice_amount, 2),
                    "po_vs_receipt_diff": round(po_amount - receipt_amount, 2),
                    "product_overlap_invoice_count": len(overlap_invoice),
                    "product_overlap_receipt_count": len(overlap_receipt),
                    "product_overlap_invoice_sample": overlap_invoice[:8],
                    "product_overlap_receipt_sample": overlap_receipt[:8],
                },
            }
        }
    )


@app.route("/api/reconciliation/settings", methods=["GET", "POST"])
@require_api_key
def reconciliation_settings():
    if request.method == "GET":
        return jsonify({"settings": settings()})
    data = request.get_json(silent=True) or {}
    with db() as conn:
        for key, value in data.items():
            conn.execute("INSERT OR REPLACE INTO reconciliation_settings (key, value) VALUES (?, ?)", (key, str(value)))
    return jsonify({"ok": True})


@app.route("/api/reconciliation/manual-resolve", methods=["POST"])
@require_api_key
def manual_resolve():
    data = request.get_json(silent=True) or {}
    invoice_uuid = data.get("invoice_uuid")
    if not invoice_uuid:
        return jsonify({"error": "invoice_uuid es obligatorio"}), 400
    user = data.get("user", "Cuentas por Pagar")
    reason = data.get("reason", "Resolucion manual")
    with db() as conn:
        save_result(conn, invoice_uuid, data.get("purchase_order_id"), data.get("receipt_id"), 100, "FULLY_MATCHED", 0, 0, {
            "manual_override": True,
            "reason": reason,
            "user": user,
        })
        conn.execute(
            "INSERT INTO audit_logs (id, user, action, document, changes, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), user, "MANUAL_RESOLVE", invoice_uuid, reason, now()),
        )
    return jsonify({"ok": True})


@app.route("/api/reconciliation/mark-po-conciliated", methods=["POST"])
@require_api_key
def mark_po_conciliated():
    data = request.get_json(silent=True) or {}
    purchase_order_id = data.get("purchase_order_id")
    if not purchase_order_id:
        return jsonify({"error": "purchase_order_id es obligatorio"}), 400
    user = data.get("user", "Cuentas por Pagar")
    reason = (data.get("reason") or "Conciliacion manual").strip()
    with db() as conn:
        exists = conn.execute("SELECT id, oc_number FROM purchase_orders WHERE id = ?", (purchase_order_id,)).fetchone()
        if not exists:
            return jsonify({"error": "No existe la OC solicitada"}), 404
        conn.execute(
            """
            INSERT INTO po_status_overrides (purchase_order_id, status, reason, updated_by, updated_at)
            VALUES (?, 'CONCILIATED', ?, ?, ?)
            ON CONFLICT(purchase_order_id) DO UPDATE SET
                status = excluded.status,
                reason = excluded.reason,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at
            """,
            (purchase_order_id, reason, user, now()),
        )
        conn.execute(
            "INSERT INTO audit_logs (id, user, action, document, changes, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), user, "PO_MARK_CONCILIATED", exists["oc_number"], reason, now()),
        )
    return jsonify({"ok": True})


@app.route("/api/maintenance/rebuild-supplier-pdf-bucket", methods=["POST"])
@require_api_key
def rebuild_supplier_pdf_bucket():
    """
    Reclassifies historical PDF records imported through legacy generic PDF route.
    It converts likely supplier-invoice PDFs (stored as synthetic purchase orders from source=PDF)
    into supplier_invoice_pdfs entries, then removes the synthetic PO records.
    """
    payload = request.get_json(silent=True) or {}
    dry_run = bool(payload.get("dry_run"))

    moved = 0
    kept = 0
    deleted_pos = 0

    with db() as conn:
        legacy_pdf_pos = conn.execute(
            """
            SELECT *
            FROM purchase_orders
            WHERE source = 'PDF'
              AND (
                supplier_name = 'Proveedor importado desde PDF'
                OR supplier_rfc LIKE 'PROV%'
                OR oc_number LIKE 'OC-%'
              )
            ORDER BY created_at DESC
            """
        ).fetchall()

        for po in legacy_pdf_pos:
            oc_number = (po["oc_number"] or "").strip()
            # Keep only generic/synthetic OC keys in this migration to avoid touching real POs.
            is_synthetic_oc = oc_number.startswith("OC-") or oc_number in {"OC-DE", "OC-RE", "OC-PDF"}
            if not is_synthetic_oc:
                kept += 1
                continue

            parsed = {
                "filename": f"{oc_number}.pdf",
                "supplier_name": po["supplier_name"] or "",
                "supplier_rfc": po["supplier_rfc"] or "",
                "invoice_number": oc_number.replace("OC-", "")[:40] if oc_number else f"PDF-{po['id'][:8]}",
                "invoice_date": (po["created_at"] or "")[:10],
                "currency": po["currency"] or "MXN",
                "total": float(po["total_amount"] or 0.0),
                "detected_oc_number": "",
                "raw_text_preview": f"Migrado desde PO legado {po['id']} ({oc_number})",
            }

            if not dry_run:
                entry_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO supplier_invoice_pdfs (
                        id, filename, supplier_name, supplier_rfc, invoice_number, invoice_date, currency, total,
                        detected_oc_number, matched_purchase_order_id, raw_text_preview, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry_id,
                        parsed.get("filename") or "",
                        parsed.get("supplier_name") or "",
                        normalize_rfc(parsed.get("supplier_rfc") or ""),
                        parsed.get("invoice_number") or "",
                        parsed.get("invoice_date") or "",
                        parsed.get("currency") or "MXN",
                        float(parsed.get("total") or 0.0),
                        parsed.get("detected_oc_number") or "",
                        None,
                        parsed.get("raw_text_preview") or "",
                        now(),
                    ),
                )
                conn.execute("DELETE FROM purchase_order_items WHERE purchase_order_id = ?", (po["id"],))
                conn.execute("DELETE FROM purchase_orders WHERE id = ?", (po["id"],))
            moved += 1
            deleted_pos += 1

        if not dry_run:
            conn.execute(
                "INSERT INTO audit_logs (id, user, action, document, changes, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    str(uuid.uuid4()),
                    "sistema",
                    "REBUILD_SUPPLIER_PDF_BUCKET",
                    "maintenance",
                    f"moved={moved}, kept={kept}, deleted_pos={deleted_pos}",
                    now(),
                ),
            )

    run_global_reconciliation()
    return jsonify(
        {
            "ok": True,
            "dry_run": dry_run,
            "moved_to_supplier_invoice_pdfs": moved,
            "kept_without_changes": kept,
            "deleted_legacy_purchase_orders": deleted_pos,
        }
    )


@app.route("/api/documents/<kind>/<document_id>")
@require_api_key
def get_document(kind, document_id):
    if kind not in {"po", "receipt", "invoice"}:
        return jsonify({"error": "Tipo de documento no soportado"}), 400
    payload = build_document(kind, document_id)
    if not payload:
        return jsonify({"error": "Documento no encontrado"}), 404
    return jsonify({"document": payload})


@app.route("/api/documents/<kind>/<document_id>/pdf")
@require_api_key
def get_document_pdf(kind, document_id):
    if kind not in {"po", "receipt", "invoice"}:
        return jsonify({"error": "Tipo de documento no soportado"}), 400
    payload = build_document(kind, document_id)
    if not payload:
        return jsonify({"error": "Documento no encontrado"}), 404
    try:
        pdf_bytes = generate_document_pdf_bytes(payload)
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 500
    filename = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{kind}-{payload.get('number') or payload.get('id')}.pdf")
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@app.route("/api/documents/invoice/<document_id>/xml")
@require_api_key
def get_invoice_xml(document_id):
    with db() as conn:
        row = conn.execute(
            "SELECT folio, xml_content FROM invoices WHERE uuid = ?",
            (document_id,),
        ).fetchone()
    if not row or not row["xml_content"]:
        return jsonify({"error": "XML no encontrado"}), 404
    filename = re.sub(r"[^A-Za-z0-9._-]+", "_", f"invoice-{row['folio'] or document_id}.xml")
    return Response(
        row["xml_content"],
        mimetype="application/xml",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@app.route("/api/imported/overview")
@require_api_key
def imported_overview():
    with db() as conn:
        pos = conn.execute(
            "SELECT id, oc_number, supplier_rfc, supplier_name, total_amount, currency, status, created_at FROM purchase_orders ORDER BY created_at DESC LIMIT 120"
        ).fetchall()
        receipts = conn.execute(
            """
            SELECT
                rc.id,
                rc.receipt_number,
                rc.supplier_rfc,
                rc.supplier_name,
                rc.received_at,
                rc.status,
                po.oc_number,
                COALESCE(SUM(ri.qty_received * ri.unit_price), 0) AS total_amount
            FROM receipts rc
            LEFT JOIN purchase_orders po ON po.id = rc.purchase_order_id
            LEFT JOIN receipt_items ri ON ri.receipt_id = rc.id
            GROUP BY rc.id
            ORDER BY rc.received_at DESC
            LIMIT 120
            """
        ).fetchall()
        invoices = conn.execute(
            "SELECT uuid, folio, supplier_rfc, supplier_name, currency, total, issued_at, created_at FROM invoices ORDER BY created_at DESC LIMIT 120"
        ).fetchall()
        supplier_invoice_pdfs = conn.execute(
            """
            SELECT sip.id, sip.filename, sip.supplier_name, sip.supplier_rfc, sip.invoice_number, sip.invoice_date, sip.currency, sip.total,
                   sip.detected_oc_number, sip.matched_purchase_order_id, po.oc_number, sip.created_at
            FROM supplier_invoice_pdfs sip
            LEFT JOIN purchase_orders po ON po.id = sip.matched_purchase_order_id
            ORDER BY sip.created_at DESC
            LIMIT 120
            """
        ).fetchall()
    return jsonify(
        {
            "purchase_orders": [dict(row) for row in pos],
            "receipts": [dict(row) for row in receipts],
            "invoices": [dict(row) for row in invoices],
            "supplier_invoice_pdfs": [dict(row) for row in supplier_invoice_pdfs],
        }
    )


@app.route("/api/invoices")
@require_api_key
def invoices():
    with db() as conn:
        rows = conn.execute("SELECT uuid, filename, supplier_rfc, supplier_name, folio, issued_at, currency, total, created_at FROM invoices ORDER BY created_at DESC").fetchall()
    return jsonify({"invoices": [dict(row) for row in rows]})


@app.route("/api/supplier-invoice-pdfs")
@require_api_key
def supplier_invoice_pdfs():
    with db() as conn:
        rows = conn.execute(
            """
            SELECT sip.*, po.oc_number
            FROM supplier_invoice_pdfs sip
            LEFT JOIN purchase_orders po ON po.id = sip.matched_purchase_order_id
            ORDER BY sip.created_at DESC
            """
        ).fetchall()
    return jsonify({"supplier_invoice_pdfs": [dict(row) for row in rows]})


@app.route("/api/purchase-orders")
@require_api_key
def purchase_orders():
    with db() as conn:
        rows = conn.execute("SELECT * FROM purchase_orders ORDER BY created_at DESC").fetchall()
    return jsonify({"purchase_orders": [dict(row) for row in rows]})


@app.route("/api/receipts")
@require_api_key
def receipts():
    with db() as conn:
        rows = conn.execute(
            """
            SELECT
                rc.*,
                po.oc_number,
                COALESCE(SUM(ri.qty_received * ri.unit_price), 0) AS total_amount
            FROM receipts rc
            LEFT JOIN purchase_orders po ON po.id = rc.purchase_order_id
            LEFT JOIN receipt_items ri ON ri.receipt_id = rc.id
            GROUP BY rc.id
            ORDER BY received_at DESC
            """
        ).fetchall()
    return jsonify({"receipts": [dict(row) for row in rows]})


@app.route("/api/audit-logs")
@require_api_key
def audit_logs():
    with db() as conn:
        rows = conn.execute("SELECT * FROM audit_logs ORDER BY created_at DESC").fetchall()
    return jsonify({"audit_logs": [dict(row) for row in rows]})


@app.route("/api/sandbox/clear", methods=["POST"])
@require_api_key
def clear_sandbox():
    if not ALLOW_SANDBOX:
        return jsonify({"error": "Sandbox deshabilitado"}), 403
    with db() as conn:
        for table in ["audit_logs", "reconciliation_results", "receipt_items", "receipts", "purchase_order_items", "purchase_orders", "invoice_items", "invoices"]:
            conn.execute(f"DELETE FROM {table}")
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Rutas: Descarga Masiva SAT
# ---------------------------------------------------------------------------

@app.route("/api/sat/config-status")
@require_api_key
def sat_config_status():
    """
    Verifica si las variables de entorno de la FIEL están configuradas.
    NUNCA expone valores sensibles (rutas, contraseña, etc.).
    Solo informa si el sistema está listo para conectarse al SAT.
    """
    try:
        from sat_downloader import check_config_status
        status = check_config_status()
        return jsonify(status)
    except ImportError:
        return jsonify({
            "configured": False,
            "error": "Módulo sat_downloader no encontrado. Verifica la instalación.",
            "missing_vars": ["SAT_FIEL_CER_PATH", "SAT_FIEL_KEY_PATH", "SAT_FIEL_PASSWORD", "SAT_RFC_RECEPTOR"],
        })


@app.route("/api/sat/download", methods=["POST"])
@require_api_key
def sat_download():
    """
    Inicia un trabajo de descarga masiva del SAT.
    Body JSON esperado:
        {
            "date_from": "YYYY-MM-DD",
            "date_to":   "YYYY-MM-DD",
            "request_type": "received" | "issued"
        }
    La ruta ejecuta el flujo completo (autenticación → solicitud → polling → descarga)
    e importa automáticamente los XMLs descargados a la base de datos.
    """
    try:
        from sat_downloader import SatDownloader, SatConfigError
    except ImportError:
        return jsonify({"error": "Módulo sat_downloader no disponible. Instala las dependencias SAT."}), 500
    cleanup_stale_sat_jobs()

    data = request.get_json(force=True, silent=True) or {}
    date_from = (data.get("date_from") or "").strip()
    date_to   = (data.get("date_to")   or "").strip()
    request_type = (data.get("request_type") or "received").strip().lower()

    if not date_from or not date_to:
        return jsonify({"error": "Se requieren date_from y date_to en formato YYYY-MM-DD"}), 400
    if request_type not in ("received", "issued"):
        return jsonify({"error": "request_type debe ser 'received' o 'issued'"}), 400

    # Validar formato de fechas
    try:
        date_from_dt = datetime.strptime(date_from, "%Y-%m-%d").date()
        date_to_dt = datetime.strptime(date_to, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"error": "Formato de fecha inválido. Usar YYYY-MM-DD"}), 400

    today_dt = datetime.now().date()
    if date_to_dt > today_dt:
        date_to_dt = today_dt
        date_to = date_to_dt.isoformat()
    if date_from_dt > date_to_dt:
        return jsonify({"error": "La fecha inicial no puede ser posterior a la fecha final"}), 400

    resumable_request_id = None
    with db() as conn:
        resumable_job = conn.execute(
            """
            SELECT request_id, status, error_message
            FROM sat_download_jobs
            WHERE request_type = ?
              AND date_from = ?
              AND date_to = ?
              AND request_id IS NOT NULL
              AND TRIM(request_id) <> ''
              AND (
                  status IN ('REQUESTED', 'VERIFYING')
                  OR (
                      status = 'ERROR'
                      AND COALESCE(error_message, '') LIKE 'Error verificando estado: Se agotaron los %'
                  )
              )
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (request_type, date_from, date_to),
        ).fetchone()
    if resumable_job:
        resumable_request_id = str(resumable_job["request_id"] or "").strip() or None

    if not sat_download_lock.acquire(blocking=False):
        return jsonify({"error": "Ya hay una descarga SAT en proceso. Espera a que termine antes de iniciar otra.", "busy": True}), 409

    job_id = str(uuid.uuid4())
    with db() as conn:
        conn.execute(
            """
            INSERT INTO sat_download_jobs
                (id, request_type, date_from, date_to, status, request_id, progress_message, created_at)
            VALUES (?, ?, ?, ?, 'PROCESSING', ?, ?, ?)
            """,
            (
                job_id,
                request_type,
                date_from,
                date_to,
                resumable_request_id,
                (
                    "Reanudando solicitud SAT existente."
                    if resumable_request_id
                    else "Preparando solicitud SAT."
                ),
                now(),
            ),
        )

    def _worker():
        def update_job(**fields):
            if not fields:
                return
            fields["last_checked_at"] = now()
            assignments = ", ".join(f"{key}=?" for key in fields)
            values = list(fields.values()) + [job_id]
            with db() as conn:
                conn.execute(f"UPDATE sat_download_jobs SET {assignments} WHERE id=?", values)

        def progress(event):
            stage = event.get("stage")
            if stage == "connecting":
                update_job(status="CONNECTING", progress_message=event.get("message") or "Conectando con SAT.")
            elif stage == "requested":
                update_job(
                    status="REQUESTED",
                    request_id=event.get("request_id"),
                    progress_message=event.get("message") or "Solicitud aceptada por SAT.",
                )
            elif stage == "verify":
                packages_count = int(event.get("packages_count") or 0)
                cfdis_count = int(event.get("cfdis_count") or 0)
                update_job(
                    status="VERIFYING",
                    packages_count=packages_count,
                    cfdis_count=cfdis_count,
                    progress_message=f"Verificando solicitud SAT. Intento {event.get('attempt', '-')}. CFDIs detectados: {cfdis_count}.",
                )
            elif stage == "verified":
                update_job(
                    status="DOWNLOADING" if int(event.get("packages_count") or 0) else "VERIFYING",
                    packages_count=int(event.get("packages_count") or 0),
                    cfdis_count=int(event.get("cfdis_count") or 0),
                    progress_message=event.get("message") or "Solicitud verificada por SAT.",
                )
            elif stage == "downloading":
                update_job(status="DOWNLOADING", progress_message=event.get("message") or "Descargando paquete SAT.")
            elif stage == "package_done":
                update_job(progress_message=event.get("message") or "Paquete SAT procesado.")

        try:
            downloader = SatDownloader()
            result = downloader.execute_full_flow(
                date_from,
                date_to,
                request_type,
                progress_callback=progress,
                existing_request_id=resumable_request_id,
            )
            if result["status"] == "error":
                update_job(
                    status="ERROR",
                    request_id=result.get("request_id"),
                    error_message=result.get("error"),
                    progress_message=result.get("error") or "Error en descarga SAT.",
                    completed_at=now(),
                )
                return

            xmls_imported = 0
            import_errors = []
            if result.get("xmls"):
                update_job(status="IMPORTING", progress_message=f"Importando {len(result.get('xmls', []))} XMLs descargados.")
            for xml_item in result.get("xmls", []):
                try:
                    parsed = save_invoice(xml_item["content"], xml_item["filename"])
                    xmls_imported += 1
                    update_job(xmls_imported=xmls_imported, progress_message=f"Importando facturas SAT: {xmls_imported} procesadas.")
                    with db() as conn:
                        conn.execute(
                            """
                            INSERT INTO sat_invoice_repository (
                                invoice_uuid, last_job_id, request_type, date_from, date_to, sat_downloaded_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(invoice_uuid) DO UPDATE SET
                                last_job_id=excluded.last_job_id,
                                request_type=excluded.request_type,
                                date_from=excluded.date_from,
                                date_to=excluded.date_to,
                                sat_downloaded_at=excluded.sat_downloaded_at,
                                updated_at=excluded.updated_at
                            """,
                            (
                                parsed["uuid"],
                                job_id,
                                request_type,
                                date_from,
                                date_to,
                                now(),
                                now(),
                            ),
                        )
                except Exception as exc:
                    import_errors.append({"file": xml_item["filename"], "error": str(exc)})

            recovered_existing_xmls = 0
            if (
                xmls_imported == 0
                and int(result.get("packages_count") or 0) > 0
                and result.get("download_errors")
            ):
                with db() as conn:
                    recovered_existing_xmls = int(
                        conn.execute(
                            """
                            SELECT COUNT(*)
                            FROM sat_invoice_repository
                            WHERE request_type = ?
                              AND date_from = ?
                              AND date_to = ?
                            """,
                            (request_type, date_from, date_to),
                        ).fetchone()[0]
                    )
                if recovered_existing_xmls > 0:
                    xmls_imported = recovered_existing_xmls

            if xmls_imported > 0:
                run_global_reconciliation()

            final_status = "COMPLETED" if result["status"] != "no_data" else "NO_DATA"
            final_message = (
                f"Descarga SAT completada. Facturas importadas: {xmls_imported}."
                if final_status == "COMPLETED"
                else "El SAT no encontró facturas para el rango solicitado."
            )
            final_error_message = None
            if recovered_existing_xmls > 0:
                final_message = f"Paquete SAT ya descargado previamente. Facturas disponibles: {xmls_imported}."
            elif int(result.get("packages_count") or 0) > 0 and xmls_imported == 0 and result.get("download_errors"):
                final_status = "ERROR"
                final_error_message = "; ".join(
                    f"{item.get('package_id')}: {item.get('error')}"
                    for item in result.get("download_errors", [])
                )[:2000]
                final_message = final_error_message or "No fue posible descargar los paquetes SAT."
            with db() as conn:
                conn.execute(
                    """
                    UPDATE sat_download_jobs
                    SET status=?, request_id=?, packages_count=?, xmls_imported=?, progress_message=?, error_message=?, completed_at=?
                    WHERE id=?
                    """,
                    (
                        final_status,
                        result.get("request_id"),
                        result["packages_count"],
                        xmls_imported,
                        final_message,
                        final_error_message,
                        now(),
                        job_id,
                    ),
                )
        except SatConfigError as exc:
            update_job(status="ERROR", error_message=str(exc), progress_message=str(exc), completed_at=now())
        except Exception as exc:
            update_job(status="ERROR", error_message=str(exc), progress_message=str(exc), completed_at=now())
        finally:
            sat_download_lock.release()

    Thread(target=_worker, daemon=True).start()
    return jsonify({
        "ok": True,
        "job_id": job_id,
        "status": "PROCESSING",
        "message": "Descarga SAT encolada. El proceso continúa en segundo plano y puedes revisar el estado en el historial.",
    }), 202


@app.route("/api/sat/jobs")
@require_api_key
def sat_jobs():
    """Retorna el historial de trabajos de descarga SAT (más recientes primero)."""
    cleanup_stale_sat_jobs()
    with db() as conn:
        rows = conn.execute(
            """
            SELECT id, request_type, date_from, date_to, status,
                   request_id, packages_count, xmls_imported,
                   cfdis_count, progress_message, last_checked_at,
                   error_message, created_at, completed_at
            FROM sat_download_jobs
            ORDER BY created_at DESC
            LIMIT 50
            """
        ).fetchall()
    return jsonify({"jobs": [dict(row) for row in rows]})


@app.route("/api/sat/jobs/<job_id>")
@require_api_key
def sat_job_detail(job_id):
    """Retorna el estado de un trabajo SAT específico."""
    with db() as conn:
        row = conn.execute(
            """
            SELECT id, request_type, date_from, date_to, status,
                   request_id, packages_count, xmls_imported,
                   cfdis_count, progress_message, last_checked_at,
                   error_message, created_at, completed_at
            FROM sat_download_jobs
            WHERE id = ?
            """,
            (job_id,),
        ).fetchone()
    if not row:
        return jsonify({"error": "Trabajo SAT no encontrado"}), 404
    return jsonify({"job": dict(row)})


@app.route("/api/sat/repository")
@require_api_key
def sat_repository():
    """Repositorio SAT por factura (fila única por UUID, actualizable)."""
    with db() as conn:
        rows = conn.execute(
            """
            SELECT
                repo.invoice_uuid,
                repo.last_job_id,
                repo.request_type,
                repo.date_from,
                repo.date_to,
                repo.sat_downloaded_at,
                repo.updated_at,
                inv.folio,
                inv.issued_at,
                inv.supplier_name,
                inv.supplier_rfc,
                inv.currency,
                inv.total,
                inv.filename
            FROM sat_invoice_repository repo
            JOIN invoices inv ON inv.uuid = repo.invoice_uuid
            ORDER BY COALESCE(repo.updated_at, repo.sat_downloaded_at, inv.created_at) DESC
            LIMIT 500
            """
        ).fetchall()
    invoices = []
    for row in rows:
        payload = build_invoice_document(row["invoice_uuid"]) or {}
        merged = dict(row)
        merged.update({
            "payment_method": payload.get("payment_method", "-"),
            "payment_method_code": payload.get("payment_method_code", ""),
            "payment_form": payload.get("payment_form", "-"),
            "payment_form_code": payload.get("payment_form_code", ""),
            "currency_label": payload.get("currency_label", row["currency"] or "MXN"),
            "invoice_type": payload.get("invoice_type", "Factura"),
        })
        invoices.append(merged)
    return jsonify({"invoices": invoices})


if __name__ == "__main__":
    # Production‑grade WSGI server (waitress) listening on localhost.
    from waitress import serve
    serve(app, host="127.0.0.1", port=int(os.getenv("PORT", "8000")))
