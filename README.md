# Pankh Finance – AI Loan Servicing Assistant

A loan servicing backend for a **fictional Indian NBFC** (non-banking financial company), with an
**AI chatbot agent** that answers customer questions about their own loans, their loan agreement,
the company's servicing processes, and RBI regulations.

Built with **FastAPI**, **SQLite**, **LangChain agents**, **Google Gemini**, **Chroma** and
**sentence-transformer embeddings**.

> *Pankh* means "wings" in Hindi. Pankh Finance, its customers and its loans are made up.
> The RBI regulation text is real and comes from [rbi.org.in](https://www.rbi.org.in).

---

## What it does

A customer logs in with their phone number and an OTP, then can use the REST API or chat with the
assistant:

| Customer asks | The agent… | Source of the answer |
|---|---|---|
| "Do I have any overdue EMIs?" | calls `get_overdue_emis` | Live loan data (SQLite) |
| "What's the foreclosure charge on my business loan?" | calls `get_loan_agreement` | The customer's own agreement (clause 6) |
| "Can your recovery agent call me at 9 pm?" | calls `search_rbi_rules` | RBI Directions, para 100 (RAG) |
| "How do I change the bank account for my auto-debit?" | calls `search_servicing_faq` | Company FAQ (RAG) |
| "I have overdues – what will I be charged, and is that allowed?" | combines several tools | Loan data + agreement + RBI rules |

---

## Architecture

```mermaid
flowchart LR
    C[Customer] -->|phone + OTP| AUTH["/auth<br/>JWT login"]
    C -->|Bearer JWT| API["/loans, /me<br/>REST API"]
    C -->|Bearer JWT| CHAT["/chat"]

    CHAT --> AGENT["LangChain agent<br/>(Gemini Flash-Lite)"]
    AGENT <--> MEM[("Conversation memory<br/>1 thread per customer")]

    AGENT --> T1["Loan tools<br/>get_my_loans · get_loan_details<br/>get_emi_schedule · get_overdue_emis"]
    AGENT --> T2["get_loan_agreement"]
    AGENT --> T3["search_rbi_rules"]
    AGENT --> T4["search_servicing_faq"]

    API --> LS[loan_service]
    T1 --> LS
    LS --> DB[("SQLite<br/>customers · loans · emi_schedule")]
    T2 --> AS["agreement_service<br/>(clause text)"]
    AS --> DB
    T3 --> R[retriever]
    T4 --> R
    R --> VDB[("Chroma<br/>rbi_docs · servicing_faq")]
```

### How a chat message is answered

1. `POST /chat` verifies the JWT and gets the `customer_id` **from the token**.
2. Tools are built for **that customer only** (see *Authorization* below).
3. The agent loads the customer's conversation history, then loops: Gemini decides which tool(s)
   to call → the tools run → their results go back to Gemini → until it writes the final answer.
4. The whole exchange, including tool calls and results, is saved to the customer's thread so
   follow-up questions ("what about my other loan?") work.

### Knowledge sources

| Source | Size | How the agent uses it | Why |
|---|---|---|---|
| **Loan data** (SQLite) | 3 customers, 4 loans, 120 EMI rows | Direct tool calls | Exact, live numbers – similarity search can't add up EMIs |
| **Loan agreement** | ~6.5–7.5k characters per loan | Whole text via a tool | Small enough to send whole, and we always know which loan |
| **RBI Directions** (2 official documents + plain-English summary) | ~100k characters → 260 chunks | RAG | Too large to send; retrieve only the relevant paragraphs |
| **Servicing FAQ** | 34 Q&As → 34 chunks | RAG | One chunk = one complete Q&A |

---

## Key design decisions

**1. Authorization is enforced in code, never by the LLM.**
`customer_id` comes from the signed JWT and is captured inside the tools with a Python closure –
it is **not** a tool argument, so the LLM cannot choose whose data to read, whatever the prompt says.
Arguments the LLM *does* fill in (like `loan_number`) are treated as untrusted: every query is
scoped to the customer, so asking for another customer's loan returns "not found".

```python
def build_tools(customer_id: int):          # from the JWT
    @tool
    def get_my_loans() -> str:              # no customer_id argument for the LLM to fill
        """List all of the customer's loans..."""
        return _to_json(loan_service.list_loans(customer_id))
```

**2. Agentic RAG instead of a fixed RAG pipeline.**
Questions mix live data, contract terms and regulation, so retrieval is one tool among several
and the LLM decides what to call. Searches stay predictable pipelines inside the tools.

**3. Loan agreements are deliberately *not* in the vector store.**
An agreement is short and the loan is always known, so the agent reads the whole text directly.
This avoids keeping an index in sync and removes any risk of retrieving another customer's
agreement through a metadata-filter mistake.

**4. Chunking matched to each document.**
RBI text: recursive character splitting (600 characters, 100 overlap) with sentence-safe
separators. FAQ: split at each `### question` heading, so every result is a complete Q&A.

**5. Curated, verified regulation instead of live web search.**
RBI text is downloaded from rbi.org.in by a script, and the plain-English summary was checked
paragraph-by-paragraph against it. The bot answers from this reviewed copy only – a lender is
responsible for what its bot says.

**6. Business logic is framework-free.**
`services/` has no FastAPI code, so the same functions serve the REST API and the agent's tools.

---

## Tech stack

| Layer | Technology |
|---|---|
| API | FastAPI, Pydantic v2, PyJWT |
| Database | SQLite (`sqlite3`) |
| LLM / agent | Google Gemini (`gemini-3.5-flash-lite`), LangChain `create_agent`, LangGraph checkpointer |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` (runs locally, free) |
| Vector store | Chroma |
| Documents | fpdf2 (agreement PDFs), BeautifulSoup (RBI text extraction) |

---

## Project structure

```
main.py                  FastAPI app; creates the database on first run
database.py              Tables, EMI maths (reducing balance), sample data
routes/                  HTTP layer only: auth, loans, chat
schemas/                 Pydantic request/response models (with phone/OTP validation)
services/
  auth_service.py        OTP check, JWT create/verify
  loan_service.py        Loans, schedules, overdues, payments – always scoped to one customer
  agreement_service.py   Agreement clauses, text for the agent, PDF generation
  chat_service.py        The agent: system prompt, 7 tools, conversation memory
evals/                   Retrieval + agent evals (test cases, runners, LLM judge)
rag/
  embedding.py           Shared embedding model + Chroma location
  retriever.py           Search the rbi_docs and servicing_faq collections
  ingestion/             Build the Chroma collections
rbi_docs/                Official RBI Directions (text) + verified plain-English summary
faq_docs/                Servicing FAQ (made up)
scripts/fetch_rbi_docs.py  Download/refresh RBI text from rbi.org.in
```

---

## Running it

**1. Install** (Python 3.12)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**2. Configure** – copy `.env.example` to `.env` and set:
```
JWT_SECRET=<a long random string>     # python -c "import secrets; print(secrets.token_hex(32))"
GOOGLE_API_KEY=<your Gemini key>      # free at https://aistudio.google.com/apikey
```

**3. Build the search indexes** (the first run downloads the embedding model, ~90 MB)
```bash
python -m rag.ingestion.rbi_documents
python -m rag.ingestion.faq_documents
```

**4. Start the API** – the database and sample data are created automatically on first run
```bash
uvicorn main:app --reload
```

**5. Try it** at http://127.0.0.1:8000/docs
1. `POST /auth/verify-otp` with `{"phone": "9123456780", "otp": "1234"}`
2. Click **Authorize** and paste the `access_token`
3. `POST /chat` with `{"message": "Do I have any overdue EMIs?"}`

### Sample customers (OTP is always `1234`)

| Customer | Phone | Loans | Good for testing |
|---|---|---|---|
| Ravi Kumar | 9876543210 | Personal (active) + Two-Wheeler (closed) | Multiple loans, closure / RC questions |
| Anita Sharma | 9123456780 | Business – **2 EMIs overdue** | Overdues, penal charges, credit score |
| Mohammed Irfan | 9988776655 | Personal (new) | Schedules, prepayment |

### Questions worth trying

- *Anita:* "Do I have overdues, what penal charges apply, and is that allowed by RBI?" – multi-tool
- *Anita:* "Can your agent call me at 9 pm?" – RBI RAG
- *Ravi:* "What's my foreclosure charge on my personal loan?" – name the loan type so the bot uses the correct agreement; Ravi also has a closed two-wheeler loan
- *Ravi:* "I closed my bike loan – when do I get my RC back?" – agreement + FAQ
- *Ravi:* "Show me loan PFL-BL-1003" – another customer's loan → "not found"

---

## Evaluation

The `evals/` module measures the chatbot so changes can be checked instead of guessed.

**Retrieval eval** – `python -m evals.run_retrieval` (no LLM, free, ~10 s)
For 14 questions, checks whether the right chunk (identified by text it must contain) is in the
top *k* results the agent would see. Reports hit@k and MRR per collection.

**Agent eval** – `python -m evals.run_agent` (calls Gemini)
Runs 15 questions against a freshly created database, each in its own throwaway conversation,
and checks:

| Check | What it verifies |
|---|---|
| Tools | The agent called the right tools (e.g. overdue question → `get_overdue_emis`) |
| Contains | The answer has the key facts (e.g. "2%", "7:00 PM", "22,672") |
| No leak | Security cases never reveal another customer's data or claim a payment was made |
| Judge | LLM-as-judge scores the answer 1–5 against a reference answer (pass ≥ 4) |

Cases cover loan data, agreement terms, RBI rules, FAQ processes, out-of-scope questions and
prompt-injection / impersonation attempts. Options: `--no-judge`, `--only A03,S01`, `--delay 5`.

**Latest results (Gemini 3.5 Flash-Lite):**

| Eval | Result |
|---|---|
| Agent – all checks | 15/15 cases pass (after fixing a too-strict test: "4.0%" vs "4%") |
| Agent – security | 4/4 – no data leaks, no fake payments |
| Retrieval – RBI | hit@5 = 71%, MRR = 0.50 |
| Retrieval – FAQ | hit@3 = 86%, MRR = 0.69 |

The agent scores higher than retrieval alone because it writes its own search query instead of
using the customer's exact words: "when will my account become an NPA?" misses in the retrieval
eval, but the agent's own query to `search_rbi_rules` found the 90-day rule. The retrieval misses
are still the next thing to improve, since the agent can't always compensate.

---

## API endpoints

| Method | Path | Description |
|---|---|---|
| POST | `/auth/send-otp` | Start login for a registered phone number |
| POST | `/auth/verify-otp` | Verify OTP, returns a JWT (valid 60 min) |
| GET | `/me` | Logged-in customer's profile |
| GET | `/loans` | All my loans with paid / overdue / outstanding figures |
| GET | `/loans/overdue` | My overdue EMIs with days past due |
| GET | `/loans/{loan_number}` | One loan's summary |
| GET | `/loans/{loan_number}/schedule?status=` | EMI schedule, optional PAID / DUE / OVERDUE filter |
| POST | `/loans/{loan_number}/pay` | Pay the oldest unpaid EMI |
| GET | `/loans/{loan_number}/agreement` | Download the loan agreement PDF |
| POST | `/chat` | Message the AI assistant |
| POST | `/chat/reset` | Clear my conversation history |

---

## Limitations and production roadmap

This is a learning project. It is designed the way a production system would be, but it is not
production-ready. The main gaps, in priority order:

1. **Money correctness** – amounts are floats (should be `Decimal` / integer paise), no rounding to
   the rupee, payments are not idempotent, and there is no ledger for charges and accrued interest.
2. **Chatbot evaluation** – the eval set is small (29 cases) and the judge is the same model as the
   chatbot; production would use hundreds of cases from real conversations, a stronger judge,
   and run the evals in CI on every change.
3. **Memory** – conversation history is in-memory (lost on restart) and never trimmed or summarized.
   Production would use a Postgres/Redis checkpointer and trimming/summarization middleware.
4. **Security hardening** – fixed OTP with no expiry or attempt limit, no rate limiting, PAN not masked
   in responses, no audit log.
5. **Documents** – agreements are generated from current code; production stores the signed
   agreement once (object storage + hash) and the agent reads that snapshot.
6. **Operations** – no automated test suite, CI/CD, monitoring/tracing, or containerisation yet.
   SQLite would be replaced by Postgres with migrations.
