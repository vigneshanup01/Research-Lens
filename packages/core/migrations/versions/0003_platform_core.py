"""platform core: auth, workspace membership, stage-based pipeline

- users.password_hash, and refresh_tokens for rotating refresh tokens
- workspace_members (owners are backfilled as members)
- document_status gains one value per pipeline stage
  (uploaded → parsing → classifying → extracting → embedding → indexed | failed)
- jobs are unique per (document, stage)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-05

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_DOCUMENT_STATUSES = (
    "uploaded",
    "parsing",
    "classifying",
    "extracting",
    "embedding",
    "indexed",
    "failed",
)
OLD_DOCUMENT_STATUSES = ("uploaded", "parsing", "parsed", "indexing", "indexed", "failed")


def _swap_document_status(values: tuple[str, ...], mapping: dict[str, str]) -> None:
    """Replace the document_status enum (Postgres cannot drop enum values)."""
    op.execute("ALTER TYPE document_status RENAME TO document_status_old")
    sa.Enum(*values, name="document_status").create(op.get_bind())
    cases = " ".join(f"WHEN '{old}' THEN '{new}'" for old, new in mapping.items())
    op.execute(
        "ALTER TABLE documents ALTER COLUMN status TYPE document_status USING "
        f"(CASE status::text {cases} ELSE status::text END)::document_status"
    )
    op.execute("DROP TYPE document_status_old")


def upgrade() -> None:
    # Users get a password. Pre-existing rows (none outside dev) get an
    # unusable hash, so they can only come back through a reset.
    op.add_column("users", sa.Column("password_hash", sa.String(length=255), nullable=True))
    op.execute("UPDATE users SET password_hash = '!' WHERE password_hash IS NULL")
    op.alter_column("users", "password_hash", nullable=False)

    op.create_table(
        "refresh_tokens",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replaced_by", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_refresh_tokens_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refresh_tokens")),
    )
    op.create_index(op.f("ix_refresh_tokens_user_id"), "refresh_tokens", ["user_id"], unique=False)

    op.create_table(
        "workspace_members",
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "role", sa.Enum("owner", "editor", "viewer", name="workspace_role"), nullable=False
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_workspace_members_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_workspace_members_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_members")),
        sa.UniqueConstraint(
            "workspace_id", "user_id", name=op.f("uq_workspace_members_workspace_id_user_id")
        ),
    )
    op.create_index(
        op.f("ix_workspace_members_user_id"), "workspace_members", ["user_id"], unique=False
    )
    op.execute(
        "INSERT INTO workspace_members (id, workspace_id, user_id, role) "
        "SELECT gen_random_uuid(), id, owner_id, 'owner' FROM workspaces"
    )

    _swap_document_status(
        NEW_DOCUMENT_STATUSES, {"parsed": "classifying", "indexing": "embedding"}
    )

    op.create_unique_constraint(op.f("uq_jobs_document_id_type"), "jobs", ["document_id", "type"])


def downgrade() -> None:
    op.drop_constraint(op.f("uq_jobs_document_id_type"), "jobs", type_="unique")

    _swap_document_status(
        OLD_DOCUMENT_STATUSES,
        {"classifying": "parsed", "extracting": "parsed", "embedding": "indexing"},
    )

    op.drop_index(op.f("ix_workspace_members_user_id"), table_name="workspace_members")
    op.drop_table("workspace_members")
    op.execute("DROP TYPE IF EXISTS workspace_role")

    op.drop_index(op.f("ix_refresh_tokens_user_id"), table_name="refresh_tokens")
    op.drop_table("refresh_tokens")

    op.drop_column("users", "password_hash")
