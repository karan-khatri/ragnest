from fastapi import APIRouter

from app.core.responses import success_response
from app.schemas.health import HealthResponse
from app.schemas.response import APIResponse

router = APIRouter()


@router.get("/health", response_model=APIResponse[HealthResponse], summary="Health check")
async def health_check() -> APIResponse[HealthResponse]:
    return success_response(data=HealthResponse(status="ok"), message="Service is healthy")
