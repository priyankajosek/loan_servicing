"""
Ingests the Pankh Finance servicing FAQ into its own Chroma collection.

Each question + answer becomes ONE chunk: we split at the "### question" headings with
MarkdownHeaderTextSplitter, so a search result is always a complete Q&A, never half of one.

Run from the project root (again after editing the FAQ - the collection is rebuilt
from scratch each time):
    python -m rag.ingestion.faq_documents
"""
import os

from langchain_chroma import Chroma
from langchain_text_splitters import MarkdownHeaderTextSplitter

from rag.embedding import BASE_DIR, CHROMA_DIR, get_embeddings

COLLECTION = "servicing_faq"   # separate from "rbi_docs", so each can be searched on its own
FAQ_PATH   = os.path.join(BASE_DIR, "faq_docs", "servicing_faq.md")


def load_faq_chunks(path: str):
    file_name = os.path.basename(path)
    print(f"Loading {file_name}...")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    # "##" = topic (e.g. "Payments and EMIs"), "###" = one question.
    # strip_headers=False keeps the question text inside the chunk - it's the part that
    # best matches what customers type, so it must be embedded with the answer.
    splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[("##", "topic"), ("###", "question")],
        strip_headers=False,
    )
    chunks = splitter.split_text(content)   # takes a string, returns Documents

    # The intro text before the first question has no "question" metadata - skip it
    chunks = [c for c in chunks if "question" in c.metadata]

    # The splitter already put topic + question into metadata; add our own fields too
    for i, chunk in enumerate(chunks):
        chunk.metadata["doc_type"] = "faq"
        chunk.metadata["source"] = file_name
        chunk.metadata["chunk_index"] = i

    print(f"  {len(chunks)} Q&A chunks.")
    return chunks


def main():
    chunks = load_faq_chunks(FAQ_PATH)
    embeddings = get_embeddings()

    # Clear the old collection first so re-running doesn't store duplicates
    Chroma(collection_name=COLLECTION, embedding_function=embeddings,
           persist_directory=CHROMA_DIR).delete_collection()

    db = Chroma.from_documents(
        chunks,
        embeddings,
        collection_name=COLLECTION,
        persist_directory=CHROMA_DIR,
    )
    print(f"    Done. {db._collection.count()} chunks in collection '{COLLECTION}'.")


if __name__ == "__main__":
    main()
