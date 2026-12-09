"""
Shared embedding model and Chroma settings.

Ingestion and retrieval MUST use the same embedding model, otherwise the
question vectors and the stored chunk vectors won't be comparable.
"""
import os

os.environ["TRANSFORMERS_VERBOSITY"] = "error"

from langchain_huggingface import HuggingFaceEmbeddings

# Project root: this file is rag/embedding.py, so go up one folder from rag/
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROMA_DIR = os.path.join(BASE_DIR, "chroma_db")  # already in .gitignore

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


def get_embeddings():
    return HuggingFaceEmbeddings(model_name=EMBED_MODEL)
