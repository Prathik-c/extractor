import os
import json
import pdfplumber
import docx
import requests
import psycopg2
from datetime import datetime
import mysql.connector
from config import POSTGRES_PASSWORD, MYSQL_PASSWORD

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "mistral:7b"

postgres_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "calibration_db",
    "user": "postgres",
    "password": POSTGRES_PASSWORD
}

MYSQL_CONFIG = {
    "host": "localhost",
    "port": 3306,
    "database": "calibration_db",
    "user": "root",
    "password":  MYSQL_PASSWORD
}

PROMPT_TEMPLATE = """You are an information extraction system for calibration certificates.

Extract the following fields. Labels vary across documents — match by meaning.
Return ONLY valid JSON. Use null if not found. Use an empty array [] if no master equipment is listed.

{{
    "lab_certificate_no": "The lab's own certificate number for this job (e.g. PCL/25-26/0376-007, QIS/SC/26-27/06/053-016, NCS/0526/108/018)",
    "ulr_no": "Unique Laboratory Report number, always starts with 'CC' (e.g. CC210626000000121F)",
    "calibration_date": "Date calibration was performed (labels: CALIBRATED ON, Calibration Date)",
    "issued_on": "Date certificate was issued (labels: Issued On, ISSUED ON)",
    "next_due_date": "Next calibration due date (labels: NEXT CALIBRATION DUE ON, Next Calibration Date)",
    "instrument_type": "Type/name of the instrument being calibrated (e.g. PLUG GAUGE, EXTERNAL MICROMETER, Thread Ring Gauge)",
    "instrument_id_no": "Customer's own asset/ID tag for the instrument (labels: ID. NO., Customer ID No.)",
    "instrument_make": "Manufacturer/brand of the instrument (labels: MAKE, Make)",
    "instrument_serial_no": "Serial number of the instrument (labels: SR. NO., MFG. SR. NO., Sr. No.)",
    "instrument_size_range": "Size, range, or thread spec of the instrument (e.g. '23.000/23.200 mm', '0-25 mm', 'M45 x 1.5-6g')",
    "lab_id_no": "Internal lab tracking ID for the job (labels: LAB ID NO., LAB IDENTIFICATION NO.)",
    "customer_reference_no": "Customer's own DC/challan/reference number with date (labels: Customer's Ref., CUSTOMER's CHALLAN NO., CUSTOMERS REF. NO.)",
    "calibration_procedure": "Procedure code or standard reference used (labels: CALIBRATION PROCEDURE, REFERENCE STANDARD, REFERENCE DOCUMENT NO., CALIBRATION METHOD)",
    "uncertainty_of_measurement": "Stated uncertainty value with confidence level (e.g. '± 1.2 µm at 95% CL')",
    "master_equipment": [
        {{
            "name": "Name of the master/reference equipment",
            "id_no": "Lab's ID for the master equipment",
            "certificate_no": "Calibration certificate number of the master equipment itself",
            "valid_upto": "Validity/expiry date of the master equipment's own calibration",
            "nabl_cert_no": "NABL accreditation certificate number, if listed (sometimes called Traceability)"
        }}
    ],
    "calibration_status": "Overall pass/fail summary if stated (e.g. all REMARK fields are 'OK')"
}}

Document:

{text}
"""


def safe_str(val):
    """Flattens any list/dict into a clean string for storage."""
    if isinstance(val, list):
        parts = []
        for v in val:
            if v is None:
                continue
            parts.append(safe_str(v) if isinstance(v, (list, dict)) else str(v))
        return " | ".join(parts)
    if isinstance(val, dict):
        return json.dumps(val, ensure_ascii=False)
    return val


def extract_text_from_pdf(filepath):
    text = ""
    with pdfplumber.open(filepath) as pdf:
        for page in pdf.pages[:3]:
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"

    if len(text.strip()) < 50:
        print("Possibly scanned PDF — text extraction poor")

    return text.strip()


