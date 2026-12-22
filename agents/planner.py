from langchain_core.prompts import ChatPromptTemplate
from config import PLANNER_MODEL, get_llm
from agents.schemas import ConceptCard, IdeaPlan

planner_prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        "You are an Idea Planner. Turn an idea into a practical project plan with four "
        "phases: initiation, planning, execution, and closure. For each phase give a "
        "one-sentence goal, 3-6 concrete tasks, and 1-4 deliverables. Be specific to "
        "this idea, not generic."
    ),
    (
        "human",
        "Idea title: {title}\nTags: {tags}\n\nRaw idea:\n\n{raw_idea}",
    ),
])


def plan_idea(raw_idea: str, card: ConceptCard) -> IdeaPlan:
    llm = get_llm(PLANNER_MODEL, temperature=0.3)
    chain = planner_prompt | llm.with_structured_output(IdeaPlan)
    return chain.invoke({
        "title": card.title,
        "tags": ", ".join(card.tags),
        "raw_idea": raw_idea,
    })
