from langchain_core.prompts import ChatPromptTemplate
from config import PLANNER_MODEL, get_llm
from agents.schemas import ConceptCard, IdeaPlan

planner_prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        "You are an Idea Planner. Turn an idea into a practical project plan with four "
        "phases: initiation, planning, execution, and closure. For each phase give a "
        "one-sentence goal, 3-6 concrete tasks, and 1-4 deliverables. Be specific to "
        "this idea, not generic.\n"
        "Tasks: give each a short name (2-5 words, starting with a verb) and put the "
        "specifics in detail (one sentence). Estimate duration_days (working days of effort "
        "for one person, 1-20, be realistic) and a priority (low, medium, high, urgent); "
        "reserve urgent for tasks that block everything after them.\n"
        "Parallel work: order tasks within a phase so that work that can happen at the same "
        "time sits together, and set parallel=true on a task that can run alongside the task "
        "before it (it does not need that task's output). Most phases should have some "
        "parallel work; keep a task sequential only when it truly depends on the previous one.\n"
        "Milestone: name the moment each phase is done in 2-5 words, by what was achieved "
        "(e.g. 'Requirements signed off'), not 'Phase complete'."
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
        "Keep the exact name of tasks you do not change, so their progress is preserved. "
        "Every task needs a short name (2-5 words), a one-sentence detail, duration_days "
        "(1-20 working days), a priority, and parallel=true when it can run alongside the "
        "task before it. Every phase needs a milestone name (2-5 words, what was achieved)."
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
