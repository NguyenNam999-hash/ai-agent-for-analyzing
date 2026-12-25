from pydantic import BaseModel, ConfigDict


class RequestModel(BaseModel):
    """Base request schema: reject unknown fields such as a client-supplied role."""

    model_config = ConfigDict(extra="forbid")


class ErrorDetail(BaseModel):
    code: str
    message: str
    fields: dict[str, str] | None = None


class ErrorResponse(BaseModel):
    detail: ErrorDetail
