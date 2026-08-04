from fastapi import APIRouter

from app.api.v1.endpoints.admin import router as admin_router
from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.endpoints.chat import router as chat_router
from app.api.v1.endpoints.health import router as health_router
from app.api.v1.endpoints.pdfs import router as pdfs_router
from app.api.v1.endpoints.workspaces import router as workspaces_router

router = APIRouter()
router.include_router(health_router, tags=["health"])
router.include_router(auth_router, tags=["auth"])
router.include_router(workspaces_router, tags=["workspaces"])
router.include_router(pdfs_router, tags=["pdfs"])
router.include_router(chat_router, tags=["chat"])
router.include_router(admin_router, tags=["admin"])
