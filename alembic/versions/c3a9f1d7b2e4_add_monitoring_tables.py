"""add monitoring: question and ingestion runs, reranker calls

Revision ID: c3a9f1d7b2e4
Revises: b7d41c9e5a10
Create Date: 2026-11-30

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c3a9f1d7b2e4"
down_revision: str | Sequence[str] | None = "b7d41c9e5a10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "question_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        # Plain ids, not foreign keys: the measurements outlive a deleted chat.
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("intent", sa.String(length=20), nullable=True),
        sa.Column("llm_provider", sa.String(length=50), nullable=True),
        sa.Column("llm_model", sa.String(length=255), nullable=True),
        sa.Column("total_ms", sa.Integer(), nullable=False),
        sa.Column("first_token_ms", sa.Integer(), nullable=True),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("retrieved", sa.Integer(), nullable=True),
        sa.Column("cited", sa.Integer(), nullable=True),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_question_runs_created_at"), "question_runs", ["created_at"])

    op.create_table(
        "ingestion_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ingestion_runs_created_at"), "ingestion_runs", ["created_at"])
    op.create_index(op.f("ix_ingestion_runs_document_id"), "ingestion_runs", ["document_id"])

    op.drop_constraint("ck_llm_call_type", "llm_calls", type_="check")
    op.create_check_constraint(
        "ck_llm_call_type", "llm_calls", "call_type IN ('llm', 'embedding', 'rerank')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM llm_calls WHERE call_type = 'rerank'")
    op.drop_constraint("ck_llm_call_type", "llm_calls", type_="check")
    op.create_check_constraint("ck_llm_call_type", "llm_calls", "call_type IN ('llm', 'embedding')")
    op.drop_index(op.f("ix_ingestion_runs_document_id"), table_name="ingestion_runs")
    op.drop_index(op.f("ix_ingestion_runs_created_at"), table_name="ingestion_runs")
    op.drop_table("ingestion_runs")
    op.drop_index(op.f("ix_question_runs_created_at"), table_name="question_runs")
    op.drop_table("question_runs")
