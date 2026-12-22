import json
from agents.extractor import extract_idea
from agents.planner import plan_idea
from agents.schemas import IdeaPlan
from memory.db import get_plan, init_db, list_ideas, save_idea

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


def main():
    init_db()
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
        print(f"  Tags:  {', '.join(card.tags)}")

        print("Planning idea...")
        plan = plan_idea(user_input, card)
        idea_id = save_idea(user_input, card, plan)

        print(f"\nSaved as Idea #{idea_id}: {card.title}")
        print_plan(plan)


if __name__ == "__main__":
    main()
