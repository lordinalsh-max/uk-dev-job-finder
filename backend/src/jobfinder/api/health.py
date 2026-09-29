from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from jobfinder import __version__

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    server_time: datetime


@router.get("/health", operation_id="getHealth")
def get_health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__, server_time=datetime.now(UTC))
