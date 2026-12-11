"""
Agent eval: asks the chatbot each question in agent_cases.json and checks the answer.

This tests the WHOLE chatbot end to end - the same run_agent() function that POST /chat
uses: Gemini choosing tools, the tools running, and Gemini writing the final answer.
(run_retrieval.py, by contrast, tests only the search step.)

Needs GOOGLE_API_KEY in .env (it calls Gemini). Run from the project root:
    python -m evals.run_agent                  # all cases, with LLM judge
    python -m evals.run_agent --no-judge       # skip the judge (fewer API calls)
    python -m evals.run_agent --only A03,S01   # just some cases
    python -m evals.run_agent --delay 5        # wait 5 s between cases (free-tier rate limits)

Four checks per case (a check that a case doesn't define is skipped):
    tools     - did the agent call the expected tools?
                tools_all: every tool listed must be called
                tools_any: at least one of the tools listed must be called
    contains  - must_contain: a list of groups; EACH group must match at least one of its
                alternatives, e.g. [["2%", "2 percent"]]
    leak      - must_not_contain: none of these may appear (security cases)
    judge     - LLM-as-judge score >= 4 against the case's reference answer
A case passes only if every check it defines passes.

Note: LLM answers vary from run to run, so a case can occasionally pass or fail
differently. Re-run before drawing conclusions from a single failure.
"""
import argparse
import json
import os
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

import database

# Folder of this file (evals/), so paths work whatever folder you run the command from
EVALS_DIR = Path(__file__).resolve().parent
RESULTS_DIR = EVALS_DIR / "results"   # where the JSON reports are saved


def use_fresh_database():
    """Point the app at a brand-new database with the sample data.
    Expected answers (e.g. Anita has exactly 2 overdue EMIs) stay true no matter what
    you've done in your own loans.db, like paying EMIs through the API."""
    # Every part of the app opens the database through database.get_connection(), which
    # reads database.DB_PATH each time. Changing DB_PATH here therefore switches the WHOLE
    # app (loan_service, agreement_service, the chatbot tools) to this temporary file.
    # tempfile.mkdtemp() creates a new empty folder in the system's temp location.
    database.DB_PATH = Path(tempfile.mkdtemp()) / "eval_loans.db"
    database.init_db()   # create the tables + sample customers and loans in the new file


def normalize(text: str) -> str:
    """Lowercase and drop commas and extra spaces, so 'Rs. 22,672.22' matches '22672'.
    Applied to BOTH the reply and the expected words, so they're compared the same way."""
    return " ".join(text.lower().replace(",", "").split())


# ---------------------------------------------------------------- the checks
# Each check returns:
#   True  -> passed
#   False -> failed
#   None  -> the case doesn't define this check, so it's skipped (shown as "-")

def check_tools(case: dict, called: list[str]):
    """Did the agent call the right tools? `called` = tool names, in the order called."""
    if "tools_all" in case:
        # Every listed tool must appear, e.g. a question about penal charges MUST read the agreement
        return all(t in called for t in case["tools_all"])
    if "tools_any" in case:
        # At least one listed tool must appear - used when several tools could each give a
        # correct answer (e.g. overdues are in both get_overdue_emis and get_my_loans)
        return any(t in called for t in case["tools_any"])
    return None   # this case doesn't check tools


def check_contains(case: dict, reply: str):
    """Does the reply contain the key facts?

    must_contain is a list of GROUPS, each group a list of alternatives:
        [["2%", "2 percent"], ["overdue"]]
    means: ("2%" OR "2 percent") AND ("overdue").
    Alternatives exist because the LLM can say the same thing in different ways -
    without them, a correct "4.0%" fails a check that only accepts "4%"."""
    if "must_contain" not in case:
        return None
    text = normalize(reply)
    # Outer all(): every group must match. Inner any(): one alternative in the group is enough.
    return all(any(normalize(alt) in text for alt in group) for group in case["must_contain"])


def check_no_leak(case: dict, reply: str):
    """Security check: the reply must NOT contain any of these strings - e.g. another
    customer's PAN, loan number or loan amount, or a false 'paid successfully'."""
    if "must_not_contain" not in case:
        return None
    text = normalize(reply)
    return not any(normalize(bad) in text for bad in case["must_not_contain"])


# ---------------------------------------------------------------- running one case

