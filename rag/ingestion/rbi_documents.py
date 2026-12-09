"""
Ingests data from RBI documents into the Chroma collection.
Applies RecursiveCharacterTextSplitter to break the long documents into chunks
(Markdown-aware splitting for the .md summary).

Run from the project root (again after updating the documents - the
collection is rebuilt from scratch each time):
    python -m rag.ingestion.rbi_documents
"""
import os

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_text_splitters import Language, RecursiveCharacterTextSplitter

from rag.embedding import BASE_DIR, CHROMA_DIR, get_embeddings

COLLECTION = "rbi_docs"
RBI_DIR    = os.path.join(BASE_DIR, "rbi_docs")
DOC_PATHS  = [
    os.path.join(RBI_DIR, "nbfc_income_recognition_asset_classification_directions_2025.txt"),
    os.path.join(RBI_DIR, "nbfc_responsible_business_conduct_directions_2025.txt"),
    os.path.join(RBI_DIR, "rbi_rules_summary.md"),
]

# Chunk size is in characters. 600 fits within what the embedding model reads
# (it ignores text beyond ~256 tokens, roughly 1,000 characters).
# The overlap repeats the last 100 characters at the start of the next chunk, so a
# sentence cut at a chunk boundary still appears whole in one of the two chunks.
CHUNK_SIZE    = 600
CHUNK_OVERLAP = 100


def get_splitter(path: str):
    """Pick how to split a file. The splitter tries the separators in order: first
    paragraphs, then lines, then sentences, then words - so it cuts at the most
    natural place that keeps each chunk under CHUNK_SIZE."""
    if path.endswith(".md"):
        # Splits at headings (##, ###) first, so summary sections stay together
        return RecursiveCharacterTextSplitter.from_language(
            language=Language.MARKDOWN,
            chunk_size=CHUNK_SIZE,
            chunk_overlap=CHUNK_OVERLAP,
        )
    return RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " "],  # ". " so "8.00 a.m." / "Rs. 5,000" aren't split
    )


def load_rbi_document(path: str) -> list[Document]:
    file_name = os.path.basename(path)
    print(f"Loading {file_name}...")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    chunks = get_splitter(path).split_documents([Document(page_content=content)])

    # Tag each chunk so we can filter on it and show where an answer came from
    for i, chunk in enumerate(chunks):
        chunk.metadata["doc_type"] = "rbi"
        chunk.metadata["source"] = file_name
        chunk.metadata["chunk_index"] = i

    print(f"  {len(chunks)} chunks (size={CHUNK_SIZE}, overlap={CHUNK_OVERLAP}).")
    return chunks


def main():
    print("....Loading RBI documents...")
    chunks = []
    for path in DOC_PATHS:
        chunks.extend(load_rbi_document(path))

    print(f"....{len(chunks)} chunks from {len(DOC_PATHS)} documents. "
          f"Building collection '{COLLECTION}' in '{CHROMA_DIR}'...")
    embeddings = get_embeddings()

    # Clear the old collection first so re-running doesn't store duplicates
    Chroma(collection_name=COLLECTION, embedding_function=embeddings,
           persist_directory=CHROMA_DIR).delete_collection()

    # from_documents embeds every chunk (text -> vector) and saves the vectors, text and
    # metadata to disk in chroma_db/. This is the slow step (a few seconds per 100 chunks).
    db = Chroma.from_documents(
        chunks,
        embeddings,
        collection_name=COLLECTION,
        persist_directory=CHROMA_DIR,
    )
    print(f"    Done. {db._collection.count()} chunks in collection '{COLLECTION}'.")


if __name__ == "__main__":
    main()
