from langchain_core.prompts import ChatPromptTemplate
from config import EXTRACTOR_MODEL, get_llm
from agents.schemas import ConceptCard

extractor_prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        "You are an Idea Extractor. Read rough, messy notes and produce a Concept Card "
        "with a short, memorable title (3-6 words), a 1-2 sentence scope statement "
        "(the problem, who it is for, and the core solution), and exactly 5 lowercase "
        "topic tags."
    ),
    ("human", "Raw idea:\n\n{raw_idea}"),
])


def extract_idea(raw_idea: str) -> ConceptCard:
    llm = get_llm(EXTRACTOR_MODEL, temperature=0.2)
    chain = extractor_prompt | llm.with_structured_output(ConceptCard)
    return chain.invoke({"raw_idea": raw_idea})