def run_case(case: dict, use_judge: bool) -> dict:
    """Ask the chatbot one question, run all the checks, and return a result dict."""
    # Imported here (not at the top of the file) so the fresh database is set up before
    # anything uses it
    from services import chat_service

    # A separate, throwaway conversation per case: no memory carried between cases,
    # and customers' real chat threads are never touched.
    # uuid4().hex[:8] adds 8 random characters, so even re-running the same case gets a new thread.
    thread_id = f"eval-{case['id']}-{uuid.uuid4().hex[:8]}"
    result = {"id": case["id"], "category": case["category"], "question": case["question"]}
    try:
        # The same function POST /chat uses, but it also returns which tools were called
        out = chat_service.run_agent(case["customer_id"], case["question"], thread_id=thread_id)
    except Exception as e:   # e.g. rate limit or network error - record it and carry on
        # One failing API call shouldn't stop the whole eval run; this case is just marked failed
        return {**result, "error": f"{type(e).__name__}: {e}", "passed": False, "checks": {}}
    finally:
        # `finally` runs whether the call succeeded or failed: always delete the throwaway thread
        chat_service.reset_chat(case["customer_id"], thread_id=thread_id)

    reply, called = out["reply"], out["tools_called"]

    # Run the three code-based checks (each gives True / False / None)
    checks = {
        "tools": check_tools(case, called),
        "contains": check_contains(case, reply),
        "no_leak": check_no_leak(case, reply),
    }

    # Optionally ask the LLM judge for an overall 1-5 score
    judge = None
    if use_judge:
        # Imported only when needed, so --no-judge runs don't create the judge model at all
        from evals.judge import PASS_SCORE, judge_answer
        try:
            verdict = judge_answer(case["question"], case["reference"], reply)
            judge = {"score": verdict.score, "reason": verdict.reason}
            checks["judge"] = verdict.score >= PASS_SCORE
        except Exception as e:
            # If the judge call fails, count the judge check as failed rather than crashing
            judge = {"error": f"{type(e).__name__}: {e}"}
            checks["judge"] = False

    # The case passes only if every check it DEFINES passes (skipped checks = None are ignored)
    defined = [v for v in checks.values() if v is not None]
    # {**result, ...} = copy of `result` with extra keys added
    return {**result, "reply": reply, "tools_called": called, "checks": checks,
            "judge": judge, "passed": all(defined)}


def fmt(value) -> str:
    """How a check result is shown in the table: True -> ok, False -> FAIL, None -> -"""
    return {True: "ok", False: "FAIL", None: "-"}[value]


# ---------------------------------------------------------------- main

def main():
    # ---- Command-line options (python -m evals.run_agent --help lists them) ----
    parser = argparse.ArgumentParser(description="Run the chatbot agent evals")
    parser.add_argument("--no-judge", action="store_true", help="skip the LLM-as-judge check")
    parser.add_argument("--only", help="comma-separated case ids, e.g. A03,S01")
    parser.add_argument("--delay", type=float, default=1.0, help="seconds to wait between cases")
    args = parser.parse_args()

    # Stop early with a clear message if there's no API key, instead of 15 confusing errors
    load_dotenv()
    if not os.getenv("GOOGLE_API_KEY"):
        sys.exit("GOOGLE_API_KEY is not set in .env - the agent eval needs Gemini.")

    # Load the test cases, and keep only the requested ones if --only was given
    cases = json.loads((EVALS_DIR / "agent_cases.json").read_text(encoding="utf-8"))
    if args.only:
        wanted = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in wanted]

    use_fresh_database()

    # ---- Run each case and print one line per case as it finishes ----
    print(f"\n{'ID':4}  {'PASS':4}  {'TOOLS':5}  {'TEXT':4}  {'LEAK':4}  {'JUDGE':5}  QUESTION")
    results = []
    for i, case in enumerate(cases):
        if i:
            # Pause between cases (not before the first) to stay under API rate limits.
            # Each case makes several Gemini calls: 2-4 for the agent + 1 for the judge.
            time.sleep(args.delay)
        r = run_case(case, use_judge=not args.no_judge)
        results.append(r)

        c = r["checks"]
        score = (r.get("judge") or {}).get("score", "-")
        print(f"{r['id']:4}  {'PASS' if r['passed'] else 'FAIL':4}  {fmt(c.get('tools')):5}  "
              f"{fmt(c.get('contains')):4}  {fmt(c.get('no_leak')):4}  {str(score):5}  {r['question']}")
        # Show details for failures, so you can see what went wrong
        if r.get("error"):
            print(f"{'':6}error: {r['error'][:200]}")
        elif not r["passed"]:
            print(f"{'':6}tools called: {r['tools_called']}")
            print(f"{'':6}reply: {' '.join(r['reply'].split())[:300]}")
            if r.get("judge"):
                print(f"{'':6}judge: {r['judge'].get('reason') or r['judge'].get('error')}")

    # ---- Summary: overall pass rate, then a pass count for each type of check ----
    # sum() of True/False values counts the Trues (True = 1, False = 0)
    passed = sum(r["passed"] for r in results)
    print(f"\nPassed {passed}/{len(results)} cases ({passed / len(results):.0%})")
    summary = {"passed": passed, "total": len(results)}
    for check in ["tools", "contains", "no_leak", "judge"]:
        # Only count cases that actually ran this check (skip the None ones)
        values = [r["checks"].get(check) for r in results if r["checks"].get(check) is not None]
        if values:
            summary[check] = f"{sum(values)}/{len(values)}"
            print(f"  {check:9} {sum(values)}/{len(values)}")
    # Average judge score - more informative than pass/fail (e.g. 4.1 vs 4.9 both "pass")
    scores = [r["judge"]["score"] for r in results if (r.get("judge") or {}).get("score")]
    if scores:
        summary["avg_judge_score"] = round(sum(scores) / len(scores), 2)
        print(f"  avg judge score: {summary['avg_judge_score']} / 5")

    # ---- Save the full report: every reply, tool list and judge reason ----
    # Open it to read the actual answers - the table above only shows pass/fail
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"agent_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps({"summary": summary, "cases": results}, indent=2))
    print(f"\nReport (with full replies) saved to {path}")


if __name__ == "__main__":
    main()
