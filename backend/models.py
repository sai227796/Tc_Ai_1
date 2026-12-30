import os
import uuid
from datetime import datetime, timezone
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field
from sqlalchemy import JSON, Column, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

load_dotenv()
languages = "Python Java C C++ JavaScript TypeScript C# Go Rust PHP Ruby Kotlin Swift SQL HTML CSS".split()
supported = languages[:5]
Base = declarative_base()
engine = create_engine(
    (os.getenv("DATABASE_URL") or "sqlite:///trust.db").replace("postgres://","postgresql+psycopg://",1).replace("postgresql://","postgresql+psycopg://",1), pool_pre_ping=True
)
Session = sessionmaker(engine, expire_on_commit=False)


class Conversation(Base):
    __tablename__ = "conversations"
    id = Column(String, primary_key=True, default=lambda: uuid.uuid4().hex)
    title = Column(String, nullable=False)
    updated = Column(String, default=lambda: datetime.now(timezone.utc).isoformat())
    messages = Column(JSON, default=list)


class Case(BaseModel):
    input: str = Field(default="", max_length=12000)
    expected: str | None = Field(default=None, max_length=12000)
    kind: str = Field(default="custom", max_length=60)


class Program(BaseModel):
    language: str = Field(max_length=50)
    code: str = Field(min_length=1, max_length=60000)
    cases: list[Case] = Field(default_factory=list, max_length=10)
    function: str = Field(default="", pattern=r"^[A-Za-z_]\w{0,63}$|^$")


class Question(BaseModel):
    prompt: str = Field(min_length=1, max_length=62000)
    language: str = Field(default="Auto Detect", max_length=50)
    id: str | None = None
    cases: list[Case] = Field(default_factory=list, max_length=10)


class Title(BaseModel):
    title: str = Field(min_length=1, max_length=100)


class Plan(BaseModel):
    language: str
    difficulty: Literal["Easy", "Medium", "Hard"]
    intent: Literal[
        "practice",
        "explain",
        "hint",
        "clarify",
        "generate",
        "debug",
        "optimize",
        "convert",
        "verify",
    ]
    level: Literal["beginner", "intermediate", "advanced"]
    task: str = Field(
        min_length=1,
        description="Current self-contained request with references resolved; preserve requested quantities, format and constraints.",
    )
    contract: str
    invalid_input_rule: str = Field(
        default="",
        description="Quote the user's explicit rule for what stdout must contain for invalid inputs. Empty when unspecified.",
    )
    source_excerpt: str = Field(
        default="",
        description="For debugging, quote a short exact fragment of the actual broken code or error in the current question or history. Empty if none.",
    )
    requested_count: int = Field(
        default=0,
        ge=0,
        description="Explicit number of requested practice exercises only. Zero if no count was specified.",
    )
    continue_list: bool = Field(
        default=False,
        description="True only when requesting more items in the same exercise series.",
    )

    @property
    def executable(self):
        return self.intent in {"generate", "debug", "optimize", "convert", "verify"}


class Exercises(BaseModel):
    exercises: list[str] = Field(min_length=1)


class Solution(BaseModel):
    code: str = Field(min_length=1, max_length=60000)
    explanation: str
    time: str
    space: str
    sample: str


class Suite(BaseModel):
    cases: list[Case]


class Review(BaseModel):
    ok: bool
    feedback: str


class Draft(Plan):
    solution: Solution | None = None
