from pathlib import Path
import io
import sqlite3
from flask import Flask, render_template, request
from werkzeug.exceptions import RequestEntityTooLarge
from pypdf import PdfReader
from scoring import calculate_score

BASE = Path(__file__).resolve().parent
DB = BASE / "recruiter.db"
app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=5 * 1024 * 1024, MAX_FORM_MEMORY_SIZE=256 * 1024, MAX_FORM_PARTS=10)
MAX_TEXT = 50_000

@app.after_request
def secure_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    return response

@app.errorhandler(RequestEntityTooLarge)
def too_large(error):
    return "Arquivo ou formulário excede o limite permitido.", 413


def init_db():
    with sqlite3.connect(DB) as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS analyses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            score REAL NOT NULL,
            semantic_score REAL NOT NULL,
            skill_score REAL NOT NULL,
            matched_skills TEXT,
            missing_skills TEXT
        )""")


def read_resume(file):
    if not file or not file.filename:
        return ""
    data = file.read()
    if file.filename.lower().endswith(".pdf"):
        if not data.startswith(b"%PDF-"):
            raise ValueError("PDF inválido.")
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted or len(reader.pages) > 20:
                raise ValueError("PDF protegido ou com mais de 20 páginas.")
            return "\n".join(page.extract_text() or "" for page in reader.pages)[:MAX_TEXT + 1]
        except Exception as exc:
            raise ValueError("Não foi possível ler o PDF.") from exc
    if not file.filename.lower().endswith(".txt"):
        raise ValueError("Envie apenas TXT ou PDF.")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("TXT deve estar em UTF-8.") from exc

@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    if request.method == "POST":
        resume_text = request.form.get("resume_text", "")
        try:
            uploaded = read_resume(request.files.get("resume_file"))
        except ValueError as exc:
            return str(exc), 400
        job = request.form.get("job_description", "")
        resume = (resume_text + "\n" + uploaded).strip()
        if not resume or not job.strip() or max(len(resume), len(job)) > MAX_TEXT:
            return "Informe currículo e vaga com até 50.000 caracteres cada.", 400
        result = calculate_score(resume, job)
        init_db()
        with sqlite3.connect(DB) as conn:
            conn.execute("""INSERT INTO analyses(score, semantic_score, skill_score, matched_skills, missing_skills)
                          VALUES (?, ?, ?, ?, ?)""",
                         (result["score"], result["semantic_score"], result["skill_score"],
                          ", ".join(result["matched"]), ", ".join(result["missing"])))
    return render_template("index.html", result=result)

if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", debug=False)
