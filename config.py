import os
from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain.embeddings import init_embeddings

load_dotenv()

EXTRACTOR_MODEL = os.getenv("EXTRACTOR_MODEL")
PLANNER_MODEL = os.getenv("PLANNER_MODEL")
JUDGE_MODEL = os.getenv("JUDGE_MODEL")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL")
# Minimum cosine similarity for a saved idea to be shown to the judge. Kept
# loose on purpose: the judge filters out false matches.
SIMILARITY_THRESHOLD = float(os.getenv("SIMILARITY_THRESHOLD"))
DB_PATH = os.getenv("DB_PATH")


def get_llm(model_name: str, temperature: float = 0.2):
    return init_chat_model(model_name, temperature=temperature)


def get_embeddings():
    return init_embeddings(EMBEDDING_MODEL)
