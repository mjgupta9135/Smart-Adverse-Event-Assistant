from typing import Literal
from pydantic import BaseModel, Field


class ScreenTextRequest(BaseModel):
    text: str = Field(..., min_length=1, description="Text to screen via Google Cloud Model Armor.")
    mode: Literal["input", "output"] = Field(
        default="input",
        description="Use 'input' for user/extracted text and 'output' for Gemini-generated narratives.",
    )
    context: str = Field(
        default="manual_api_test",
        description="Audit label logged alongside screening results.",
    )


class SafetyConfigResponse(BaseModel):
    enabled: bool
    project_id: str
    location: str
    template_id: str
    fail_closed: bool