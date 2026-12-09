"""
Pankh Finance Ltd - Loan Servicing API

Run:   uvicorn main:app --reload
Docs:  http://127.0.0.1:8000/docs
"""

from fastapi import FastAPI

from database import init_db
from routes import auth, chat, loans

init_db()  # creates tables + sample data on first run

app = FastAPI(title="Pankh Finance - Loan Servicing API")

app.include_router(auth.router)
app.include_router(loans.router)
app.include_router(chat.router)


@app.get("/")
def health():
    return {"status": "ok", "app": "Pankh Finance Loan Servicing"}