def extract_text_from_docx(filepath):
    doc = docx.Document(filepath)
    lines = []
    for para in doc.paragraphs[:80]:
        if para.text.strip():
            lines.append(para.text.strip())
    for table in doc.tables[:3]:
        for row in table.rows:
            for cell in row.cells:
                if cell.text.strip():
                    lines.append(cell.text.strip())
    return "\n".join(lines)


def get_text(filepath):
    ext = os.path.splitext(filepath)[1].lower()
    if ext == ".pdf":
        return extract_text_from_pdf(filepath)
    elif ext in [".docx", ".doc"]:
        return extract_text_from_docx(filepath)
    return None


def call_ollama(text):
    prompt = PROMPT_TEMPLATE.format(text=text[:3000])

    payload = {
        "model": MODEL,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {
            "temperature": 0,
            "num_predict": 800,
            "num_ctx": 4096
        }
    }

    raw = ""
    try:
        response = requests.post(OLLAMA_URL, json=payload, timeout=180)
        response.raise_for_status()

        data = response.json()
        raw = data.get("response", "").strip()

        print("\nRaw model output:")
        print(raw)

        return json.loads(raw)

    except json.JSONDecodeError:
        print("\nInvalid JSON returned:")
        print(raw)
        return {"error": "Invalid JSON"}

    except Exception as e:
        print("\nOLLAMA ERROR:")
        print(e)
        return {"error": str(e)}


EMPTY_FIELDS = {
    "lab_certificate_no": None,
    "ulr_no": None,
    "calibration_date": None,
    "issued_on": None,
    "next_due_date": None,
    "instrument_type": None,
    "instrument_id_no": None,
    "instrument_make": None,
    "instrument_serial_no": None,
    "instrument_size_range": None,
    "lab_id_no": None,
    "customer_reference_no": None,
    "calibration_procedure": None,
    "uncertainty_of_measurement": None,
    "calibration_status": None,
    "master_equipment": []
}


def process_folder(folder_path):
    supported = [".pdf", ".docx", ".doc"]
    results = []

    files = [f for f in os.listdir(folder_path)
             if os.path.splitext(f)[1].lower() in supported]

    print(f"Found {len(files)} files to process...\n")

    for i, filename in enumerate(files, 1):
        filepath = os.path.join(folder_path, filename)
        print(f"[{i}/{len(files)}] Processing: {filename}")

        text = get_text(filepath)
        if not text:
            print(f"Could not extract text from {filename}")
            results.append({"file_name": filename, "status": "no text", **EMPTY_FIELDS})
            continue

        metadata = call_ollama(text)

        if "error" in metadata:
            print(f"LLM error: {metadata['error']}")
            results.append({"file_name": filename, "status": "llm error", **EMPTY_FIELDS})
            continue

        print(f"Extracted: {metadata}")

        # Normalize master_equipment: must be a list of dicts
        raw_equipment = metadata.get("master_equipment") or []
        if isinstance(raw_equipment, dict):
            raw_equipment = [raw_equipment]
        master_equipment = []
        for eq in raw_equipment:
            if not isinstance(eq, dict):
                continue
            master_equipment.append({
                "name": safe_str(eq.get("name")),
                "id_no": safe_str(eq.get("id_no")),
                "certificate_no": safe_str(eq.get("certificate_no")),
                "valid_upto": safe_str(eq.get("valid_upto")),
                "nabl_cert_no": safe_str(eq.get("nabl_cert_no")),
            })

        results.append({
            "file_name": filename,
            "lab_certificate_no": safe_str(metadata.get("lab_certificate_no")),
            "ulr_no": safe_str(metadata.get("ulr_no")),
            "calibration_date": safe_str(metadata.get("calibration_date")),
            "issued_on": safe_str(metadata.get("issued_on")),
            "next_due_date": safe_str(metadata.get("next_due_date")),
            "instrument_type": safe_str(metadata.get("instrument_type")),
            "instrument_id_no": safe_str(metadata.get("instrument_id_no")),
            "instrument_make": safe_str(metadata.get("instrument_make")),
            "instrument_serial_no": safe_str(metadata.get("instrument_serial_no")),
            "instrument_size_range": safe_str(metadata.get("instrument_size_range")),
            "lab_id_no": safe_str(metadata.get("lab_id_no")),
            "customer_reference_no": safe_str(metadata.get("customer_reference_no")),
            "calibration_procedure": safe_str(metadata.get("calibration_procedure")),
            "uncertainty_of_measurement": safe_str(metadata.get("uncertainty_of_measurement")),
            "calibration_status": safe_str(metadata.get("calibration_status")),
            "master_equipment": master_equipment,
            "status": "success"
        })

    return results


