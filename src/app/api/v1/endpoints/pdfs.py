from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.exceptions import ServiceError
from app.core.responses import success_response
from app.db.models import User
from app.schemas.document import (
    ConversationPresignRequest,
    DocumentStatus,
    PresignedUpload,
    PresignRequest,
)
from app.schemas.response import APIResponse
from app.services.conversations import get_conversation_for_user
from app.services.documents import (
    create_document,
    delete_document,
    get_document_for_workspace_member,
    list_documents_for_workspace,
)
from app.services.permissions import WORKSPACE_DOCUMENTS_DELETE, user_has_workspace_permission
from app.services.storage import get_storage
from app.services.workspaces import is_member

router = APIRouter()


@router.post(
    "/pdfs/presign",
    response_model=APIResponse[list[PresignedUpload]],
    summary="Get presigned upload URLs for one or more PDFs, shared workspace-wide",
)
async def presign_uploads(
    payload: PresignRequest, user: User = Depends(get_current_user)
) -> APIResponse[list[PresignedUpload]]:
    if not await is_member(payload.workspace_id, user.id):
        raise ServiceError("Workspace not found", status_code=404)

    settings = get_settings()
    storage = get_storage()
    max_size_bytes = settings.pdf_max_upload_mb * 1024 * 1024

    uploads: list[PresignedUpload] = []
    for file_name in payload.file_names:
        document = await create_document(file_name, user.id, payload.workspace_id)
        presigned = storage.presign_post(document.s3_key, "application/pdf", max_size_bytes)
        uploads.append(
            PresignedUpload(
                document_id=document.id,
                # The document's own (sanitized - see create_document())
                # filename, not the raw request value, so this response
                # can't disagree with what actually got persisted.
                file_name=document.original_filename,
                upload_url=presigned["url"],
                upload_fields=presigned["fields"],
            )
        )

    return success_response(data=uploads, message="Presigned upload URLs generated")


@router.get(
    "/pdfs",
    response_model=APIResponse[list[DocumentStatus]],
    summary="List a workspace's shared PDFs",
)
async def list_pdfs(
    workspace_id: str, user: User = Depends(get_current_user)
) -> APIResponse[list[DocumentStatus]]:
    if not await is_member(workspace_id, user.id):
        raise ServiceError("Workspace not found", status_code=404)

    documents = await list_documents_for_workspace(workspace_id)
    return success_response(
        data=[DocumentStatus.model_validate(document) for document in documents],
        message="Documents retrieved",
    )


@router.get(
    "/pdfs/{document_id}",
    response_model=APIResponse[DocumentStatus],
    summary="Get PDF processing status",
)
async def get_pdf_status(
    document_id: str, user: User = Depends(get_current_user)
) -> APIResponse[DocumentStatus]:
    document = await get_document_for_workspace_member(document_id, user.id)
    if document is None:
        raise ServiceError("Document not found", status_code=404)

    return success_response(
        data=DocumentStatus.model_validate(document), message="Document status retrieved"
    )


@router.delete(
    "/pdfs/{document_id}",
    response_model=APIResponse[None],
    summary="Delete a document (uploader, or requires workspace.documents.delete)",
)
async def delete_pdf(
    document_id: str, user: User = Depends(get_current_user)
) -> APIResponse[None]:
    document = await get_document_for_workspace_member(document_id, user.id)
    if document is None:
        raise ServiceError("Document not found", status_code=404)
    if document.user_id != user.id and not await user_has_workspace_permission(
        user.id, document.workspace_id, WORKSPACE_DOCUMENTS_DELETE
    ):
        raise ServiceError("You don't have permission to delete this document", status_code=403)

    await delete_document(document_id)
    return success_response(data=None, message="Document deleted")


@router.post(
    "/conversations/{conversation_id}/pdfs/presign",
    response_model=APIResponse[list[PresignedUpload]],
    summary="Get presigned upload URLs for PDFs private to this conversation",
)
async def presign_conversation_uploads(
    conversation_id: str, payload: ConversationPresignRequest, user: User = Depends(get_current_user)
) -> APIResponse[list[PresignedUpload]]:
    conversation = await get_conversation_for_user(conversation_id, user.id)
    if conversation is None:
        raise ServiceError("Conversation not found", status_code=404)

    settings = get_settings()
    storage = get_storage()
    max_size_bytes = settings.pdf_max_upload_mb * 1024 * 1024

    uploads: list[PresignedUpload] = []
    for file_name in payload.file_names:
        document = await create_document(
            file_name, user.id, conversation.workspace_id, conversation_id=conversation.id
        )
        presigned = storage.presign_post(document.s3_key, "application/pdf", max_size_bytes)
        uploads.append(
            PresignedUpload(
                document_id=document.id,
                file_name=document.original_filename,
                upload_url=presigned["url"],
                upload_fields=presigned["fields"],
            )
        )

    return success_response(data=uploads, message="Presigned upload URLs generated")


@router.get(
    "/conversations/{conversation_id}/pdfs",
    response_model=APIResponse[list[DocumentStatus]],
    summary="List PDFs private to this conversation",
)
async def list_conversation_pdfs(
    conversation_id: str, user: User = Depends(get_current_user)
) -> APIResponse[list[DocumentStatus]]:
    conversation = await get_conversation_for_user(conversation_id, user.id)
    if conversation is None:
        raise ServiceError("Conversation not found", status_code=404)

    documents = await list_documents_for_workspace(
        conversation.workspace_id, conversation_id=conversation.id
    )
    return success_response(
        data=[DocumentStatus.model_validate(document) for document in documents],
        message="Documents retrieved",
    )
