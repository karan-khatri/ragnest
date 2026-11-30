from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.exceptions import ServiceError
from app.core.responses import success_response
from app.db.models import Document, User
from app.schemas.document import (
    ConversationPresignRequest,
    DocumentFile,
    DocumentStatus,
    PresignedUpload,
    PresignRequest,
)
from app.schemas.response import APIResponse
from app.services.conversations import get_conversation_for_user
from app.services.documents import (
    PARSED_UPLOAD_ALLOWED_STATUSES,
    create_document,
    delete_document,
    get_document_for_workspace_member,
    list_documents_for_workspace,
    parsed_key_for,
    parsed_upload_pending,
)
from app.services.permissions import WORKSPACE_DOCUMENTS_DELETE, user_has_workspace_permission
from app.services.storage import get_storage
from app.services.workspaces import is_member

router = APIRouter()


async def _to_status(document: Document) -> DocumentStatus:
    status = DocumentStatus.model_validate(document)
    status.parsed_upload_pending = await parsed_upload_pending(document)
    return status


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
        document = await create_document(
            file_name, user.id, payload.workspace_id, parser=payload.parser
        )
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


@router.post(
    "/pdfs/{document_id}/parsed/presign",
    response_model=APIResponse[PresignedUpload],
    summary="Get a presigned upload URL for a Docling document's parsed JSON (zip)",
)
async def presign_parsed_upload(
    document_id: str, user: User = Depends(get_current_user)
) -> APIResponse[PresignedUpload]:
    """The offline (Colab) Docling run produces a zip of part_*.json files;
    uploading it to parsed/<document_id>/parts.zip triggers ingestion through
    the same S3 -> SQS -> worker path as the PDF. Only the uploader, or
    someone who may delete the workspace's documents, can supply it - the
    parsed text becomes what the document's answers are built from."""
    document = await get_document_for_workspace_member(document_id, user.id)
    if document is None:
        raise ServiceError("Document not found", status_code=404)
    if document.user_id != user.id and not await user_has_workspace_permission(
        user.id, document.workspace_id, WORKSPACE_DOCUMENTS_DELETE
    ):
        raise ServiceError(
            "You don't have permission to upload parsed output for this document", status_code=403
        )
    if document.parser != "docling":
        raise ServiceError("This document is not a Docling document", status_code=400)
    if document.status not in PARSED_UPLOAD_ALLOWED_STATUSES:
        raise ServiceError(
            f"The document is {document.status!r}; parsed output can only be uploaded "
            "before processing starts or after a failure",
            status_code=409,
        )

    settings = get_settings()
    presigned = get_storage().presign_post(
        parsed_key_for(document.id), "application/zip", settings.pdf_max_upload_mb * 1024 * 1024
    )
    return success_response(
        data=PresignedUpload(
            document_id=document.id,
            file_name="parts.zip",
            upload_url=presigned["url"],
            upload_fields=presigned["fields"],
        ),
        message="Presigned upload URL generated",
    )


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
        data=[await _to_status(document) for document in documents],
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
        data=await _to_status(document), message="Document status retrieved"
    )


@router.get(
    "/pdfs/{document_id}/file",
    response_model=APIResponse[DocumentFile],
    summary="Get a short-lived link to read a document's PDF",
)
async def get_pdf_file(
    document_id: str, user: User = Depends(get_current_user)
) -> APIResponse[DocumentFile]:
    document = await get_document_for_workspace_member(document_id, user.id)
    # A file attached to a chat is private to whoever owns that chat.
    if document is None or (
        document.conversation_id is not None
        and await get_conversation_for_user(document.conversation_id, user.id) is None
    ):
        raise ServiceError("Document not found", status_code=404)

    storage = get_storage()
    if await storage.object_modified_at(document.s3_key) is None:
        raise ServiceError("This document's file is no longer in storage", status_code=404)

    return success_response(
        data=DocumentFile(
            document_id=document.id,
            file_name=document.original_filename,
            url=storage.presign_get(document.s3_key),
        ),
        message="File link created",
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
            file_name,
            user.id,
            conversation.workspace_id,
            conversation_id=conversation.id,
            parser=payload.parser,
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
        data=[await _to_status(document) for document in documents],
        message="Documents retrieved",
    )
