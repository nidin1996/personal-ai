"""Conversation memory: turn a short follow-up into a complete message.

"make it cheaper" only makes sense next to the earlier conversation. This
agent reads the recent turns and the idea in focus, rewrites the latest
message so it stands on its own, and says whether it is about that idea.
"""
from langchain_core.prompts import ChatPromptTemplate

from agents.schemas import ContextualizedMessage
from config import JUDGE_MODEL, get_llm

contextualizer_prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        "You resolve follow-up messages in a conversation with an idea-planning assistant. "
        "Rewrite the user's latest message so it is understandable without the conversation, "
        "replacing pronouns and vague references with what they mean. If it is already "
        "self-contained, return it unchanged. Then decide whether it is about the idea in "
        "focus (changing, extending or asking about it) or introduces a different idea."
    ),
    (
        "human",
        "Idea in focus: {focus}\n\nRecent conversation:\n{history}\n\nLatest message:\n{message}",
    ),
])


def contextualize(message: str, history: list[tuple[str, str]], focus: str | None) -> ContextualizedMessage:
    """`history` is [(role, content), ...] oldest first; `focus` describes the idea in focus."""
    if not history and not focus:
        # Nothing to resolve against: skip the model call.
        return ContextualizedMessage(standalone=message, about_focused_idea=False)
    history_text = "\n".join(f"{role}: {content}" for role, content in history) or "(none)"
    llm = get_llm(JUDGE_MODEL, temperature=0)
    chain = contextualizer_prompt | llm.with_structured_output(ContextualizedMessage)
    result = chain.invoke({"focus": focus or "none", "history": history_text, "message": message})
    if not focus:
        result.about_focused_idea = False
    return result
