from langchain_core.prompts import ChatPromptTemplate
from config import PLANNER_MODEL, get_llm
from agents.schemas import ConceptCard, IdeaPlan

planner_prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        "You are an Idea Planner. Turn an idea into a practical project plan with four "
        "phases: initiation, planning, execution, and closure. For each phase give a "
        "one-sentence goal, 3-6 concrete tasks, and 1-4 deliverables. Be specific to "
        "this idea, not generic. For every task estimate duration_days (working days of "
        "effort for one person, 1-20, be realistic) and a priority (low, medium, high, "
        "urgent); reserve urgent for tasks that block everything after them."
    ),
    (
        "human",
        "Idea title: {title}\nTags: {tags}\n\nRaw idea:\n\n{raw_idea}",
    ),
])


revise_prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        "You are an Idea Planner revising an existing project plan. The user has added a "
        "follow-up that continues their original idea. Update the four phases (initiation, "
        "planning, execution, closure) so the plan reflects the follow-up: keep tasks and "
        "deliverables that still apply, change ones the follow-up affects, add what is new, "
        "and drop anything it makes obsolete. Keep 3-6 tasks and 1-4 deliverables per phase. "
        "Keep the exact wording of tasks you do not change, so their progress is preserved. "
        "Every task needs duration_days (1-20 working days) and a priority."
    ),
    (
        "human",
        "Idea title: {title}\n\nOriginal idea:\n\n{original}\n\n"
        "Current plan (JSON):\n\n{current_plan}\n\nFollow-up:\n\n{follow_up}",
    ),
])


def revise_plan(title: str, original: str, current_plan: IdeaPlan, follow_up: str) -> IdeaPlan:
    llm = get_llm(PLANNER_MODEL, temperature=0.3)
    chain = revise_prompt | llm.with_structured_output(IdeaPlan)
    return chain.invoke({
        "title": title,
        "original": original,
        "current_plan": current_plan.model_dump_json(indent=2),
        "follow_up": follow_up,
    })


def plan_idea(raw_idea: str, card: ConceptCard) -> IdeaPlan:
    llm = get_llm(PLANNER_MODEL, temperature=0.3)
    chain = planner_prompt | llm.with_structured_output(IdeaPlan)
    return chain.invoke({
        "title": card.title,
        "tags": ", ".join(card.tags),
        "raw_idea": raw_idea,
    })