def init_db():
    conn = psycopg2.connect(**postgres_CONFIG)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS certificates (
            id SERIAL PRIMARY KEY,
            file_name TEXT,
            lab_certificate_no TEXT,
            ulr_no TEXT UNIQUE,
            calibration_date TEXT,
            issued_on TEXT,
            next_due_date TEXT,
            instrument_type TEXT,
            instrument_id_no TEXT,
            instrument_make TEXT,
            instrument_serial_no TEXT,
            instrument_size_range TEXT,
            lab_id_no TEXT,
            customer_reference_no TEXT,
            calibration_procedure TEXT,
            uncertainty_of_measurement TEXT,
            calibration_status TEXT,
            status TEXT,
            created_at TIMESTAMP DEFAULT NOW()
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS master_equipment (
            id SERIAL PRIMARY KEY,
            certificate_id INTEGER REFERENCES certificates(id) ON DELETE CASCADE,
            name TEXT,
            id_no TEXT,
            certificate_no TEXT,
            valid_upto TEXT,
            nabl_cert_no TEXT
        );
    """)

    conn.commit()
    cur.close()
    conn.close()
    print("Tables ready.")


def export_to_postgres(results):
    conn = psycopg2.connect(**postgres_CONFIG)
    cur = conn.cursor()

    inserted, skipped = 0, 0

    for r in results:
        # Rows with no ULR (failed extractions) still get logged, just without dedup
        ulr = r.get("ulr_no")

        try:
            if ulr:
                cur.execute("""
                    INSERT INTO certificates (
                        file_name, lab_certificate_no, ulr_no, calibration_date,
                        issued_on, next_due_date, instrument_type, instrument_id_no,
                        instrument_make, instrument_serial_no, instrument_size_range,
                        lab_id_no, customer_reference_no, calibration_procedure,
                        uncertainty_of_measurement, calibration_status, status
                    ) VALUES (
                        %(file_name)s, %(lab_certificate_no)s, %(ulr_no)s, %(calibration_date)s,
                        %(issued_on)s, %(next_due_date)s, %(instrument_type)s, %(instrument_id_no)s,
                        %(instrument_make)s, %(instrument_serial_no)s, %(instrument_size_range)s,
                        %(lab_id_no)s, %(customer_reference_no)s, %(calibration_procedure)s,
                        %(uncertainty_of_measurement)s, %(calibration_status)s, %(status)s
                    )
                    ON CONFLICT (ulr_no) DO UPDATE SET
                        lab_certificate_no = EXCLUDED.lab_certificate_no,
                        calibration_date = EXCLUDED.calibration_date,
                        next_due_date = EXCLUDED.next_due_date,
                        status = EXCLUDED.status
                    RETURNING id;
                """, r)
            else:
                cur.execute("""
                    INSERT INTO certificates (
                        file_name, lab_certificate_no, ulr_no, calibration_date,
                        issued_on, next_due_date, instrument_type, instrument_id_no,
                        instrument_make, instrument_serial_no, instrument_size_range,
                        lab_id_no, customer_reference_no, calibration_procedure,
                        uncertainty_of_measurement, calibration_status, status
                    ) VALUES (
                        %(file_name)s, %(lab_certificate_no)s, %(ulr_no)s, %(calibration_date)s,
                        %(issued_on)s, %(next_due_date)s, %(instrument_type)s, %(instrument_id_no)s,
                        %(instrument_make)s, %(instrument_serial_no)s, %(instrument_size_range)s,
                        %(lab_id_no)s, %(customer_reference_no)s, %(calibration_procedure)s,
                        %(uncertainty_of_measurement)s, %(calibration_status)s, %(status)s
                    )
                    RETURNING id;
                """, r)

            certificate_id = cur.fetchone()[0]

            # Clear old equipment rows on update, then re-insert fresh
            cur.execute("DELETE FROM master_equipment WHERE certificate_id = %s", (certificate_id,))

            for eq in r.get("master_equipment", []) or []:
                cur.execute("""
                    INSERT INTO master_equipment
                    (certificate_id, name, id_no, certificate_no, valid_upto, nabl_cert_no)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (
                    certificate_id,
                    eq.get("name"),
                    eq.get("id_no"),
                    eq.get("certificate_no"),
                    eq.get("valid_upto"),
                    eq.get("nabl_cert_no")
                ))

            conn.commit()
            inserted += 1

        except Exception as e:
            print(f"Failed to insert {r.get('file_name')}: {e}")
            skipped += 1
            conn.rollback()

    cur.close()
    conn.close()
    print(f"\nInserted/updated: {inserted} | Skipped: {skipped}")

