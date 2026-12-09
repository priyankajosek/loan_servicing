"""
Pankh Finance Ltd - Loan Servicing API

Run:   uvicorn main:app --reload
Docs:  http://127.0.0.1:8000/docs

Project layout:
    routes/    HTTP layer only - reads the request, calls a service, returns a response
    services/  business logic (no FastAPI code), also used by the chatbot's tools
    schemas/   Pydantic models for requests and responses
    rag/       RBI documents search (embeddings + Chroma)
"""

from fastapi import FastAPI

from database import init_db
from routes import auth, chat, loans

# Runs once when the server starts: creates the tables and sample data if they
# don't exist yet. Safe to run every time - it skips anything already there.
init_db()

app = FastAPI(title="Pankh Finance - Loan Servicing API")

# Each router is a group of related endpoints defined in routes/
app.include_router(auth.router)    # /auth/send-otp, /auth/verify-otp
app.include_router(loans.router)   # /me, /loans/...
app.include_router(chat.router)    # /chat, /chat/reset


@app.get("/")
def health():
    """Simple check that the server is running."""
    return {"status": "ok", "app": "Pankh Finance Loan Servicing"}
