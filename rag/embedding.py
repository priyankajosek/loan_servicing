"""
Shared embedding model and Chroma settings.

Ingestion and retrieval MUST use the same embedding model, otherwise the
question vectors and the stored chunk vectors won't be comparable.
"""
import os

# Hide the Hugging Face library's info messages. This must be set BEFORE the import
# below, because the library reads it when it is first loaded.
os.environ["TRANSFORMERS_VERBOSITY"] = "error"

from langchain_huggingface import HuggingFaceEmbeddings

# Project root: this file is rag/embedding.py, so go up one folder from rag/
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROMA_DIR = os.path.join(BASE_DIR, "chroma_db")  # already in .gitignore

# A small, free model that runs on your own computer (no API key). It turns any text
# into a list of 384 numbers (a "vector"); texts with similar meaning get similar vectors.
# It's downloaded (~90 MB) the first time and cached after that.
# If you change it, re-run the ingestion - old vectors won't match the new model.
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


def get_embeddings():
    return HuggingFaceEmbeddings(model_name=EMBED_MODEL)
