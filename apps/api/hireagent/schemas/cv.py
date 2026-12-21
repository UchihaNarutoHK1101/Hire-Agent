"""ParsedCV: what the Parser extracts from CV text. Stored in candidates.parsed (jsonb).

Every field is required (nullable where it can be missing): with JSON-schema decoding,
optional keys let small local models skip whole sections instead of extracting them.
"""

from pydantic import BaseModel, Field


class Experience(BaseModel):
    title: str
    company: str
    start: str | None = Field(description="YYYY-MM or YYYY, as written in the CV")
    end: str | None = Field(description="YYYY-MM or YYYY; null if current or not stated")
    description: str
    skills: list[str]


class Education(BaseModel):
    school: str
    degree: str | None
    field: str | None
    start: str | None
    end: str | None
    gpa: str | None


class Project(BaseModel):
    name: str
    description: str
    technologies: list[str]
    url: str | None


class Language(BaseModel):
    name: str
    level: str | None


class ParsedCV(BaseModel):
    # Contact and personal fields: the Anonymizer removes them before the Matcher.
    full_name: str | None
    email: str | None
    phone: str | None
    location: str | None
    headline: str | None
    summary: str | None
    skills: list[str]
    experiences: list[Experience]
    education: list[Education]
    projects: list[Project]
    certifications: list[str]
    languages: list[Language]
    years_of_experience: float = Field(
        description="Total paid work experience in years; internships count, study does not"
    )

    @classmethod
    def empty(cls) -> "ParsedCV":
        return cls(
            full_name=None,
            email=None,
            phone=None,
            location=None,
            headline=None,
            summary=None,
            skills=[],
            experiences=[],
            education=[],
            projects=[],
            certifications=[],
            languages=[],
            years_of_experience=0.0,
        )
