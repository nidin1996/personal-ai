import json
from agents.extractor import extract_idea
from agents.matcher import embed, judge_continuation
from agents.planner import plan_idea, revise_plan
from agents.schemas import IdeaPlan
from config import SIMILARITY_THRESHOLD
from memory.db import (
    find_similar_ideas,
    get_idea,
    get_plan,
    ideas_missing_embedding,
    init_db,
    list_ideas,
    save_idea,
    set_scope_and_embedding,
    update_idea,
)

HELP = "Type your idea, 'list' to view saved ideas, 'plan <id>' to view a plan, or 'quit'."


def print_plan(plan: IdeaPlan) -> None:
    for name in ("initiation", "planning", "execution", "closure"):
        phase = getattr(plan, name)
        print(f"\n  {name.upper()}")
        print(f"    Goal: {phase.goal}")
        print("    Tasks:")
        for task in phase.tasks:
            print(f"      - {task}")
        print("    Deliverables:")
        for item in phase.deliverables:
            print(f"      - {item}")
    print()


def backfill() -> None:
    """Give ideas saved before scope matching existed a scope and an embedding."""
    missing = ideas_missing_embedding()
    if not missing:
        return
    print(f"Preparing {len(missing)} older idea(s) for matching (one-time)...")
    for row in missing:
        scope = extract_idea(row["raw_text"]).scope
        set_scope_and_embedding(row["id"], scope, embed(scope))
        print(f"  #{row['id']} — {row['title']}: done")
    print()


def main():
    init_db()
    backfill()
    print(f"Idea Assistant (CLI) — {HELP}\n")

    while True:
        user_input = input("Idea> ").strip()
        if not user_input:
            continue
        command = user_input.lower()

        if command in {"quit", "exit"}:
            break

        if command == "list":
            rows = list_ideas()
            if not rows:
                print("No ideas saved yet.")
            for row in rows:
                tags = ", ".join(json.loads(row["tags"]))
                print(f"#{row['id']} — {row['title']}  [{tags}]")
            print()
            continue

        if command.startswith("plan "):
            arg = user_input[5:].strip().lstrip("#")
            if not arg.isdigit():
                print("Usage: plan <id>\n")
                continue
            found = get_plan(int(arg))
            if found is None:
                print(f"No idea with id {arg}.\n")
                continue
            title, plan = found
            print(f"\nPlan for Idea #{arg}: {title}")
            print_plan(plan)
            continue

        print("Extracting concept card...")
        card = extract_idea(user_input)
        print(f"  Title: {card.title}")
        print(f"  Scope: {card.scope}")
        print(f"  Tags:  {', '.join(card.tags)}")

        # Is this a continuation of a saved idea? Embeddings find the closest
        # saved ideas by meaning, the judge decides, and the user confirms.
        in_idea = None
        embedding = embed(card.scope)
        candidates = find_similar_ideas(embedding, SIMILARITY_THRESHOLD)
        if candidates:
            print("Checking whether this continues a saved idea...")
            verdict = judge_continuation(user_input, card.scope, candidates)
            if verdict.is_continuation:
                match = next(c for c in candidates if c["id"] == verdict.idea_id)
                print(f"\nThis looks like a continuation of #{match['id']} — {match['title']}")
                print(f"  Why: {verdict.reason}")
                answer = input("Update that idea's plan? [Y/n] ").strip().lower()
                if answer in {"", "y", "yes"}:
                    in_idea = get_idea(match["id"])
            else:
                print(f"  New idea: {verdict.reason}")

        if in_idea:
            print(f"Updating the plan for Idea #{in_idea['id']}...")
            current = IdeaPlan.model_validate_json(in_idea["plan"])
            plan = revise_plan(in_idea["title"], in_idea["raw_text"], current, user_input)
            update_idea(in_idea["id"], user_input, plan)
            print(f"\nUpdated Idea #{in_idea['id']}: {in_idea['title']}")
            print_plan(plan)
            continue

        print("Planning idea...")
        plan = plan_idea(user_input, card)
        idea_id = save_idea(user_input, card, plan, embedding)

        print(f"\nSaved as Idea #{idea_id}: {card.title}")
        print_plan(plan)


if __name__ == "__main__":
    main()
