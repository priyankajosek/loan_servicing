"""
Retrieval eval: does the search return the right chunk for each test question?

This tests ONLY the search step of RAG - the part that finds text in Chroma before the LLM
sees it. If search doesn't return the right chunk, the chatbot can't answer correctly, no
matter how good the LLM is.

No LLM is involved, so this is free, fast and needs no API key. Run it after changing
anything about RAG (chunk size, embedding model, documents) to see if results got better
or worse.

Run from the project root (after building the indexes):
    python -m evals.run_retrieval

Each case in retrieval_cases.json lists `expected_text`: strings that ALL must appear in a
chunk for that chunk to count as the right answer. We then measure:
    hit@k  - was a right chunk anywhere in the top k results?   (did the LLM get the answer?)
    rank   - position of the first right chunk (1 = best)
    MRR    - mean reciprocal rank: average of 1/rank (1.0 = always first, 0 = never found)

Example: if the right chunks for 3 questions are at ranks 1, 2 and "not found":
    hit@k = 2/3 = 67%
    MRR   = (1/1 + 1/2 + 0) / 3 = 0.50
"""
import json
from datetime import datetime
from pathlib import Path

# The SAME search functions the chatbot's tools call - so we test the real thing,
# not a copy of it
from rag.retriever import search_rbi_rules, search_servicing_faq

# Folder of this file (evals/), so paths work whatever folder you run the command from
EVALS_DIR = Path(__file__).resolve().parent
RESULTS_DIR = EVALS_DIR / "results"   # where the JSON reports are saved

# Which search function and how many results (k) to use for each collection.
# These are the same k values as the chatbot's tools use (see services/chat_service.py),
# so we measure exactly what the agent actually sees.
# A case's "collection" field ("rbi" or "faq") picks the entry here.
SEARCHES = {
    "rbi": (search_rbi_rules, 5),
    "faq": (search_servicing_faq, 3),
}


def is_match(chunk_text: str, expected: list[str]) -> bool:
    """A chunk matches if it contains ALL expected strings (case-insensitive).
    Whitespace is collapsed so a phrase wrapped over two lines still matches."""
    # " ".join(text.split()) turns any run of spaces / newlines into a single space,
    # e.g. "after 7:00\n p.m." -> "after 7:00 p.m."
    text = " ".join(chunk_text.split()).lower()
    # all(...) is True only if every expected string is found in the chunk
    return all(e.lower() in text for e in expected)


def run_case(case: dict) -> dict:
    """Run one test question through the search and record where the right chunk was."""
    search_fn, k = SEARCHES[case["collection"]]
    results = search_fn(case["question"], k=k)   # list of {"text", "source", "score"}, best first

    # Rank (1-based) of the first chunk that matches, or None if no chunk matched.
    # next(generator, None) returns the first value the generator produces, or None if it
    # produces nothing - a compact way to write "find the first match".
    rank = next((i + 1 for i, r in enumerate(results) if is_match(r["text"], case["expected_text"])),
                None)
    return {
        "id": case["id"],
        "collection": case["collection"],
        "question": case["question"],
        "k": k,
        "hit": rank is not None,   # True if the right chunk was anywhere in the top k
        "rank": rank,
        # Start of the #1 result - printed for failures so you can see what search found instead
        "top_result": " ".join(results[0]["text"].split())[:100] if results else "",
    }


def main():
    # Load the test cases and run every one of them
    cases = json.loads((EVALS_DIR / "retrieval_cases.json").read_text(encoding="utf-8"))
    results = [run_case(c) for c in cases]

    # ---- One line per case: PASS/FAIL and the rank of the right chunk ----
    # f"{value:4}" pads the value to 4 characters wide, so the columns line up
    print(f"\n{'ID':4}  {'HIT':4}  {'RANK':4}  QUESTION")
    for r in results:
        mark = "PASS" if r["hit"] else "FAIL"
        print(f"{r['id']:4}  {mark:4}  {str(r['rank'] or '-'):4}  {r['question']}")
        if not r["hit"]:
            # For failures, show what came first instead - this is usually the clue to
            # WHY it failed (e.g. a table-of-contents chunk winning on matching words)
            print(f"{'':16}top result was: {r['top_result']}...")

    # ---- Summary scores, separately for each collection ----
    print()
    summary = {}
    for coll in SEARCHES:
        rows = [r for r in results if r["collection"] == coll]
        if not rows:
            continue   # e.g. the dataset has no FAQ cases
        # sum() of True/False values counts the Trues (True = 1, False = 0)
        hit_rate = sum(r["hit"] for r in rows) / len(rows)
        # MRR: add 1/rank for each found chunk (not-found cases add 0), then average over ALL cases
        mrr = sum(1 / r["rank"] for r in rows if r["rank"]) / len(rows)
        summary[coll] = {"cases": len(rows), "hit_rate": round(hit_rate, 3), "mrr": round(mrr, 3)}
        print(f"{coll}: hit@{SEARCHES[coll][1]} = {hit_rate:.0%} "
              f"({sum(r['hit'] for r in rows)}/{len(rows)}),  MRR = {mrr:.2f}")

    # ---- Save a report so you can compare runs before/after a change ----
    # The timestamp in the file name keeps every run, e.g. retrieval_20261209_164857.json
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"retrieval_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps({"summary": summary, "cases": results}, indent=2))
    print(f"\nReport saved to {path}")


if __name__ == "__main__":
    main()
