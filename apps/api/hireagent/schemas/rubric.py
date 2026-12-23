"""Rubric: 4 to 8 criteria generated from a JD, editable by the recruiter (jobs.rubric)."""

from pydantic import BaseModel, Field, field_validator, model_validator

MIN_CRITERIA, MAX_CRITERIA = 4, 8
# Total needed to be shortlisted, for a job whose level nobody has calibrated (HA-38).
DEFAULT_SHORTLIST = 3.5


class Criterion(BaseModel):
    name: str = Field(description="Short label, e.g. 'Python backend'")
    description: str = Field(
        description="What a strong candidate shows for this criterion, checkable in a CV"
    )
    weight: float = Field(description="Relative importance; normalised to sum to 1")
    must_have: bool = Field(description="True only for requirements the JD marks as mandatory")


class Rubric(BaseModel):
    criteria: list[Criterion]

    @field_validator("criteria")
    @classmethod
    def _count(cls, v: list[Criterion]) -> list[Criterion]:
        if not MIN_CRITERIA <= len(v) <= MAX_CRITERIA:
            raise ValueError(f"rubric needs {MIN_CRITERIA}-{MAX_CRITERIA} criteria, got {len(v)}")
        names = [c.name.strip().lower() for c in v]
        if len(set(names)) != len(names):
            raise ValueError("criterion names must be unique")
        return v

    @model_validator(mode="after")
    def _normalise(self) -> "Rubric":
        weights = [max(c.weight, 0.0) for c in self.criteria]
        total = sum(weights)
        if total <= 0:
            weights, total = [1.0] * len(self.criteria), float(len(self.criteria))
        for c, w in zip(self.criteria, weights, strict=True):
            c.weight = round(w / total, 4)
        return self


class RubricDraft(BaseModel):
    """What the LLM returns: integer importance 1-5 is easier for small models than ratios."""

    class Item(BaseModel):
        name: str
        description: str
        importance: int = Field(description="1 (minor) to 5 (critical)")
        must_have: bool

    criteria: list[Item]

    def to_rubric(self) -> Rubric:
        """Too many criteria: keep must-haves first, then by importance (stable order)."""
        items = list(self.criteria)
        if len(items) > MAX_CRITERIA:
            ranked = sorted(
                range(len(items)), key=lambda i: (not items[i].must_have, -items[i].importance)
            )
            keep = sorted(ranked[:MAX_CRITERIA])
            items = [items[i] for i in keep]
        seen: set[str] = set()
        unique = []
        for i in items:
            key = i.name.strip().lower()
            if key not in seen:
                seen.add(key)
                unique.append(i)
        return Rubric(
            criteria=[
                Criterion(
                    name=i.name.strip(),
                    description=i.description.strip(),
                    weight=float(min(max(i.importance, 1), 5)),
                    must_have=i.must_have,
                )
                for i in unique
            ]
        )
