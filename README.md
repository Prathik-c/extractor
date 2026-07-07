# 🗂️ Extrator
### Calibration Certificate Data Extraction Pipeline

> Automatically extracts structured metadata from calibration certificate PDFs using a **locally hosted LLM (mistral:7b via Ollama)** and stores results in **PostgreSQL** and/or **MySQL** — fully offline, no API keys needed.

---

## 📋 Table of Contents
- [Overview](#overview)
- [How It Works](#how-it-works)
- [System Requirements](#system-requirements)
- [Installation](#installation)
- [Ollama Setup](#ollama-setup)
- [Database Setup](#database-setup)
- [Configuration](#configuration)
- [Usage](#usage)
- [Database Schema](#database-schema)
- [Viewing Data](#viewing-data)
- [Project Structure](#project-structure)
- [Troubleshooting](#troubleshooting)

---

## 🔍 Overview

Extrator scans a folder of calibration certificate PDFs, extracts key fields using semantic LLM inference, and pushes structured records into a local database. It handles varying label conventions across different calibration labs — matching fields by **meaning**, not exact label text.

**Key features:**
- 🤖 Local LLM inference via Ollama — no internet, no API costs
- 📄 Supports PDF, DOCX, and DOC input files
- 🗄️ Push to PostgreSQL, MySQL, or both simultaneously
- 🔁 Idempotent — re-running on the same file **updates** the row, never duplicates
- 🔗 Normalized schema — certificates and master equipment in separate linked tables

---

## ⚙️ How It Works

```
PDF / DOCX / DOC
       │
       ▼
 Text Extraction          ← pdfplumber / python-docx
       │
       ▼
 LLM Inference            ← mistral:7b via Ollama (local)
       │
       ▼
 JSON Field Extraction    ← 15+ structured fields
       │
       ▼
 Database Insert          ← PostgreSQL / MySQL / Both
```

1. **File Discovery** — Scans input path for supported file types
2. **Text Extraction** — Extracts raw text from up to 3 pages per PDF
3. **LLM Extraction** — Sends text to mistral:7b with a structured prompt; model returns JSON matched by semantic meaning
4. **Database Storage** — Upserts records using `ulr_no` as unique key

---

## 💻 System Requirements

| Requirement | Minimum |
|---|---|
| OS | Windows 10/11, Ubuntu 20.04+, macOS 12+ |
| Python | 3.10 or higher |
| RAM | 8 GB (16 GB recommended) |
| Disk | ~5 GB free (for Ollama model) |
| PostgreSQL | v14+ (optional) |
| MySQL | v8.0+ (optional) |
| Git | Any recent version |

---

## 🚀 Installation

### 1. Clone the Repository

```bash
git clone https://github.com/yourusername/extrator.git
cd extrator
```

### 2. Create a Virtual Environment (Recommended)

```bash
# Windows
python -m venv venv
venv\Scripts\activate

# Linux / macOS
python -m venv venv
source venv/bin/activate
```

### 3. Install Python Dependencies

```bash
pip install -r requirements.txt
```

**requirements.txt:**
```
pdfplumber>=0.9.0
python-docx>=0.8.11
requests>=2.28.0
psycopg2-binary>=2.9.0
mysql-connector-python>=8.0.0
openpyxl>=3.1.0
```

---

## 🦙 Ollama Setup

Ollama runs the LLM **locally** on your machine. No internet connection is needed after the initial model download.

### 1. Install Ollama

Download from **https://ollama.com/download** and run the installer.

### 2. Pull the Model

```bash
ollama pull mistral:7b
```

> ⚠️ This downloads ~4.1 GB. Run once — the model is cached and reused on every run.

### 3. Start Ollama

```bash
ollama serve
```

> ℹ️ Ollama must be running before you run the pipeline. It listens on `http://localhost:11434`. On Windows it may auto-start in the system tray after installation.

---

## 🗄️ Database Setup

### PostgreSQL

1. Download from https://www.postgresql.org/download/
2. During install, set a password for the `postgres` user
3. Open pgAdmin → right-click **Databases** → **Create** → **Database**
4. Name it `calibration_db`

> Tables are created **automatically** on first run.

### MySQL

1. Download from https://dev.mysql.com/downloads/mysql/
2. Install and set a password for the `root` user
3. The pipeline creates the database and tables **automatically** on first run

---

## 🔧 Configuration

Open `FileReader.py` and update the database credentials near the top of the file:

```python
postgres_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "calibration_db",
    "user": "postgres",
    "password": "your_postgres_password"   # ← change this
}

MYSQL_CONFIG = {
    "host": "localhost",
    "port": 3306,
    "database": "calibration_db",
    "user": "root",
    "password": "your_mysql_password"      # ← change this
}
```

---

## ▶️ Usage

```bash
# Single file → PostgreSQL (default)
python FileReader.py "path/to/certificate.pdf"

# Single file → MySQL
python FileReader.py "path/to/certificate.pdf" mysql

# Single file → Both databases
python FileReader.py "path/to/certificate.pdf" both

# Entire folder → PostgreSQL
python FileReader.py "path/to/calibration_folder" postgres

# Entire folder → MySQL
python FileReader.py "path/to/calibration_folder" mysql

# Entire folder → Both databases
python FileReader.py "path/to/calibration_folder" both
```

### Database Target Options

| Argument | Behaviour |
|---|---|
| `postgres` | Push to PostgreSQL only *(default if omitted)* |
| `mysql` | Push to MySQL only |
| `both` | Push to both databases in one run |

---

## 🗂️ Database Schema

### `certificates` table — one row per calibration certificate

| Column | Type | Description |
|---|---|---|
| `id` | SERIAL / INT | Auto-increment primary key |
| `file_name` | TEXT | Source filename |
| `lab_certificate_no` | TEXT | Lab's own certificate number |
| `ulr_no` | TEXT **UNIQUE** | Unique Lab Report no. (starts with `CC…`) |
| `calibration_date` | TEXT | Date calibration was performed |
| `issued_on` | TEXT | Date certificate was issued |
| `next_due_date` | TEXT | Next calibration due date |
| `instrument_type` | TEXT | Type of instrument calibrated |
| `instrument_id_no` | TEXT | Customer's asset/ID tag |
| `instrument_make` | TEXT | Manufacturer / brand |
| `instrument_serial_no` | TEXT | Serial number |
| `instrument_size_range` | TEXT | Size, range, or thread spec |
| `lab_id_no` | TEXT | Internal lab tracking ID |
| `customer_reference_no` | TEXT | DC / Challan reference number |
| `calibration_procedure` | TEXT | Procedure code / standard reference |
| `uncertainty_of_measurement` | TEXT | Uncertainty value with confidence level |
| `calibration_status` | TEXT | Overall pass/fail result |
| `status` | TEXT | Pipeline status (`success` / `llm error` / `no text`) |
| `created_at` | TIMESTAMP | Row creation timestamp |

### `master_equipment` table — one row per reference instrument

Linked to `certificates` via `certificate_id` (foreign key).

| Column | Description |
|---|---|
| `name` | Equipment name (e.g. Length Measuring Machine) |
| `id_no` | Lab's internal ID |
| `certificate_no` | Equipment's own calibration certificate number |
| `valid_upto` | Expiry date of equipment's calibration |
| `nabl_cert_no` | NABL accreditation number |

> 🔁 **Duplicate prevention:** `ulr_no` is the unique key. Running the pipeline on the same file twice **updates** the existing row — it never inserts a duplicate.

---

## 👁️ Viewing Data

### pgAdmin (PostgreSQL)

Navigate to: `Servers → PostgreSQL → Databases → calibration_db → Schemas → public → Tables`

Right-click `certificates` → **View/Edit Data → All Rows**

To view certificates with master equipment joined:

```sql
SELECT
    c.file_name,
    c.lab_certificate_no,
    c.instrument_type,
    c.calibration_date,
    c.next_due_date,
    c.calibration_status,
    m.name        AS equipment_name,
    m.id_no       AS equipment_id,
    m.certificate_no,
    m.valid_upto
FROM certificates c
LEFT JOIN master_equipment m ON m.certificate_id = c.id
ORDER BY c.file_name;
```

### MySQL Workbench

Connect to `localhost` → expand `calibration_db` → right-click `certificates` → **Select Rows**

---

## 📁 Project Structure

```
extrator/
├── FileReader.py        # Main pipeline script
├── requirements.txt     # Python dependencies
├── README.md            # This file
└── documents/           # Default input folder (put your PDFs here)
```

---

## 🛠️ Troubleshooting

| Problem | Solution |
|---|---|
| `Ollama not responding` | Make sure `ollama serve` is running. Check `http://localhost:11434` in browser. |
| `Invalid JSON returned` | Model produced malformed output. Re-run the file individually. |
| `Possibly scanned PDF` | PDF is a scanned image — text extraction will be poor. OCR not supported in this version. |
| `Unknown database` | MySQL service may not be running. Run `net start mysql80` (Windows). |
| `Connection refused` | Check PostgreSQL service is running and credentials in `postgres_CONFIG` are correct. |
| `Inserted: 0 / Skipped: all` | Check raw model output printed in terminal — likely a JSON formatting issue from the LLM. |

---

## 📄 License

MIT License — free to use, modify, and distribute.

---

<p align="center">Built with Python 🐍 · Ollama 🦙 · mistral:7b · PostgreSQL 🐘 · MySQL 🐬</p>