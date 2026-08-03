from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.exceptions import ServiceError
from app.core.responses import success_response
from app.db.models import User
from app.schemas.document import DocumentStatus, PresignedUpload, PresignRequest
from app.schemas.response import APIResponse
from app.services.documents import create_document, get_document_for_user
from app.services.storage import get_storage

router = APIRouter()


@router.post(
    "/pdfs/presign",
    response_model=APIResponse[list[PresignedUpload]],
    summary="Get presigned upload URLs for one or more PDFs",
)
async def presign_uploads(
    payload: PresignRequest, user: User = Depends(get_current_user)
) -> APIResponse[list[PresignedUpload]]:
    settings = get_settings()
    storage = get_storage()
    max_size_bytes = settings.pdf_max_upload_mb * 1024 * 1024

    uploads: list[PresignedUpload] = []
    for file_name in payload.file_names:
        document = await create_document(file_name, user.id)
        presigned = storage.presign_post(document.s3_key, "application/pdf", max_size_bytes)
        uploads.append(
            PresignedUpload(
                document_id=document.id,
                file_name=file_name,
                upload_url=presigned["url"],
                upload_fields=presigned["fields"],
            )
        )

    return success_response(data=uploads, message="Presigned upload URLs generated")


@router.get(
    "/pdfs/{document_id}",
    response_model=APIResponse[DocumentStatus],
    summary="Get PDF processing status",
)
async def get_pdf_status(
    document_id: str, user: User = Depends(get_current_user)
) -> APIResponse[DocumentStatus]:
    document = await get_document_for_user(document_id, user.id)
    if document is None:
        raise ServiceError("Document not found", status_code=404)

    return success_response(
        data=DocumentStatus.model_validate(document), message="Document status retrieved"
    )
