from datetime import date, datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TextItem = Annotated[str, Field(max_length=180)]

DEFAULT_WEIGHTS = {"skills": 30, "role": 20, "education": 15, "experience": 15, "location": 10, "company": 5, "freshness": 5}
DEFAULT_ROLES = [
    "Software Development Engineer", "Associate Software Engineer", "Graduate Engineer Trainee",
    "Python Developer", "Backend Developer", "Full Stack Developer", "AI Engineer", "Machine Learning Engineer",
    "Data Scientist", "Data Analyst", "Business Intelligence Analyst", "Data Engineer", "AI/ML Intern",
    "Software Development Intern", "Research Intern",
]
SUGGESTED_SKILLS = [
    "Python", "Java", "SQL", "JavaScript", "TypeScript", "React", "React Native", "FastAPI", "Flask", "Node.js",
    "PostgreSQL", "Supabase", "machine learning", "Power BI", "Tableau", "REST APIs",
]


def validate_link(value: str) -> str:
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None or parsed.password is not None:
            raise ValueError
        if parsed.port is not None and not 0 < parsed.port <= 65535:
            raise ValueError
    except ValueError as exc:
        raise ValueError("Use an HTTP or HTTPS link without embedded credentials") from exc
    return value


class Payload(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class ProfileData(Payload):
    name: str = Field(default="", max_length=180)
    email: str = Field(default="", max_length=254)
    phone: str = Field(default="", max_length=80)
    location: str = Field(default="", max_length=180)
    summary: str = Field(default="", max_length=4000)
    skills: list[TextItem] = Field(default_factory=list, max_length=180)
    roles: list[TextItem] = Field(default_factory=lambda: DEFAULT_ROLES.copy(), max_length=100)
    locations: list[TextItem] = Field(default_factory=lambda: ["Remote"], max_length=80)
    companies: list[TextItem] = Field(default_factory=list, max_length=80)
    industries: list[TextItem] = Field(default_factory=list, max_length=80)
    education: list[dict[str, Any] | str] = Field(default_factory=list, max_length=50)
    experience: list[dict[str, Any] | str] = Field(default_factory=list, max_length=80)
    projects: list[dict[str, Any] | str] = Field(default_factory=list, max_length=80)
    certifications: list[dict[str, Any] | str] = Field(default_factory=list, max_length=80)
    preferences: dict[str, Any] = Field(default_factory=dict, max_length=40)
    weights: dict[str, float] = Field(default_factory=lambda: DEFAULT_WEIGHTS.copy())
    verified: bool = False

    @field_validator("weights")
    @classmethod
    def verify_weights(cls, weights):
        if set(weights) != set(DEFAULT_WEIGHTS) or any(not 0 <= weight <= 100 for weight in weights.values()) or not 99.99 <= sum(weights.values()) <= 100.01:
            raise ValueError("Set all seven weights between zero and 100. The total must be 100.")
        return weights


class JobRequirements(Payload):
    deadline: date | None = None
    start_date: date | None = None
    duration_months: int | None = Field(default=None, ge=1, le=60)
    graduation_year: int | None = Field(default=None, ge=1900, le=2200)
    degree: str = Field(default="", max_length=100)
    min_years_experience: float | None = Field(default=None, ge=0, le=100)
    location: str = Field(default="", max_length=180)
    work_authorization: str = Field(default="", max_length=180)
    skills: list[TextItem] = Field(default_factory=list, max_length=60)
    reviewed: bool = False


class JobInput(Payload):
    title: str = Field(min_length=1, max_length=250)
    company: str = Field(min_length=1, max_length=160)
    location: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=100_000)
    url: str = Field(min_length=12, max_length=1500)
    source: str = Field(default="manual", min_length=1, max_length=80)
    external_id: str = Field(default="", max_length=350)
    posted_at: datetime | None = None
    requirements: JobRequirements = Field(default_factory=JobRequirements)
    industry: str = Field(default="", max_length=120)
    salary_min: int | None = Field(default=None, ge=0, le=2_000_000_000)
    salary_max: int | None = Field(default=None, ge=0, le=2_000_000_000)
    currency: str = Field(default="", max_length=12)

    _validate_url = field_validator("url")(validate_link)

    @model_validator(mode="after")
    def validate_compensation(self):
        if self.salary_min is not None and self.salary_max is not None and self.salary_min > self.salary_max:
            raise ValueError("Minimum salary cannot exceed maximum salary")
        return self


class ShortlistInput(Payload):
    shortlisted: bool = True


class ResearchInput(Payload):
    website: str = Field(default="", max_length=1500)
    overview: str = Field(default="", max_length=5000)
    review_notes: str = Field(default="", max_length=5000)
    verified_by_user: bool = False

    @field_validator("website")
    @classmethod
    def check_website(cls, value: str) -> str:
        return validate_link(value) if value else value


class ApproveInput(Payload):
    content_hash: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]+$")
    confirm_sensitive: bool = False


class BatchApproveInput(Payload):
    approvals: dict[int, str] = Field(min_length=1, max_length=100)
    confirm_sensitive: bool = False


class TransitionInput(Payload):
    status: str = Field(min_length=1, max_length=40)
    note: str = Field(default="", max_length=4000)
    reference: str = Field(default="", max_length=250)
    evidence: str = Field(default="", max_length=6000)


class ApplicationEdit(Payload):
    content_hash: str = Field(min_length=64, max_length=64)
    cover_letter: str | None = Field(default=None, max_length=12000)
    answers: dict[str, str] | None = Field(default=None, max_length=50)
    requires_information: list[str] | None = Field(default=None, max_length=50)


class ResumeInput(Payload):
    title: str = Field(min_length=1, max_length=150)
    text: str = Field(min_length=1, max_length=100_000)
    verified: bool = False


class TailorInput(Payload):
    job_id: int = Field(gt=0)


class AnswerInput(Payload):
    question: str = Field(min_length=1, max_length=350)
    answer: str = Field(min_length=1, max_length=5000)
    sensitive: bool = False


class RecruiterInput(Payload):
    name: str = Field(min_length=1, max_length=180)
    company: str = Field(min_length=1, max_length=160)
    role: str = Field(default="", max_length=180)
    location: str = Field(default="", max_length=180)
    alumni: str = Field(default="", max_length=180)
    contact: str = Field(default="", max_length=300)
    source: str = Field(default="", max_length=500)
    notes: str = Field(default="", max_length=8000)
    follow_up_at: datetime | None = None


class RecruiterDraftInput(Payload):
    kind: Literal["connection", "message", "email", "follow_up", "inmail", "internship_inquiry", "referral", "introduction"] = "message"
    job_id: int | None = None


class InterviewInput(Payload):
    application_id: int | None = None
    title: str = Field(min_length=1, max_length=220)
    scheduled_at: datetime | None = None
    kind: str = Field(default="Interview", max_length=80)
    notes: str = Field(default="", max_length=12000)


class ProgressInput(Payload):
    completed: list[TextItem] = Field(default_factory=list, max_length=40)


class SavedSearchInput(Payload):
    name: str = Field(min_length=1, max_length=150)
    filters: dict[str, Any] = Field(default_factory=dict, max_length=30)