def init_mysql():
    conn = mysql.connector.connect(**MYSQL_CONFIG)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS certificates (
            id INT AUTO_INCREMENT PRIMARY KEY,
            file_name TEXT,
            lab_certificate_no TEXT,
            ulr_no VARCHAR(100) UNIQUE,
            calibration_date TEXT,
            issued_on TEXT,
            next_due_date TEXT,
            instrument_type TEXT,
            instrument_id_no TEXT,
            instrument_make TEXT,
            instrument_serial_no TEXT,
            instrument_size_range TEXT,
            lab_id_no TEXT,
            customer_reference_no TEXT,
            calibration_procedure TEXT,
            uncertainty_of_measurement TEXT,
            calibration_status TEXT,
            status TEXT,
            created_at TIMESTAMP DEFAULT NOW()
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS master_equipment (
            id INT AUTO_INCREMENT PRIMARY KEY,
            certificate_id INT,
            name TEXT,
            id_no TEXT,
            certificate_no TEXT,
            valid_upto TEXT,
            nabl_cert_no TEXT,
            FOREIGN KEY (certificate_id) REFERENCES certificates(id) ON DELETE CASCADE
        );
    """)

    conn.commit()
    cur.close()
    conn.close()
    print(" MySQL tables ready.")


def export_to_mysql(results):
    conn = mysql.connector.connect(**MYSQL_CONFIG)
    cur = conn.cursor()

    inserted, skipped = 0, 0

    for r in results:
        ulr = r.get("ulr_no")

        # Build a clean flat tuple — no lists, no dicts
        values = (
            r.get("file_name"),
            r.get("lab_certificate_no"),
            r.get("ulr_no"),
            r.get("calibration_date"),
            r.get("issued_on"),
            r.get("next_due_date"),
            r.get("instrument_type"),
            r.get("instrument_id_no"),
            r.get("instrument_make"),
            r.get("instrument_serial_no"),
            r.get("instrument_size_range"),
            r.get("lab_id_no"),
            r.get("customer_reference_no"),
            r.get("calibration_procedure"),
            r.get("uncertainty_of_measurement"),
            r.get("calibration_status"),
            r.get("status"),
        )

        try:
            if ulr:
                cur.execute("""
                    INSERT INTO certificates (
                        file_name, lab_certificate_no, ulr_no, calibration_date,
                        issued_on, next_due_date, instrument_type, instrument_id_no,
                        instrument_make, instrument_serial_no, instrument_size_range,
                        lab_id_no, customer_reference_no, calibration_procedure,
                        uncertainty_of_measurement, calibration_status, status
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        lab_certificate_no = VALUES(lab_certificate_no),
                        calibration_date   = VALUES(calibration_date),
                        next_due_date      = VALUES(next_due_date),
                        status             = VALUES(status);
                """, values)
            else:
                cur.execute("""
                    INSERT INTO certificates (
                        file_name, lab_certificate_no, ulr_no, calibration_date,
                        issued_on, next_due_date, instrument_type, instrument_id_no,
                        instrument_make, instrument_serial_no, instrument_size_range,
                        lab_id_no, customer_reference_no, calibration_procedure,
                        uncertainty_of_measurement, calibration_status, status
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, values)

            certificate_id = cur.lastrowid

            # Clear old equipment rows then re-insert
            cur.execute(
                "DELETE FROM master_equipment WHERE certificate_id = %s",
                (certificate_id,)
            )

            for eq in r.get("master_equipment", []) or []:
                cur.execute("""
                    INSERT INTO master_equipment
                    (certificate_id, name, id_no, certificate_no, valid_upto, nabl_cert_no)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (
                    certificate_id,
                    eq.get("name"),
                    eq.get("id_no"),
                    eq.get("certificate_no"),
                    eq.get("valid_upto"),
                    eq.get("nabl_cert_no")
                ))

            conn.commit()
            inserted += 1

        except Exception as e:
            print(f"  Failed to insert {r.get('file_name')}: {e}")
            skipped += 1
            conn.rollback()

    cur.close()
    conn.close()
    print(f"\n MySQL — Inserted/updated: {inserted} | Skipped: {skipped}")

    
if __name__ == "__main__":
    import sys

    path = sys.argv[1] if len(sys.argv) > 1 else "./documents"
    db_target = sys.argv[2] if len(sys.argv) > 2 else "postgres"

    if os.path.isfile(path):
        supported = [".pdf", ".docx", ".doc"]
        ext = os.path.splitext(path)[1].lower()
        if ext not in supported:
            print(f"Unsupported file type: {ext}")
            sys.exit(1)
        filename = os.path.basename(path)
        print(f"Single file mode: {filename}\n")
        text = get_text(path)
        if not text:
            print(" Could not extract text.")
            sys.exit(1)
        metadata = call_ollama(text)
        if "error" in metadata:
            print(f" LLM error: {metadata['error']}")
            sys.exit(1)
        raw_equipment = metadata.get("master_equipment") or []
        if isinstance(raw_equipment, dict):
            raw_equipment = [raw_equipment]
        master_equipment = [
            {
                "name": safe_str(eq.get("name")),
                "id_no": safe_str(eq.get("id_no")),
                "certificate_no": safe_str(eq.get("certificate_no")),
                "valid_upto": safe_str(eq.get("valid_upto")),
                "nabl_cert_no": safe_str(eq.get("nabl_cert_no")),
            }
            for eq in raw_equipment if isinstance(eq, dict)
        ]
        results = [{
            "file_name": filename,
            "lab_certificate_no": safe_str(metadata.get("lab_certificate_no")),
            "ulr_no": safe_str(metadata.get("ulr_no")),
            "calibration_date": safe_str(metadata.get("calibration_date")),
            "issued_on": safe_str(metadata.get("issued_on")),
            "next_due_date": safe_str(metadata.get("next_due_date")),
            "instrument_type": safe_str(metadata.get("instrument_type")),
            "instrument_id_no": safe_str(metadata.get("instrument_id_no")),
            "instrument_make": safe_str(metadata.get("instrument_make")),
            "instrument_serial_no": safe_str(metadata.get("instrument_serial_no")),
            "instrument_size_range": safe_str(metadata.get("instrument_size_range")),
            "lab_id_no": safe_str(metadata.get("lab_id_no")),
            "customer_reference_no": safe_str(metadata.get("customer_reference_no")),
            "calibration_procedure": safe_str(metadata.get("calibration_procedure")),
            "uncertainty_of_measurement": safe_str(metadata.get("uncertainty_of_measurement")),
            "calibration_status": safe_str(metadata.get("calibration_status")),
            "master_equipment": master_equipment,
            "status": "success"
        }]

    elif os.path.isdir(path):
        results = process_folder(path)

    else:
        print(f"Path not found: {path}")
        sys.exit(1)

    # push to selected database
    if db_target == "mysql":
        print("\n Target: MySQL")
        init_mysql()
        export_to_mysql(results)
    elif db_target == "both":
        print("\n Target: PostgreSQL + MySQL")
        init_db()
        export_to_postgres(results)
        init_mysql()
        export_to_mysql(results)
    else:
        print("\n Target: PostgreSQL")
        init_db()
        export_to_postgres(results)