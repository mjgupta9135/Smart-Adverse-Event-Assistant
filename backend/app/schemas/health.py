
from pydantic import BaseModel
from datetime import datetime, timezone


class HealthResponse(BaseModel):
    status: str
    application: str
    version: str
    environment: str
    timestamp: datetime
