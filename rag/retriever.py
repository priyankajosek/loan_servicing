"""
Searches the RBI documents stored in Chroma.

Build the index first:   python -m rag.ingestion.rbi_documents
Try some questions:      python -m rag.retriever
"""
from langchain_chroma import Chroma

from rag.embedding import CHROMA_DIR, get_embeddings

COLLECTION = "rbi_docs"

_store = None  # loaded once, on first search (loading the model takes a few seconds)


def get_store():
    global _store
    if _store is None:
        _store = Chroma(
            collection_name=COLLECTION,
            embedding_function=get_embeddings(),
            persist_directory=CHROMA_DIR,
        )
    return _store


def search_rbi_rules(question: str, k: int = 4) -> list[dict]:
    """Return the k chunks most similar to the question.
    score = distance, so LOWER means a closer match."""
    results = get_store().similarity_search_with_score(question, k=k)
    return [
        {
            "text": doc.page_content,
            "source": doc.metadata.get("source"),
            "score": round(score, 3),
        }
        for doc, score in results
    ]


def format_results(results: list[dict]) -> str:
    """Turn search results into one block of text to give the LLM."""
    return "\n\n---\n\n".join(f"[Source: {r['source']}]\n{r['text']}" for r in results)


if __name__ == "__main__":
    questions = [
        "Can the recovery agent call me at 9 pm?",
        "When does my loan become NPA?",
        "Is there a penalty for prepaying a floating rate loan?",
        "How many days does the NBFC have to return my documents after I close the loan?",
        "Can penal charges be added to my interest rate?",
    ]
    for q in questions:
        print(f"\nQ: {q}")
        for r in search_rbi_rules(q, k=3):
            preview = " ".join(r["text"].split())[:120]
            print(f"  [{r['score']}] {r['source']}: {preview}...")
