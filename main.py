import os
from datetime import datetime, date
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
import psycopg2
from psycopg2.extras import RealDictCursor

load_dotenv()

app = FastAPI()
templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")

# --- Database ---
def get_db():
    return psycopg2.connect(os.getenv("DATABASE_URL"), cursor_factory=RealDictCursor)

def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS expenses (
            id          SERIAL PRIMARY KEY,
            title       TEXT NOT NULL,
            amount      NUMERIC(12,2) NOT NULL,
            type        VARCHAR(10) NOT NULL CHECK (type IN ('income', 'expense')),
            category    VARCHAR(50) NOT NULL,
            note        TEXT,
            date        DATE NOT NULL DEFAULT CURRENT_DATE,
            created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    cur.close()
    conn.close()

init_db()

CATEGORIES = {
    "income":  ["Gaji", "Freelance", "Bisnis", "Investasi", "Lainnya"],
    "expense": ["Makan", "Transport", "Belanja", "Hiburan", "Kesehatan",
                "Pendidikan", "Tagihan", "Lainnya"]
}

# --- Routes ---

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")

@app.get("/api/transactions")
async def get_transactions(month: str = None):
    conn = get_db()
    cur  = conn.cursor()
    if month:
        cur.execute("""
            SELECT * FROM expenses
            WHERE TO_CHAR(date, 'YYYY-MM') = %s
            ORDER BY date DESC, created_at DESC
        """, (month,))
    else:
        cur.execute("SELECT * FROM expenses ORDER BY date DESC, created_at DESC LIMIT 50")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/api/summary")
async def get_summary(month: str = None):
    conn = get_db()
    cur  = conn.cursor()
    if month:
        cur.execute("""
            SELECT
                COALESCE(SUM(CASE WHEN type='income'  THEN amount END), 0) AS total_income,
                COALESCE(SUM(CASE WHEN type='expense' THEN amount END), 0) AS total_expense
            FROM expenses
            WHERE TO_CHAR(date, 'YYYY-MM') = %s
        """, (month,))
    else:
        cur.execute("""
            SELECT
                COALESCE(SUM(CASE WHEN type='income'  THEN amount END), 0) AS total_income,
                COALESCE(SUM(CASE WHEN type='expense' THEN amount END), 0) AS total_expense
            FROM expenses
        """)
    summary = dict(cur.fetchone())
    summary["balance"] = float(summary["total_income"]) - float(summary["total_expense"])

    # Per kategori
    if month:
        cur.execute("""
            SELECT category, type, SUM(amount) AS total
            FROM expenses
            WHERE TO_CHAR(date, 'YYYY-MM') = %s
            GROUP BY category, type
            ORDER BY total DESC
        """, (month,))
    else:
        cur.execute("""
            SELECT category, type, SUM(amount) AS total
            FROM expenses
            GROUP BY category, type
            ORDER BY total DESC
        """)
    categories = [dict(r) for r in cur.fetchall()]

    # Per hari (30 hari terakhir)
    cur.execute("""
        SELECT date, type, SUM(amount) AS total
        FROM expenses
        WHERE date >= CURRENT_DATE - INTERVAL '30 days'
        GROUP BY date, type
        ORDER BY date
    """)
    daily = [dict(r) for r in cur.fetchall()]

    cur.close()
    conn.close()
    return {
        "summary":    summary,
        "categories": categories,
        "daily":      daily
    }

@app.post("/api/transactions")
async def add_transaction(
    title:    str = Form(...),
    amount:   float = Form(...),
    type:     str = Form(...),
    category: str = Form(...),
    note:     str = Form(""),
    date:     str = Form(...)
):
    conn = get_db()
    cur  = conn.cursor()
    cur.execute("""
        INSERT INTO expenses (title, amount, type, category, note, date)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING *
    """, (title, amount, type, category, note, date))
    row = dict(cur.fetchone())
    conn.commit()
    cur.close()
    conn.close()
    return row

@app.delete("/api/transactions/{id}")
async def delete_transaction(id: int):
    conn = get_db()
    cur  = conn.cursor()
    cur.execute("DELETE FROM expenses WHERE id = %s RETURNING id", (id,))
    deleted = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    if not deleted:
        return JSONResponse(status_code=404, content={"error": "Tidak ditemukan"})
    return {"message": f"Transaksi #{id} dihapus"}

@app.get("/api/categories")
async def get_categories():
    return CATEGORIES

@app.get("/api/export")
async def export_csv(month: str = None):
    import csv, io
    conn = get_db()
    cur  = conn.cursor()
    if month:
        cur.execute("""
            SELECT date, title, type, category, amount, note
            FROM expenses
            WHERE TO_CHAR(date, 'YYYY-MM') = %s
            ORDER BY date DESC
        """, (month,))
    else:
        cur.execute("""
            SELECT date, title, type, category, amount, note
            FROM expenses ORDER BY date DESC
        """)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Tanggal", "Judul", "Tipe", "Kategori", "Nominal", "Catatan"])
    for r in rows:
        writer.writerow([r["date"], r["title"], r["type"],
                         r["category"], r["amount"], r["note"]])

    from fastapi.responses import StreamingResponse
    output.seek(0)
    filename = f"expense_{month or 'all'}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)