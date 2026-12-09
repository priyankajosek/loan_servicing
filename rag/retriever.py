"""
Searches the documents stored in Chroma. There are two collections:
    rbi_docs       - official RBI rules + our summary    (rag/ingestion/rbi_documents.py)
    servicing_faq  - Pankh Finance's servicing FAQ        (rag/ingestion/faq_documents.py)

Build the indexes first:
    python -m rag.ingestion.rbi_documents
    python -m rag.ingestion.faq_documents
Try some questions:
    python -m rag.retriever
"""
from langchain_chroma import Chroma

from rag.embedding import CHROMA_DIR, get_embeddings

RBI_COLLECTION = "rbi_docs"        # must match the names used in the ingestion scripts
FAQ_COLLECTION = "servicing_faq"

_embeddings = None  # the embedding model, loaded once (it takes a few seconds)
_stores = {}        # collection name -> opened Chroma store, so each is opened only once


def get_store(collection: str):
    """Open a Chroma collection the first time it's needed, then reuse it.
    Without this, every chat message would reload the embedding model."""
    global _embeddings   # needed to change the module-level variable from inside a function
    if _embeddings is None:
        _embeddings = get_embeddings()
    if collection not in _stores:
        _stores[collection] = Chroma(
            collection_name=collection,
            embedding_function=_embeddings,
            persist_directory=CHROMA_DIR,
        )
    return _stores[collection]


def search(collection: str, question: str, k: int = 4) -> list[dict]:
    """Return the k chunks in `collection` most similar to the question.
    score = distance, so LOWER means a closer match."""
    # Chroma embeds the question with the same model, then finds the k stored chunks
    # whose vectors are closest to it - i.e. closest in MEANING, not exact words
    results = get_store(collection).similarity_search_with_score(question, k=k)
    return [
        {
            "text": doc.page_content,
            "source": doc.metadata.get("source"),
            "score": round(score, 3),
        }
        for doc, score in results
    ]


def search_rbi_rules(question: str, k: int = 4) -> list[dict]:
    return search(RBI_COLLECTION, question, k)


def search_servicing_faq(question: str, k: int = 3) -> list[dict]:
    # k=3 is enough: each FAQ chunk is one complete question + answer
    return search(FAQ_COLLECTION, question, k)


def format_results(results: list[dict]) -> str:
    """Turn search results into one block of text to give the LLM."""
    # The [Source: ...] label lets the LLM tell the customer where an answer comes from
    return "\n\n---\n\n".join(f"[Source: {r['source']}]\n{r['text']}" for r in results)


if __name__ == "__main__":
    tests = [
        (search_rbi_rules, "Can the recovery agent call me at 9 pm?"),
        (search_rbi_rules, "When does my loan become NPA?"),
        (search_rbi_rules, "Can penal charges be added to my interest rate?"),
        (search_servicing_faq, "How do I change the bank account for my EMI auto debit?"),
        (search_servicing_faq, "I paid my EMI yesterday but the app still shows it unpaid"),
        (search_servicing_faq, "How do I get my account statement?"),
        (search_servicing_faq, "What is the bounce charge?"),
    ]
    for search_fn, q in tests:
        print(f"\n[{search_fn.__name__}] Q: {q}")
        for r in search_fn(q, k=2):
            preview = " ".join(r["text"].split())[:110]
            print(f"  [{r['score']}] {r['source']}: {preview}...")
