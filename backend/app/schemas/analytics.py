from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.common import RequestModel


class RunCreateRequest(RequestModel):
    mode: Literal["full", "question"]
    question: str | None = Field(default=None, max_length=2000)
    language: Literal["auto", "en", "vi"] = "auto"

    @field_validator("question", mode="before")
    @classmethod
    def _strip_question(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @model_validator(mode="after")
    def _question_required_for_question_mode(self) -> "RunCreateRequest":
        if self.mode == "question" and not self.question:
            raise ValueError("A non-empty question is required for question mode.")
        return self
