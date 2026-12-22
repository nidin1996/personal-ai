from pydantic import BaseModel, Field, field_validator

TAG_COUNT = 5


class ConceptCard(BaseModel):
    title: str = Field(description="Short, memorable 3-6 word title for the idea.")
    tags: list[str] = Field(
        description=f"Exactly {TAG_COUNT} short, lowercase topic tags for grouping ideas.",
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


class Phase(BaseModel):
    goal: str = Field(description="What this phase must achieve, in one sentence.")
    tasks: list[str] = Field(description="3-6 concrete tasks to carry out in this phase.")
    deliverables: list[str] = Field(description="1-4 outputs that mark this phase as done.")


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
