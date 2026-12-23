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

# Jantt
TIMEBLOCK_MODEL = os.getenv("TIMEBLOCK_MODEL")
JANTT_CLI = os.getenv("JANTT_CLI")                  # e.g. "npx -y @jantt/cli"
JANTT_SCHEMA_PATH = os.getenv("JANTT_SCHEMA_PATH")  # used to validate generated plans
PLANS_DIR = os.getenv("PLANS_DIR")                  # one Jantt file per idea
BOARDS_DIR = os.getenv("BOARDS_DIR")                # one Kanban board per day
BRIDGE_PORT = int(os.getenv("BRIDGE_PORT"))         # Jantt Copilot bridge server

# Time blocking (local time, 24-hour HH:MM)
WORKDAY_START = os.getenv("WORKDAY_START")
WORKDAY_END = os.getenv("WORKDAY_END")
TIMEZONE = os.getenv("TIMEZONE")                    # IANA name, e.g. Europe/Berlin (for recurring events)


def get_llm(model_name: str, temperature: float = 0.2):
    return init_chat_model(model_name, temperature=temperature)


def get_embeddings():
    return init_embeddings(EMBEDDING_MODEL)
