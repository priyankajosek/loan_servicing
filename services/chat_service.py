"""
Loan servicing chatbot: a Gemini agent with tools for the customer's loans,
their loan agreement, and RBI rules (RAG).

Security: the tools are created per customer with customer_id fixed inside
them. The LLM never chooses whose data to read - it can only see the loans
of the logged-in customer.
"""
import json
import os
from datetime import date
from typing import Literal, Optional

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.memory import InMemorySaver

from rag.retriever import format_results, search_rbi_rules
from services import agreement_service, loan_service

load_dotenv()

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

# Keeps each customer's conversation history in memory (lost when the server restarts)
memory = InMemorySaver()

SYSTEM_PROMPT = """You are the customer support assistant of Pankh Finance Ltd, an NBFC in India.
You are chatting with {name}, a logged-in customer. Today's date is {today}.

How to answer:
- For the customer's loans, balances, EMIs, due dates and overdues, ALWAYS use the loan tools.
  Never guess or calculate numbers yourself when a tool can give them.
- For questions about their loan agreement (charges, foreclosure, penal charges, cooling-off,
  repossession, grievance redressal, etc.), use get_loan_agreement and quote the clause number.
- For RBI rules and customer rights, use search_rbi_rules and mention the source document.
- If the customer has more than one loan and it is unclear which one they mean, ask.
- Show amounts in rupees (Rs.), in Indian format.
- You can only see this customer's own loans. Never discuss other customers.
- You cannot make payments or change anything. For payments, tell the customer to use the
  "Pay EMI" option in the app.
- If the tools don't give you the answer, say you don't know and share customer care:
  1800-200-7265 or care@pankhfinance.example.
- Information about RBI rules is general information, not legal advice.
- Keep answers short, clear and friendly. Only help with Pankh Finance loan topics."""


def _to_json(data):
    """Pydantic model(s) -> JSON text for the LLM."""
    if isinstance(data, list):
        return json.dumps([item.model_dump(mode="json") for item in data])
    return data.model_dump_json()


def build_tools(customer_id: int):
    """Tools for ONE customer. customer_id comes from the JWT, never from the LLM."""

    @tool
    def get_my_loans() -> str:
        """List all of the customer's loans with status, EMI amount, EMIs paid / overdue /
        remaining, outstanding principal, overdue amount and next due date."""
        return _to_json(loan_service.list_loans(customer_id))

    @tool
    def get_loan_details(loan_number: str) -> str:
        """Get the summary of one loan, e.g. loan_number 'PFL-PL-1001'."""
        try:
            return _to_json(loan_service.get_loan(customer_id, loan_number))
        except loan_service.NotFoundError as e:
            return str(e)

    @tool
    def get_emi_schedule(loan_number: str,
                         status: Optional[Literal["PAID", "DUE", "OVERDUE"]] = None) -> str:
        """Get the EMI schedule of a loan: due date, EMI, principal and interest split,
        balance after each EMI, and status. Optionally filter by status."""
        try:
            return _to_json(loan_service.get_schedule(customer_id, loan_number, status))
        except loan_service.NotFoundError as e:
            return str(e)

    @tool
    def get_overdue_emis() -> str:
        """List all overdue (unpaid, past due date) EMIs across the customer's loans,
        with days past due."""
        overdues = loan_service.get_overdues(customer_id)
        return _to_json(overdues) if overdues else "No overdue EMIs."

    @tool
    def get_loan_agreement(loan_number: str) -> str:
        """Get the full text of the customer's loan agreement for one loan: loan details
        (fees, APR, dates) and all terms and conditions clauses."""
        try:
            loan_service.get_loan(customer_id, loan_number)  # ownership check
        except loan_service.NotFoundError as e:
            return str(e)
        return agreement_service.get_agreement_text(loan_number)

    @tool
    def search_rbi_rules_tool(query: str) -> str:
        """Search official RBI rules for NBFC loans: fair practices, penal charges,
        pre-payment charges, KFS, recovery agents, SMA / NPA classification, release of
        documents. Use a clear search query, e.g. 'NPA classification 90 days overdue'."""
        return format_results(search_rbi_rules(query, k=5))

    search_rbi_rules_tool.name = "search_rbi_rules"

    return [get_my_loans, get_loan_details, get_emi_schedule, get_overdue_emis,
            get_loan_agreement, search_rbi_rules_tool]


def chat(customer_id: int, message: str) -> str:
    customer = loan_service.get_customer(customer_id)

    agent = create_agent(
        model=ChatGoogleGenerativeAI(model=GEMINI_MODEL),
        tools=build_tools(customer_id),
        system_prompt=SYSTEM_PROMPT.format(name=customer.name, today=date.today().isoformat()),
        checkpointer=memory,
    )
    result = agent.invoke(
        {"messages": [{"role": "user", "content": message}]},
        config={"configurable": {"thread_id": f"customer-{customer_id}"}},
    )
    return result["messages"][-1].text


def reset_chat(customer_id: int):
    memory.delete_thread(f"customer-{customer_id}")
