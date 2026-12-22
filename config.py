import os
from dotenv import load_dotenv
from langchain.chat_models import init_chat_model

load_dotenv()

EXTRACTOR_MODEL = os.getenv("EXTRACTOR_MODEL", "ollama:qwen3:8b")
PLANNER_MODEL = os.getenv("PLANNER_MODEL", EXTRACTOR_MODEL)
DB_PATH = os.getenv("DB_PATH", "data/ideas.db")


def get_llm(model_name: str, temperature: float = 0.2):
    return init_chat_model(model_name, temperature=temperature)
