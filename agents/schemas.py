from typing import Literal
from pydantic import BaseModel, Field, field_validator

TAG_COUNT = 5


class ConceptCard(BaseModel):
    title: str = Field(description="Short, memorable 3-6 word title for the idea.")
    scope: str = Field(
        description="1-2 plain sentences stating the problem, who it is for, and the core "
        "solution. Used to compare ideas, so be specific and leave out filler."
    )
    tags: list[str] = Field(
        description=f"Exactly {TAG_COUNT} short, lowercase topic tags for grouping ideas into categories.",
        min_length=TAG_COUNT,
        max_length=TAG_COUNT,
    )

    @field_validator("tags", mode="before")
    @classmethod
    def normalize_tags(cls, tags: list[str]) -> list[str]:
        # Lowercase, trim, drop blanks/duplicates, and keep the first 5 so a
        # slightly over-eager model doesn't fail validation.
        seen: list[str] = []
        for tag in tags:
            tag = str(tag).strip().lower()
            if tag and tag not in seen:
                seen.append(tag)
        return seen[:TAG_COUNT]


class ContinuationVerdict(BaseModel):
    is_continuation: bool = Field(
        description="True only if the new idea extends, refines or adds to one of the "
        "candidate ideas. False if it is a different idea, even on a similar topic."
    )
    idea_id: int | None = Field(
        default=None, description="The id of the idea it continues, or null if none."
    )
    reason: str = Field(description="One sentence explaining the decision.")


Priority = Literal["low", "medium", "high", "urgent"]


class PlanTask(BaseModel):
    name: str = Field(description="Short task name, 2-5 words, starting with a verb (e.g. 'Design color picker UI').")
    detail: str = Field(
        default="", description="One sentence saying what exactly the task involves."
    )
    duration_days: int = Field(
        default=1, ge=1, le=20,
        description="Estimated effort in working days for one person (1-20).",
    )
    priority: Priority = Field(default="medium", description="low, medium, high or urgent.")
    parallel: bool = Field(
        default=False,
        description="True if this task can run at the same time as the previous task in "
        "this phase (it does not need that task's result). False if it must wait for it.",
    )


class Phase(BaseModel):
    goal: str = Field(description="What this phase must achieve, in one sentence.")
    milestone: str = Field(
        default="",
        description="Short name for the moment this phase is done, 2-5 words, naming what "
        "was achieved (e.g. 'Requirements signed off', 'Beta in users' hands').",
    )
    tasks: list[PlanTask] = Field(description="3-6 concrete tasks to carry out in this phase.")
    deliverables: list[str] = Field(description="1-4 outputs that mark this phase as done.")

    @field_validator("tasks", mode="before")
    @classmethod
    def accept_plain_strings(cls, tasks: list) -> list:
        # Plans saved before tasks had durations stored plain strings.
        return [{"name": t} if isinstance(t, str) else t for t in tasks]


class IdeaPlan(BaseModel):
    initiation: Phase = Field(
        description="Define the idea, validate the problem, identify stakeholders and decide go/no-go."
    )
    planning: Phase = Field(
        description="Set scope, milestones, resources, budget, and risks."
    )
    execution: Phase = Field(
        description="Build, test, and launch the solution while tracking progress."
    )
    closure: Phase = Field(
        description="Hand over, measure results against goals, and capture lessons learned."
    )


class TimeBlock(BaseModel):
    task_id: str = Field(description="The id of the task from the list you were given.")
    start: str = Field(description="Start time today, 24-hour HH:MM.")
    end: str = Field(description="End time today, 24-hour HH:MM.")
    reason: str = Field(description="Very short reason for this slot and length.")


class TimeBlockPlan(BaseModel):
    blocks: list[TimeBlock] = Field(description="Focus blocks for today, in time order.")


class CopilotIntent(BaseModel):
    intent: Literal["new_idea", "revise_idea", "edit_schedule"] = Field(
        description=(
            "new_idea: the user describes a new idea or project to plan. "
            "revise_idea: the user changes what the idea is (adds or drops features, "
            "pivots, changes audience or scope). "
            "edit_schedule: anything else, such as moving dates, changing durations, "
            "statuses or owners, deleting tasks, or asking a question about the plan."
        )
    )


class ContextualizedMessage(BaseModel):
    standalone: str = Field(
        description="The user's latest message rewritten so it makes sense on its own: "
        "replace 'it', 'that', 'the app' etc. with what they refer to. Keep the user's "
        "meaning and wording otherwise; do not add new requirements."
    )
    about_focused_idea: bool = Field(
        description="True if the message changes, extends or refers to the idea in focus. "
        "False if it introduces a different idea."
    )

Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ALL_DAYS: list[str] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class ManualEntry(BaseModel):
    """A recurring commitment typed in by hand (e.g. 'apply for jobs 1h every
    weekday'). Not an idea: no extraction or planning, it goes straight into
    the calendar as a protected, recurring time slot."""

    title: str = Field(description="Short name for the calendar event, 2-6 words (e.g. 'Apply for jobs').")
    minutes: int | None = Field(
        default=None, ge=5, le=480,
        description="Length of each session in minutes. null if the user did not say.",
    )
    days: list[Weekday] = Field(
        default_factory=lambda: list(ALL_DAYS),
        description="Days it repeats on. Every day unless the user says otherwise "
        "('weekdays' = mon-fri, 'weekends' = sat-sun).",
    )
    window: Literal["morning", "afternoon", "evening", "any"] = Field(
        default="any",
        description="Preferred part of the day: morning (06-12), afternoon (12-17), "
        "evening (17-22), or any (working hours).",
    )
    at_time: str | None = Field(
        default=None, description="Exact start time HH:MM (24h) if the user gave one, else null."
    )
    start_date: str | None = Field(
        default=None, description="First day YYYY-MM-DD if the user gave one, else null (today)."
    )
    end_date: str | None = Field(
        default=None,
        description="Last day YYYY-MM-DD if the user gave a period or deadline, else null "
        "(repeat indefinitely).",
    )
    notes: str = Field(default="", description="Anything else the user said that belongs in the event description.")

    @field_validator("days", mode="before")
    @classmethod
    def normalize_days(cls, days):
        if not days:
            return list(ALL_DAYS)
        out = []
        for d in days:
            d = str(d).strip().lower()[:3]
            if d in ALL_DAYS and d not in out:
                out.append(d)
        return sorted(out, key=ALL_DAYS.index) or list(ALL_DAYS)
