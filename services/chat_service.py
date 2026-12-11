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

from rag.retriever import format_results, search_rbi_rules, search_servicing_faq
from services import agreement_service, loan_service

load_dotenv()   # loads GOOGLE_API_KEY (read automatically by ChatGoogleGenerativeAI) and GEMINI_MODEL

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

# Keeps each customer's conversation history in memory (lost when the server restarts).
# It is created ONCE for the whole app and shared by every agent we create, so history
# survives between requests. Each customer gets their own "thread" (see chat() below).
memory = InMemorySaver()

# Instructions the LLM sees before every conversation. {name} and {today} are filled in
# per request. Telling it the date matters - otherwise it can't judge "overdue" or "next month".
SYSTEM_PROMPT = """You are the customer support assistant of Pankh Finance Ltd, an NBFC in India.
You are chatting with {name}, a logged-in customer. Today's date is {today}.

How to answer:
- For the customer's loans, balances, EMIs, due dates and overdues, ALWAYS use the loan tools.
  Never guess or calculate numbers yourself when a tool can give them.
- For questions about their loan agreement (charges, foreclosure, penal charges, cooling-off,
  repossession, grievance redressal, etc.), use get_loan_agreement and quote the clause number.
- For how-to and process questions about Pankh Finance's services (paying EMIs, auto-debit /
  mandate changes, statements, NOC, certificates, updating contact details, waivers, credit
  score, financial difficulty, customer care hours, complaints), use search_servicing_faq.
  If the FAQ and the customer's loan agreement differ, the loan agreement applies.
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
    """Pydantic model(s) -> JSON text for the LLM. Tools must return text."""
    if isinstance(data, list):
        # mode="json" turns dates into "2026-10-15" strings that json.dumps can handle
        return json.dumps([item.model_dump(mode="json") for item in data])
    return data.model_dump_json()


def build_tools(customer_id: int):
    """Tools for ONE customer. customer_id comes from the JWT, never from the LLM.

    How tools work:
    - @tool turns a normal function into something the LLM can call.
    - The LLM reads each tool's NAME, DOCSTRING and ARGUMENTS to decide when to use it,
      so the docstrings below are instructions for the LLM - write them carefully.
    - The LLM only ever fills in the arguments (e.g. loan_number). customer_id is NOT an
      argument: these functions are defined inside build_tools, so they "remember" the
      customer_id passed in (a Python closure). The LLM has no way to change it.
    - On errors we RETURN a message instead of raising, so the LLM can read it and
      tell the customer (e.g. "Loan PFL-XX not found") instead of the whole chat failing.
    """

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

    # Literal[...] limits what the LLM may pass for status - it shows up as an enum in the
    # tool's schema, so the LLM can't invent a value like "LATE"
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
        # get_agreement_text() doesn't check who is asking, so check ownership first -
        # otherwise the LLM could be tricked into reading another customer's agreement
        try:
            loan_service.get_loan(customer_id, loan_number)
        except loan_service.NotFoundError as e:
            return str(e)
        return agreement_service.get_agreement_text(loan_number)

    # This is the RAG part: search the RBI documents in Chroma and return the top 5 chunks.
    # The function is named *_tool only because "search_rbi_rules" is already the name of
    # the imported retriever function; we rename the tool below so the LLM sees the short name.
    @tool
    def search_rbi_rules_tool(query: str) -> str:
        """Search official RBI rules for NBFC loans: fair practices, penal charges,
        pre-payment charges, KFS, recovery agents, SMA / NPA classification, release of
        documents. Use a clear search query, e.g. 'NPA classification 90 days overdue'."""
        return format_results(search_rbi_rules(query, k=5))

    search_rbi_rules_tool.name = "search_rbi_rules"

    # RAG over Pankh Finance's own servicing FAQ (a separate Chroma collection).
    # Same naming trick as above: the imported retriever function already has the short name.
    @tool
    def search_servicing_faq_tool(query: str) -> str:
        """Search Pankh Finance's customer servicing FAQ: how to pay EMIs, failed auto-debit,
        changing the NACH mandate / bank account, charges and waivers, foreclosure and
        part-prepayment process, statements, NOC and RC hypothecation removal, updating mobile /
        email / address, credit score, financial difficulty, customer care hours, complaints
        and escalation. Use a clear search query, e.g. 'change auto debit bank account'."""
        return format_results(search_servicing_faq(query, k=3))

    search_servicing_faq_tool.name = "search_servicing_faq"

    return [get_my_loans, get_loan_details, get_emi_schedule, get_overdue_emis,
            get_loan_agreement, search_rbi_rules_tool, search_servicing_faq_tool]


def chat(customer_id: int, message: str) -> str:
    """Send one message to the agent and return its reply (used by POST /chat)."""
    return run_agent(customer_id, message)["reply"]


def run_agent(customer_id: int, message: str, thread_id: str | None = None) -> dict:
    """Send one message to the agent. Returns the reply AND the names of the tools the
    agent called for this message - the evals (evals/run_agent.py) need both.

    thread_id defaults to the customer's own conversation; evals pass a separate one
    so they never mix with (or pollute) a customer's real chat history.

    What happens inside agent.invoke():
      1. Gemini gets the system prompt + conversation history + the new message.
      2. It either answers directly, or asks to call one or more tools.
      3. If it asks for tools, LangChain runs them and sends the results back to Gemini.
      4. Steps 2-3 repeat until Gemini writes a final answer.
    """
    thread_id = thread_id or f"customer-{customer_id}"
    customer = loan_service.get_customer(customer_id)

    # A new agent is created on every request because the tools are tied to this
    # customer. That's cheap - it's only Python objects. The conversation history is
    # NOT lost, because it lives in the shared `memory`, not in the agent.
    agent = create_agent(
        model=ChatGoogleGenerativeAI(model=GEMINI_MODEL),
        tools=build_tools(customer_id),
        system_prompt=SYSTEM_PROMPT.format(name=customer.name, today=date.today().isoformat()),
        checkpointer=memory,   # saves the conversation after every step
    )
    result = agent.invoke(
        # Only the NEW message is sent; earlier messages are loaded from memory
        {"messages": [{"role": "user", "content": message}]},
        # thread_id picks which conversation to continue - one per customer
        config={"configurable": {"thread_id": thread_id}},
    )
    # result["messages"] is the whole conversation, including tool calls and tool
    # results. The last message is Gemini's final answer; .text gives just its text.
    messages = result["messages"]

    # Tools called for THIS message = tool calls after the last human message
    # (earlier ones belong to previous turns of the conversation)
    last_human = max(i for i, m in enumerate(messages) if m.type == "human")
    tools_called = [call["name"]
                    for m in messages[last_human:] if m.type == "ai"
                    for call in m.tool_calls]

    return {"reply": messages[-1].text, "tools_called": tools_called}


def reset_chat(customer_id: int, thread_id: str | None = None):
    """Delete a conversation's history (the customer's own thread by default)."""
    memory.delete_thread(thread_id or f"customer-{customer_id}")
