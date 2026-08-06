from fastapi import APIRouter, Request

from app.core.exceptions import ServiceError
from app.core.responses import success_response
from app.schemas.health import HealthResponse
from app.schemas.response import APIResponse

router = APIRouter()


@router.get("/health", response_model=APIResponse[HealthResponse], summary="Health check")
async def health_check(request: Request) -> APIResponse[HealthResponse]:
    # app.state.bootstrap_ok is set in main.py's lifespan(): False means
    # _bootstrap_infra() (migrations, S3/SQS/Weaviate setup, RBAC/settings
    # seeding) failed on this process's boot. That failure is only logged,
    # not fatal - the process keeps running - but the Docker healthcheck
    # (Dockerfile) hits exactly this endpoint, and it must not report
    # "healthy" for a process that never actually reached its database,
    # storage, or vector store. Defaults to True if the attribute is
    # missing entirely, e.g. under TestClient, which never runs the real
    # lifespan.
    if not getattr(request.app.state, "bootstrap_ok", True):
        raise ServiceError("Infrastructure bootstrap failed on startup", status_code=503)
    return success_response(data=HealthResponse(status="ok"), message="Service is healthy")
