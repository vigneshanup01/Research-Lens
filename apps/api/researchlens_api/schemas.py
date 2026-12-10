"""Request and response bodies."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints
from researchlens_core.db.models import (
    Document,
    DocumentStatus,
    Job,
    JobStatus,
    User,
    Workspace,
    WorkspaceRole,
)
from researchlens_core.pipeline import STAGES, Stage

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
# Argon2 hashes any length, but an unbounded password is a cheap DoS lever.
Password = Annotated[str, StringConstraints(min_length=8, max_length=256)]


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth -------------------------------------------------------------------


class SignupRequest(BaseModel):
    email: EmailStr
    password: Password
    display_name: Name | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class UserOut(ApiModel):
    id: uuid.UUID
    email: str
    display_name: str | None
    created_at: dt.datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut


# --- workspaces ---------------------------------------------------------------


class WorkspaceCreate(BaseModel):
    name: Name
    description: Description | None = None


class WorkspaceUpdate(BaseModel):
    name: Name | None = None
    description: Description | None = None


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    role: WorkspaceRole
    document_count: int
    created_at: dt.datetime
    updated_at: dt.datetime

    @classmethod
    def build(cls, workspace: Workspace, role: WorkspaceRole, document_count: int) -> WorkspaceOut:
        return cls(
            id=workspace.id,
            name=workspace.name,
            slug=workspace.slug,
            description=workspace.description,
            role=role,
            document_count=document_count,
            created_at=workspace.created_at,
            updated_at=workspace.updated_at,
        )


class MemberCreate(BaseModel):
    email: EmailStr
    role: Literal[WorkspaceRole.EDITOR, WorkspaceRole.VIEWER] = WorkspaceRole.VIEWER


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str | None
    role: WorkspaceRole
    joined_at: dt.datetime


# --- documents ----------------------------------------------------------------


class StageOut(BaseModel):
    stage: Stage
    status: JobStatus
    attempts: int
    error: str | None
    started_at: dt.datetime | None
    finished_at: dt.datetime | None


class DocumentOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    filename: str
    title: str | None
    mime_type: str
    size_bytes: int | None
    num_pages: int | None
    content_hash: str
    status: DocumentStatus
    error: str | None
    stages: list[StageOut]
    progress: float = Field(description="Fraction of pipeline stages finished, 0 to 1.")
    duplicate: bool = Field(
        default=False, description="True when an upload matched a document already here."
    )
    created_at: dt.datetime
    updated_at: dt.datetime

    @classmethod
    def build(cls, document: Document, jobs: list[Job], *, duplicate: bool = False) -> DocumentOut:
        stages = [
            StageOut(
                stage=Stage(job.type.value),
                status=job.status,
                attempts=job.attempts,
                error=job.error,
                started_at=job.started_at,
                finished_at=job.finished_at,
            )
            for job in jobs
        ]
        done = sum(1 for job in jobs if job.status is JobStatus.SUCCEEDED)
        return cls(
            id=document.id,
            workspace_id=document.workspace_id,
            filename=document.filename,
            title=document.title,
            mime_type=document.mime_type,
            size_bytes=document.size_bytes,
            num_pages=document.num_pages,
            content_hash=document.content_hash,
            status=document.status,
            error=document.error,
            stages=stages,
            progress=round(done / len(STAGES), 4),
            duplicate=duplicate,
            created_at=document.created_at,
            updated_at=document.updated_at,
        )


def user_out(user: User) -> UserOut:
    return UserOut.model_validate(user)
