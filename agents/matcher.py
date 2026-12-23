"""Find whether a new idea continues a saved one.

Step 1: embeddings narrow saved ideas down to the closest few by meaning.
Step 2: an LLM judge decides whether the new idea actually continues one of them.
"""
import math
from langchain_core.prompts import ChatPromptTemplate
from config import JUDGE_MODEL, get_embeddings, get_llm
from agents.schemas import ContinuationVerdict


def embed(text: str) -> list[float]:
    return get_embeddings().embed_query(text)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


judge_prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        "You decide whether a new idea is a continuation of an idea the user saved "
        "earlier. A continuation extends, refines, narrows or adds a feature to the same "
        "underlying idea. Sharing a topic, industry or audience is NOT enough: a different "
        "product or problem in the same space is a new idea. If none of the candidates is "
        "continued, set is_continuation to false and idea_id to null."
    ),
    (
        "human",
        "New idea:\n{new_raw}\n\nIts scope: {new_scope}\n\n"
        "Saved candidates:\n\n{candidates}",
    ),
])


def judge_continuation(new_raw: str, new_scope: str, candidates: list[dict]) -> ContinuationVerdict:
    listing = "\n\n".join(
        f"#{c['id']}: {c['title']}\nScope: {c['scope']}" for c in candidates
    )
    llm = get_llm(JUDGE_MODEL, temperature=0)
    chain = judge_prompt | llm.with_structured_output(ContinuationVerdict)
    verdict = chain.invoke({"new_raw": new_raw, "new_scope": new_scope, "candidates": listing})

    # Never trust an id the judge invented.
    if verdict.is_continuation and verdict.idea_id not in {c["id"] for c in candidates}:
        verdict.is_continuation = False
        verdict.idea_id = None
    if not verdict.is_continuation:
        verdict.idea_id = None
    return verdict
