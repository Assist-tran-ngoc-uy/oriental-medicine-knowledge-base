from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import delete, func, or_, select

from app.api.dependencies import CurrentUser, SessionDep, ensure_permission
from app.core.config import get_settings
from app.core.permissions import (
    BENCHMARK_RUN,
    BOOKS_WRITE,
    GROUND_TRUTH_WRITE,
    JOBS_RUN,
    OCR_EDIT,
    OCR_REVIEW,
    TERMINOLOGY_WRITE,
    USERS_MANAGE,
)
from app.core.security import create_token_pair, decode_token, hash_password, verify_password
from app.models.entities import (
    AuditLog,
    BenchmarkMetric,
    BenchmarkRun,
    Book,
    BookEdition,
    BookFile,
    Chunk,
    ChunkSource,
    DocumentPage,
    GroundTruthDataset,
    GroundTruthSample,
    IndexStatus,
    OCRCandidate,
    OCRCoverageIssue,
    OCRCriticalField,
    OCRLine,
    OCRProcessingAttempt,
    OCRRevision,
    OCRValidationIssue,
    OCRVerification,
    OutboxEvent,
    ProcessingJob,
    ProcessingStatus,
    ReviewStatus,
    Role,
    TerminologyAlias,
    TerminologyEntry,
    User,
    VectorIndexRecord,
)
from app.providers.storage.local import LocalStorageProvider
from app.schemas.api import (
    BenchmarkMetricResponse,
    BenchmarkRunCreate,
    BenchmarkRunResponse,
    BookCreate,
    BookResponse,
    BookUpdate,
    ChunkResponse,
    GroundTruthDatasetCreate,
    GroundTruthSampleCreate,
    JobResponse,
    LoginRequest,
    OCRLineResponse,
    OCRLineUpdate,
    PageResponse,
    PaginatedBooks,
    ProcessRequest,
    RefreshRequest,
    RevisionResponse,
    SearchHit,
    SearchRequest,
    TerminologyCreate,
    TerminologyImportResult,
    TerminologyResponse,
    TokenResponse,
    UploadResponse,
    UserCreate,
    UserResponse,
    UserUpdate,
)
from app.services.files import detect_and_validate_file
from app.workers.tasks import dispatch_job

router = APIRouter()
settings = get_settings()


@router.post("/auth/login", response_model=TokenResponse)
async def login(payload: LoginRequest, session: SessionDep) -> TokenResponse:
    user = await session.scalar(select(User).where(User.email == payload.email.casefold()))
    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(status_code=401, detail="Email hoặc mật khẩu không đúng")
    role = await session.get(Role, user.role_id)
    if role is None:
        raise HTTPException(status_code=401, detail="Tài khoản chưa có role hợp lệ")
    return TokenResponse(**create_token_pair(user.id, role.name, user.token_version).__dict__)


@router.post("/auth/refresh", response_model=TokenResponse)
async def refresh_token(payload: RefreshRequest, session: SessionDep) -> TokenResponse:
    claims = decode_token(payload.refresh_token, "refresh")
    user = await session.get(User, claims.user_id) if claims else None
    if (
        claims is None
        or user is None
        or not user.is_active
        or claims.token_version != user.token_version
    ):
        raise HTTPException(status_code=401, detail="Refresh token không hợp lệ")
    role = await session.get(Role, user.role_id)
    if role is None:
        raise HTTPException(status_code=401, detail="Tài khoản chưa có role hợp lệ")
    user.token_version += 1
    await session.commit()
    return TokenResponse(**create_token_pair(user.id, role.name, user.token_version).__dict__)


@router.post("/auth/logout", status_code=204)
async def logout(user: CurrentUser, session: SessionDep) -> None:
    user.token_version += 1
    await session.commit()


@router.get("/auth/me", response_model=UserResponse)
async def me(user: CurrentUser, session: SessionDep) -> UserResponse:
    return await _user_response(session, user)


async def _user_response(session: SessionDep, user: User) -> UserResponse:
    role = await session.get(Role, user.role_id)
    if role is None:
        raise HTTPException(409, "Tài khoản không có role")
    return UserResponse(
        id=user.id,
        email=user.email,
        is_active=user.is_active,
        role=role.name,
        permissions=role.permissions,
    )


@router.get("/users", response_model=list[UserResponse])
async def list_users(session: SessionDep, user: CurrentUser) -> list[UserResponse]:
    await ensure_permission(session, user, USERS_MANAGE)
    users = list((await session.scalars(select(User).order_by(User.email))).all())
    return [await _user_response(session, item) for item in users]


@router.post("/users", response_model=UserResponse, status_code=201)
async def create_user(payload: UserCreate, session: SessionDep, user: CurrentUser) -> UserResponse:
    await ensure_permission(session, user, USERS_MANAGE)
    email = payload.email.casefold().strip()
    if await session.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "Email đã tồn tại")
    role = await session.scalar(select(Role).where(Role.name == payload.role))
    if role is None:
        raise HTTPException(422, "Role không hợp lệ")
    created = User(
        email=email,
        password_hash=hash_password(payload.password),
        role_id=role.id,
    )
    session.add(created)
    await session.flush()
    session.add(
        AuditLog(
            user_id=user.id,
            action="USER_CREATE",
            entity_type="user",
            entity_id=created.id,
            metadata_json={"role": role.name},
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    return await _user_response(session, created)


@router.patch("/users/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: UUID, payload: UserUpdate, session: SessionDep, user: CurrentUser
) -> UserResponse:
    await ensure_permission(session, user, USERS_MANAGE)
    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(404, "Không tìm thấy user")
    if target.id == user.id and payload.is_active is False:
        raise HTTPException(409, "Không thể tự khóa tài khoản đang đăng nhập")
    changed = False
    if payload.role is not None:
        role = await session.scalar(select(Role).where(Role.name == payload.role))
        if role is None:
            raise HTTPException(422, "Role không hợp lệ")
        changed = changed or target.role_id != role.id
        target.role_id = role.id
    if payload.is_active is not None:
        changed = changed or target.is_active != payload.is_active
        target.is_active = payload.is_active
    if payload.password is not None:
        target.password_hash = hash_password(payload.password)
        changed = True
    if changed:
        target.token_version += 1
    session.add(
        AuditLog(
            user_id=user.id,
            action="USER_UPDATE",
            entity_type="user",
            entity_id=target.id,
            metadata_json=payload.model_dump(exclude_none=True, exclude={"password"}),
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    return await _user_response(session, target)


@router.post("/books", response_model=BookResponse, status_code=201)
async def create_book(payload: BookCreate, session: SessionDep, user: CurrentUser) -> Book:
    await ensure_permission(session, user, BOOKS_WRITE)
    values = payload.model_dump(exclude={"publisher", "publication_year", "version_label"})
    book = Book(**values)
    session.add(book)
    await session.flush()
    session.add(
        BookEdition(
            book_id=book.id,
            publisher=payload.publisher,
            publication_year=payload.publication_year,
            version_label=payload.version_label,
        )
    )
    session.add(
        AuditLog(
            user_id=user.id,
            action="BOOK_CREATE",
            entity_type="book",
            entity_id=book.id,
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    await session.refresh(book)
    return book


@router.get("/books", response_model=PaginatedBooks)
async def list_books(
    session: SessionDep,
    _: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    query: str | None = None,
) -> PaginatedBooks:
    statement = select(Book)
    count_statement = select(func.count()).select_from(Book)
    if query:
        condition = or_(Book.title.ilike(f"%{query}%"), Book.author.ilike(f"%{query}%"))
        statement = statement.where(condition)
        count_statement = count_statement.where(condition)
    total = int(await session.scalar(count_statement) or 0)
    books = list(
        (
            await session.scalars(
                statement.order_by(Book.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )
    return PaginatedBooks(
        items=[BookResponse.model_validate(book) for book in books],
        total=total,
        page=page,
        page_size=page_size,
    )


async def _book_or_404(session: SessionDep, book_id: UUID) -> Book:
    book = await session.get(Book, book_id)
    if book is None:
        raise HTTPException(404, "Không tìm thấy sách")
    return book


@router.get("/books/{book_id}", response_model=BookResponse)
async def get_book(book_id: UUID, session: SessionDep, _: CurrentUser) -> Book:
    return await _book_or_404(session, book_id)


@router.get("/books/{book_id}/summary")
async def book_summary(book_id: UUID, session: SessionDep, _: CurrentUser) -> dict[str, Any]:
    await _book_or_404(session, book_id)
    page_base = (
        select(DocumentPage)
        .join(BookFile, BookFile.id == DocumentPage.file_id)
        .join(BookEdition, BookEdition.id == BookFile.edition_id)
        .where(BookEdition.book_id == book_id)
        .subquery()
    )
    total_pages = int(await session.scalar(select(func.count()).select_from(page_base)) or 0)
    ocr_pages = int(
        await session.scalar(
            select(func.count(func.distinct(OCRLine.page_id)))
            .join(DocumentPage, DocumentPage.id == OCRLine.page_id)
            .join(BookFile, BookFile.id == DocumentPage.file_id)
            .join(BookEdition, BookEdition.id == BookFile.edition_id)
            .where(BookEdition.book_id == book_id, OCRLine.is_current.is_(True))
        )
        or 0
    )
    return {
        "book_id": str(book_id),
        "total_pages": total_pages,
        "ocr_completed_pages": ocr_pages,
        "pending_review_pages": int(
            await session.scalar(
                select(func.count())
                .select_from(page_base)
                .where(page_base.c.review_status != ReviewStatus.VERIFIED)
            )
            or 0
        ),
        "issue_count": int(
            await session.scalar(select(func.coalesce(func.sum(page_base.c.issue_count), 0))) or 0
        ),
    }


@router.patch("/books/{book_id}", response_model=BookResponse)
async def update_book(
    book_id: UUID, payload: BookUpdate, session: SessionDep, user: CurrentUser
) -> Book:
    await ensure_permission(session, user, BOOKS_WRITE)
    book = await _book_or_404(session, book_id)
    for name, value in payload.model_dump(exclude_unset=True).items():
        setattr(book, name, value)
    session.add(
        AuditLog(
            user_id=user.id,
            action="BOOK_UPDATE",
            entity_type="book",
            entity_id=book.id,
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    await session.refresh(book)
    return book


@router.delete("/books/{book_id}", status_code=204)
async def delete_book(book_id: UUID, session: SessionDep, user: CurrentUser) -> None:
    await ensure_permission(session, user, BOOKS_WRITE)
    book = await _book_or_404(session, book_id)
    session.add(
        AuditLog(
            user_id=user.id,
            action="BOOK_DELETE",
            entity_type="book",
            entity_id=book.id,
            created_at=datetime.now(UTC),
        )
    )
    await session.delete(book)
    await session.commit()


@router.post("/books/{book_id}/upload", response_model=UploadResponse, status_code=201)
async def upload_book_file(
    book_id: UUID,
    session: SessionDep,
    user: CurrentUser,
    file: Annotated[UploadFile, File()],
) -> UploadResponse:
    await ensure_permission(session, user, BOOKS_WRITE)
    await _book_or_404(session, book_id)
    edition = await session.scalar(
        select(BookEdition).where(BookEdition.book_id == book_id).order_by(BookEdition.created_at)
    )
    if edition is None:
        raise HTTPException(409, "Sách chưa có ấn bản")
    storage = LocalStorageProvider(settings.storage_root, settings.min_free_disk_mb * 1024 * 1024)

    async def chunks():
        while data := await file.read(1024 * 1024):
            yield data

    try:
        relative, sha256, size = await storage.save_stream(
            chunks(), ".bin", settings.max_upload_mb * 1024 * 1024
        )
        path = storage.resolve(relative.as_posix())
        mime_type = detect_and_validate_file(path)
    except (ValueError, OSError) as exc:
        if "path" in locals():
            path.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    existing = await session.scalar(
        select(BookFile).where(BookFile.edition_id == edition.id, BookFile.sha256 == sha256)
    )
    if existing:
        return UploadResponse(
            file_id=existing.id,
            sha256=sha256,
            size_bytes=size,
            mime_type=existing.mime_type,
            duplicate=True,
        )
    record = BookFile(
        edition_id=edition.id,
        original_name=Path(file.filename or "upload").name,
        storage_path=relative.as_posix(),
        mime_type=mime_type,
        size_bytes=size,
        sha256=sha256,
    )
    session.add(record)
    await session.commit()
    await session.refresh(record)
    return UploadResponse(file_id=record.id, sha256=sha256, size_bytes=size, mime_type=mime_type)


async def _create_job(
    book_id: UUID, job_type: str, payload: ProcessRequest, session: SessionDep
) -> ProcessingJob:
    book = await session.scalar(select(Book).where(Book.id == book_id).with_for_update())
    if book is None:
        raise HTTPException(404, "Không tìm thấy sách")
    parameters = payload.model_dump(exclude_none=True)
    active_jobs = await session.scalars(
        select(ProcessingJob).where(
            ProcessingJob.book_id == book_id,
            ProcessingJob.job_type == job_type,
            ProcessingJob.status.in_(
                [ProcessingStatus.QUEUED, ProcessingStatus.PROCESSING, ProcessingStatus.PAUSED]
            ),
        )
    )
    for active in active_jobs:
        active_parameters = {
            key: value
            for key, value in active.parameters.items()
            if key in ProcessRequest.model_fields
        }
        active_request = ProcessRequest.model_validate(active_parameters)
        if active_request.model_dump(exclude_none=True) == parameters:
            return active
    job = ProcessingJob(
        book_id=book_id,
        job_type=job_type,
        status=ProcessingStatus.QUEUED,
        parameters=parameters,
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)
    task_id = dispatch_job(job_type, job.id)
    job.celery_task_id = task_id
    await session.commit()
    return job


@router.post("/books/{book_id}/process", response_model=JobResponse, status_code=202)
async def process_book(
    book_id: UUID, payload: ProcessRequest, session: SessionDep, user: CurrentUser
) -> ProcessingJob:
    await ensure_permission(session, user, JOBS_RUN)
    return await _create_job(book_id, "PROCESS", payload, session)


@router.post("/books/{book_id}/ocr", response_model=JobResponse, status_code=202)
async def ocr_book(
    book_id: UUID, payload: ProcessRequest, session: SessionDep, user: CurrentUser
) -> ProcessingJob:
    await ensure_permission(session, user, JOBS_RUN)
    return await _create_job(book_id, "OCR", payload, session)


@router.post("/books/{book_id}/chunk", response_model=JobResponse, status_code=202)
async def chunk_book(
    book_id: UUID, payload: ProcessRequest, session: SessionDep, user: CurrentUser
) -> ProcessingJob:
    await ensure_permission(session, user, JOBS_RUN)
    return await _create_job(book_id, "CHUNK", payload, session)


@router.post("/books/{book_id}/embed", response_model=JobResponse, status_code=202)
async def embed_book(
    book_id: UUID, payload: ProcessRequest, session: SessionDep, user: CurrentUser
) -> ProcessingJob:
    await ensure_permission(session, user, JOBS_RUN)
    return await _create_job(book_id, "EMBED", payload, session)


@router.post("/books/{book_id}/reindex", response_model=JobResponse, status_code=202)
async def reindex_book(
    book_id: UUID, payload: ProcessRequest, session: SessionDep, user: CurrentUser
) -> ProcessingJob:
    await ensure_permission(session, user, JOBS_RUN)
    return await _create_job(book_id, "REINDEX", payload, session)


@router.get("/books/{book_id}/export", response_model=None)
async def export_book(
    book_id: UUID,
    session: SessionDep,
    _: CurrentUser,
    format: str = "txt",
    mode: str = "all",
    page_start: int | None = Query(default=None, ge=1),
    page_end: int | None = Query(default=None, ge=1),
) -> Response | JSONResponse:
    from app.services.book_export import collect_book_export, export_markdown, export_txt

    if format not in {"txt", "markdown", "json"}:
        raise HTTPException(422, "format hỗ trợ: txt, markdown, json")
    if mode not in {"all", "verified", "raw"}:
        raise HTTPException(422, "mode hỗ trợ: all, verified, raw")
    if page_start and page_end and page_start > page_end:
        raise HTTPException(422, "page_start không được lớn hơn page_end")
    try:
        book, lines = await collect_book_export(
            session,
            book_id,
            page_start,
            page_end,
            mode,  # type: ignore[arg-type]
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    safe_name = "".join(character if character.isalnum() else "-" for character in book.title)
    if format == "json":
        return JSONResponse(
            {
                "book": {"id": str(book.id), "title": book.title, "language": book.language},
                "mode": mode,
                "page_start": page_start,
                "page_end": page_end,
                "lines": [
                    {
                        **item.__dict__,
                        "polygon": item.polygon,
                    }
                    for item in lines
                ],
            },
            headers={
                "Content-Disposition": (
                    "attachment; filename=export.json; "
                    f"filename*=UTF-8''{quote(f'{safe_name}.json')}"
                )
            },
        )
    include_labels = mode != "verified"
    content = (
        export_markdown(book.title, lines, include_labels)
        if format == "markdown"
        else export_txt(book.title, lines, include_labels)
    )
    extension = "md" if format == "markdown" else "txt"
    return Response(
        "\ufeff" + content,
        media_type="text/markdown; charset=utf-8"
        if format == "markdown"
        else "text/plain; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename=export.{extension}; "
                f"filename*=UTF-8''{quote(f'{safe_name}.{extension}')}"
            )
        },
    )


@router.get("/books/{book_id}/pages", response_model=list[PageResponse])
async def list_pages(
    book_id: UUID,
    session: SessionDep,
    _: CurrentUser,
    offset: int = 0,
    limit: int = Query(100, le=200),
) -> list[DocumentPage]:
    pages = await session.scalars(
        select(DocumentPage)
        .join(BookFile, BookFile.id == DocumentPage.file_id)
        .join(BookEdition, BookEdition.id == BookFile.edition_id)
        .where(BookEdition.book_id == book_id)
        .order_by(DocumentPage.page_number)
        .offset(offset)
        .limit(limit)
    )
    return list(pages.all())


@router.get("/pages/{page_id}", response_model=PageResponse)
async def get_page(page_id: UUID, session: SessionDep, _: CurrentUser) -> DocumentPage:
    page = await session.get(DocumentPage, page_id)
    if page is None:
        raise HTTPException(404, "Không tìm thấy trang")
    return page


@router.get("/pages/{page_id}/image")
async def get_page_image(page_id: UUID, session: SessionDep, _: CurrentUser) -> FileResponse:
    page = await session.get(DocumentPage, page_id)
    if page is None or not page.image_path:
        raise HTTPException(404, "Không tìm thấy ảnh trang")
    path = LocalStorageProvider(settings.storage_root).resolve(page.image_path)
    if not path.is_file():
        raise HTTPException(404, "Tệp ảnh không tồn tại")
    return FileResponse(path, media_type="image/webp")


@router.get("/pages/{page_id}/ocr", response_model=list[OCRLineResponse])
async def page_ocr(page_id: UUID, session: SessionDep, _: CurrentUser) -> list[OCRLine]:
    return list(
        (
            await session.scalars(
                select(OCRLine)
                .where(OCRLine.page_id == page_id, OCRLine.is_current.is_(True))
                .order_by(OCRLine.reading_order)
            )
        ).all()
    )


@router.get("/pages/{page_id}/qa")
async def page_quality_assurance(
    page_id: UUID, session: SessionDep, _: CurrentUser
) -> dict[str, Any]:
    coverage = list(
        (
            await session.scalars(
                select(OCRCoverageIssue).where(
                    OCRCoverageIssue.page_id == page_id, OCRCoverageIssue.resolved.is_(False)
                )
            )
        ).all()
    )
    critical = (
        await session.execute(
            select(OCRCriticalField, OCRLine)
            .join(OCRLine, OCRLine.id == OCRCriticalField.ocr_line_id)
            .where(OCRLine.page_id == page_id, OCRLine.is_current.is_(True))
        )
    ).all()
    candidates = (
        await session.scalars(
            select(OCRCandidate)
            .join(OCRProcessingAttempt, OCRProcessingAttempt.id == OCRCandidate.attempt_id)
            .where(OCRProcessingAttempt.page_id == page_id)
        )
    ).all()
    return {
        "coverage_issues": [
            {
                "id": str(item.id),
                "issue_type": item.issue_type,
                "severity": item.severity,
                "polygon": item.polygon,
                "evidence": item.evidence,
            }
            for item in coverage
        ],
        "critical_fields": [
            {
                "id": str(item.id),
                "line_id": str(line.id),
                "field_type": item.field_type,
                "raw_value": item.raw_value,
                "verified": item.verified,
            }
            for item, line in critical
        ],
        "candidates": [
            {
                "id": str(item.id),
                "raw_text": item.raw_text,
                "confidence": item.confidence,
                "polygon": item.polygon,
                "language": item.language,
                "selected": item.selected,
            }
            for item in candidates
        ],
    }


@router.get("/review-queue")
async def review_queue(
    session: SessionDep,
    _: CurrentUser,
    book_id: UUID | None = None,
    page_number: int | None = Query(default=None, ge=1),
    max_confidence: float | None = Query(default=None, ge=0, le=1),
    issue_type: str | None = None,
    review_status: ReviewStatus | None = None,
    severity: str | None = None,
    priority: str | None = None,
    limit: int = Query(default=200, ge=1, le=500),
) -> list[dict[str, Any]]:
    statement = (
        select(OCRValidationIssue, OCRLine, DocumentPage, BookEdition.book_id)
        .join(OCRLine, OCRLine.id == OCRValidationIssue.ocr_line_id)
        .join(DocumentPage, DocumentPage.id == OCRLine.page_id)
        .join(BookFile, BookFile.id == DocumentPage.file_id)
        .join(BookEdition, BookEdition.id == BookFile.edition_id)
        .where(OCRValidationIssue.resolved.is_(False), OCRLine.is_current.is_(True))
    )
    if book_id:
        statement = statement.where(BookEdition.book_id == book_id)
    if page_number:
        statement = statement.where(DocumentPage.page_number == page_number)
    if max_confidence is not None:
        statement = statement.where(OCRLine.confidence <= max_confidence)
    if issue_type:
        statement = statement.where(OCRValidationIssue.issue_type == issue_type)
    if review_status:
        statement = statement.where(OCRLine.review_status == review_status)
    if severity:
        statement = statement.where(OCRValidationIssue.severity == severity)
    if priority:
        statement = statement.where(OCRValidationIssue.priority == priority)
    rows = (await session.execute(statement.limit(limit))).all()
    items: list[dict[str, Any]] = [
        {
            "id": str(issue.id),
            "kind": "VALIDATION",
            "book_id": str(item_book_id),
            "page_id": str(page.id),
            "page_number": page.page_number,
            "line_id": str(line.id),
            "line_index": line.line_index,
            "text": line.corrected_text or line.normalized_text,
            "confidence": line.confidence,
            "polygon": line.polygon,
            "issue_type": issue.issue_type,
            "severity": issue.severity,
            "priority": issue.priority,
            "message": issue.message,
            "review_status": line.review_status.value,
        }
        for issue, line, page, item_book_id in rows
    ]
    critical_statement = (
        select(OCRCriticalField, OCRLine, DocumentPage, BookEdition.book_id)
        .join(OCRLine, OCRLine.id == OCRCriticalField.ocr_line_id)
        .join(DocumentPage, DocumentPage.id == OCRLine.page_id)
        .join(BookFile, BookFile.id == DocumentPage.file_id)
        .join(BookEdition, BookEdition.id == BookFile.edition_id)
        .where(OCRCriticalField.verified.is_(False), OCRLine.is_current.is_(True))
    )
    if book_id:
        critical_statement = critical_statement.where(BookEdition.book_id == book_id)
    critical_rows = (await session.execute(critical_statement.limit(limit))).all()
    items.extend(
        {
            "id": str(field.id),
            "kind": "CRITICAL_FIELD",
            "book_id": str(item_book_id),
            "page_id": str(page.id),
            "page_number": page.page_number,
            "line_id": str(line.id),
            "line_index": line.line_index,
            "text": line.corrected_text or line.normalized_text,
            "confidence": line.confidence,
            "polygon": line.polygon,
            "issue_type": field.field_type,
            "severity": "HIGH",
            "priority": "CRITICAL",
            "message": f"Trường y học cần xác minh: {field.raw_value}",
            "review_status": line.review_status.value,
        }
        for field, line, page, item_book_id in critical_rows
    )
    priority_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    return sorted(
        items,
        key=lambda item: (
            priority_rank.get(str(item["priority"]), 9),
            float(item["confidence"]),
            int(item["page_number"]),
        ),
    )[:limit]


@router.post("/pages/{page_id}/retry", response_model=JobResponse, status_code=202)
async def retry_page(page_id: UUID, session: SessionDep, user: CurrentUser) -> ProcessingJob:
    await ensure_permission(session, user, JOBS_RUN)
    row = (
        await session.execute(
            select(BookEdition.book_id, DocumentPage.page_number)
            .join(BookFile)
            .join(DocumentPage)
            .where(DocumentPage.id == page_id)
        )
    ).one_or_none()
    if not row:
        raise HTTPException(404, "Không tìm thấy trang")
    book_id, page_number = row
    return await _create_job(
        book_id,
        "OCR",
        ProcessRequest(page_start=page_number, page_end=page_number),
        session,
    )


@router.post("/pages/{page_id}/verify", response_model=PageResponse)
async def verify_page(page_id: UUID, session: SessionDep, user: CurrentUser) -> DocumentPage:
    await ensure_permission(session, user, OCR_REVIEW)
    page = await session.get(DocumentPage, page_id)
    if page is None:
        raise HTTPException(404, "Không tìm thấy trang")
    unverified = await session.scalar(
        select(func.count())
        .select_from(OCRLine)
        .where(
            OCRLine.page_id == page.id,
            OCRLine.is_current.is_(True),
            OCRLine.review_status != ReviewStatus.VERIFIED,
        )
    )
    if unverified:
        raise HTTPException(409, "Trang còn dòng OCR chưa được hai lượt kiểm duyệt")
    page.review_status = ReviewStatus.VERIFIED
    await session.commit()
    return page


@router.patch("/ocr-lines/{line_id}", response_model=OCRLineResponse)
async def update_ocr_line(
    line_id: UUID, payload: OCRLineUpdate, session: SessionDep, user: CurrentUser
) -> OCRLine:
    from app.services.verification_workflow import InvalidReviewTransition, validate_transition

    await ensure_permission(session, user, OCR_EDIT)
    line = await session.get(OCRLine, line_id)
    if line is None:
        raise HTTPException(404, "Không tìm thấy dòng OCR")
    if line.version != payload.version:
        raise HTTPException(
            409,
            {"message": "Dữ liệu đã được người khác chỉnh sửa", "current_version": line.version},
        )
    previous = line.corrected_text
    text_changed = (line.corrected_text or line.normalized_text) != payload.corrected_text
    target_status = payload.review_status or line.review_status
    if target_status in {ReviewStatus.NEEDS_SECOND_REVIEW, ReviewStatus.VERIFIED}:
        await ensure_permission(session, user, OCR_REVIEW)
    if text_changed and line.review_status == ReviewStatus.VERIFIED:
        target_status = ReviewStatus.NEEDS_REVIEW
    status_changed = target_status != line.review_status
    try:
        validate_transition(line.review_status, target_status)
    except InvalidReviewTransition as exc:
        raise HTTPException(409, str(exc)) from exc
    if target_status == ReviewStatus.VERIFIED:
        prior_reviewer = await session.scalar(
            select(OCRVerification.reviewer_id).where(
                OCRVerification.ocr_line_id == line.id,
                OCRVerification.source_version == line.version,
                OCRVerification.reviewer_id != user.id,
                OCRVerification.decision == "FIRST_REVIEW_ACCEPTED",
            )
        )
        if prior_reviewer is None:
            raise HTTPException(409, "Cần người kiểm duyệt thứ nhất độc lập trước khi VERIFIED")
    line.corrected_text = payload.corrected_text
    line.version += 1
    line.review_status = target_status
    session.add(
        OCRRevision(
            ocr_line_id=line.id,
            user_id=user.id,
            previous_text=previous,
            new_text=payload.corrected_text,
            reason=payload.reason,
            source_version=payload.version,
        )
    )
    if target_status in {ReviewStatus.NEEDS_SECOND_REVIEW, ReviewStatus.VERIFIED}:
        session.add(
            OCRVerification(
                ocr_line_id=line.id,
                reviewer_id=user.id,
                decision="FIRST_REVIEW_ACCEPTED"
                if target_status == ReviewStatus.NEEDS_SECOND_REVIEW
                else "SECOND_REVIEW_ACCEPTED",
                source_version=line.version
                if target_status == ReviewStatus.NEEDS_SECOND_REVIEW
                else payload.version,
                note=payload.reason,
            )
        )
    if target_status == ReviewStatus.VERIFIED and payload.verify_critical_fields:
        fields = list(
            (
                await session.scalars(
                    select(OCRCriticalField).where(OCRCriticalField.ocr_line_id == line.id)
                )
            ).all()
        )
        for field in fields:
            field.verified = True
            field.verified_by = user.id
            field.verified_value = field.raw_value
            field.version += 1
    affected_chunks: list[UUID] = []
    if text_changed:
        from app.services.derived_content import revoke_content_for_ocr_change

        affected_chunks = await revoke_content_for_ocr_change(session, line.id)
    elif status_changed:
        from app.services.derived_content import mark_chunk_payload_stale

        affected_chunks = await mark_chunk_payload_stale(session, line.id)
    if target_status == ReviewStatus.VERIFIED:
        issues = list(
            (
                await session.scalars(
                    select(OCRValidationIssue).where(
                        OCRValidationIssue.ocr_line_id == line.id,
                        OCRValidationIssue.resolved.is_(False),
                    )
                )
            ).all()
        )
        for issue in issues:
            issue.resolved = True
    session.add(
        OutboxEvent(
            aggregate_type="ocr_line",
            aggregate_id=line.id,
            event_type="OCR_LINE_CHANGED" if text_changed else "OCR_REVIEW_STATUS_CHANGED",
            payload={
                "page_id": str(line.page_id),
                "new_version": line.version,
                "chunk_ids": [str(chunk_id) for chunk_id in affected_chunks],
                "content_changed": text_changed,
            },
        )
    )
    await session.commit()
    await session.refresh(line)
    if affected_chunks:
        book_id = await session.scalar(
            select(BookEdition.book_id)
            .join(BookFile, BookFile.edition_id == BookEdition.id)
            .join(DocumentPage, DocumentPage.file_id == BookFile.id)
            .where(DocumentPage.id == line.page_id)
        )
        if book_id:
            await _create_job(
                book_id,
                "REINDEX",
                ProcessRequest(auto_pipeline=False),
                session,
            )
    return line


@router.get("/ocr-lines/{line_id}/history", response_model=list[RevisionResponse])
async def ocr_history(line_id: UUID, session: SessionDep, _: CurrentUser) -> list[OCRRevision]:
    return list(
        (
            await session.scalars(
                select(OCRRevision)
                .where(OCRRevision.ocr_line_id == line_id)
                .order_by(OCRRevision.created_at.desc())
            )
        ).all()
    )


@router.get("/books/{book_id}/chunks", response_model=list[ChunkResponse])
async def list_chunks(
    book_id: UUID,
    session: SessionDep,
    _: CurrentUser,
    offset: int = 0,
    limit: int = Query(50, le=200),
) -> list[Chunk]:
    return list(
        (
            await session.scalars(
                select(Chunk)
                .where(Chunk.book_id == book_id)
                .order_by(Chunk.page_start)
                .offset(offset)
                .limit(limit)
            )
        ).all()
    )


@router.get("/chunks/{chunk_id}", response_model=ChunkResponse)
async def get_chunk(chunk_id: UUID, session: SessionDep, _: CurrentUser) -> Chunk:
    chunk = await session.get(Chunk, chunk_id)
    if chunk is None:
        raise HTTPException(404, "Không tìm thấy chunk")
    return chunk


@router.get("/chunks/{chunk_id}/sources")
async def chunk_sources(
    chunk_id: UUID, session: SessionDep, _: CurrentUser
) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(ChunkSource, OCRLine, DocumentPage)
        .join(OCRLine, OCRLine.id == ChunkSource.ocr_line_id)
        .join(DocumentPage, DocumentPage.id == OCRLine.page_id)
        .where(ChunkSource.chunk_id == chunk_id)
    )
    return [
        {
            "source": {
                "start_offset": source.start_offset,
                "end_offset": source.end_offset,
                "polygon": source.polygon,
            },
            "line": OCRLineResponse.model_validate(line),
            "page": page.page_number,
        }
        for source, line, page in rows.all()
    ]


@router.post("/chunks/{chunk_id}/reindex", response_model=JobResponse, status_code=202)
async def reindex_chunk(chunk_id: UUID, session: SessionDep, user: CurrentUser) -> ProcessingJob:
    await ensure_permission(session, user, JOBS_RUN)
    chunk = await session.get(Chunk, chunk_id)
    if chunk is None:
        raise HTTPException(404, "Không tìm thấy chunk")
    return await _create_job(chunk.book_id, "REINDEX", ProcessRequest(), session)


@router.get("/terminology", response_model=list[TerminologyResponse])
async def list_terminology(
    session: SessionDep,
    user: CurrentUser,
    query: str | None = None,
    offset: int = 0,
    limit: int = Query(50, le=200),
) -> list[TerminologyEntry]:
    statement = select(TerminologyEntry)
    if query:
        statement = statement.where(
            or_(
                TerminologyEntry.canonical_name.ilike(f"%{query}%"),
                TerminologyEntry.hanzi.ilike(f"%{query}%"),
            )
        )
    return list(
        (
            await session.scalars(
                statement.order_by(TerminologyEntry.canonical_name).offset(offset).limit(limit)
            )
        ).all()
    )


@router.get("/terminology/export")
async def export_terminology_entries(
    session: SessionDep, _: CurrentUser, format: str = "json"
) -> Response:
    from app.services.terminology_io import export_terminology, rows_to_csv

    if format not in {"json", "csv"}:
        raise HTTPException(422, "format phải là json hoặc csv")
    rows = await export_terminology(session)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    if format == "csv":
        return Response(
            rows_to_csv(rows),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="terminology-{stamp}.csv"'},
        )
    return JSONResponse(
        {"exported_at": datetime.now(UTC).isoformat(), "items": rows},
        headers={"Content-Disposition": f'attachment; filename="terminology-{stamp}.json"'},
    )


@router.post("/terminology/import", response_model=TerminologyImportResult)
async def import_terminology_entries(
    session: SessionDep,
    user: CurrentUser,
    file: Annotated[UploadFile, File()],
    dry_run: bool = False,
) -> TerminologyImportResult | JSONResponse:
    await ensure_permission(session, user, TERMINOLOGY_WRITE)
    from app.services.terminology_io import (
        TerminologyFormatError,
        import_terminology,
        parse_terminology_file,
    )

    limit = settings.max_terminology_import_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"Tệp vượt quá {settings.max_terminology_import_mb} MB")
    try:
        rows = parse_terminology_file(data, Path(file.filename or "").name)
    except TerminologyFormatError as exc:
        raise HTTPException(422, str(exc)) from exc
    report = await import_terminology(session, rows, dry_run=dry_run)
    result = TerminologyImportResult(
        dry_run=dry_run,
        created=report.created,
        updated=report.updated,
        unchanged=report.unchanged,
        errors=report.errors,
    )
    if report.errors:
        await session.rollback()
        return JSONResponse(result.model_dump(), status_code=422)
    if dry_run:
        await session.rollback()
    else:
        await session.commit()
    return result


@router.post("/terminology", response_model=TerminologyResponse, status_code=201)
async def create_terminology(
    payload: TerminologyCreate, session: SessionDep, user: CurrentUser
) -> TerminologyEntry:
    await ensure_permission(session, user, TERMINOLOGY_WRITE)
    entry = TerminologyEntry(**payload.model_dump(exclude={"aliases"}))
    session.add(entry)
    await session.flush()
    session.add_all([TerminologyAlias(entry_id=entry.id, alias=alias) for alias in payload.aliases])
    await session.commit()
    return entry


@router.patch("/terminology/{entry_id}", response_model=TerminologyResponse)
async def update_terminology(
    entry_id: UUID, payload: TerminologyCreate, session: SessionDep, user: CurrentUser
) -> TerminologyEntry:
    await ensure_permission(session, user, TERMINOLOGY_WRITE)
    entry = await session.get(TerminologyEntry, entry_id)
    if entry is None:
        raise HTTPException(404, "Không tìm thấy thuật ngữ")
    for key, value in payload.model_dump(exclude={"aliases"}).items():
        setattr(entry, key, value)
    await session.execute(delete(TerminologyAlias).where(TerminologyAlias.entry_id == entry.id))
    session.add_all([TerminologyAlias(entry_id=entry.id, alias=alias) for alias in payload.aliases])
    await session.commit()
    return entry


@router.post("/ground-truth/datasets", status_code=201)
async def create_ground_truth_dataset(
    payload: GroundTruthDatasetCreate, session: SessionDep, user: CurrentUser
) -> dict[str, str]:
    await ensure_permission(session, user, GROUND_TRUTH_WRITE)
    dataset = GroundTruthDataset(name=payload.name, description=payload.description)
    session.add(dataset)
    await session.commit()
    await session.refresh(dataset)
    return {"id": str(dataset.id), "name": dataset.name, "status": dataset.status}


@router.get("/ground-truth/datasets")
async def list_ground_truth_datasets(session: SessionDep, _: CurrentUser) -> list[dict[str, Any]]:
    datasets = list(
        (
            await session.scalars(
                select(GroundTruthDataset).order_by(GroundTruthDataset.created_at.desc())
            )
        ).all()
    )
    return [
        {
            "id": str(item.id),
            "name": item.name,
            "description": item.description,
            "status": item.status,
            "calibration_count": item.calibration_count,
            "evaluation_count": item.evaluation_count,
            "locked_at": item.locked_at,
        }
        for item in datasets
    ]


@router.post("/ground-truth/datasets/{dataset_id}/samples", status_code=201)
async def create_ground_truth_sample(
    dataset_id: UUID,
    payload: GroundTruthSampleCreate,
    session: SessionDep,
    user: CurrentUser,
) -> dict[str, str | int]:
    await ensure_permission(session, user, GROUND_TRUTH_WRITE)
    dataset = await session.get(GroundTruthDataset, dataset_id)
    if dataset is None:
        raise HTTPException(404, "Không tìm thấy bộ Ground Truth")
    if dataset.status == "LOCKED":
        raise HTTPException(409, "Bộ Ground Truth đã khóa")
    page = await session.get(DocumentPage, payload.page_id)
    if page is None:
        raise HTTPException(404, "Không tìm thấy trang nguồn")
    current_version = int(
        await session.scalar(
            select(func.coalesce(func.max(GroundTruthSample.version), 0)).where(
                GroundTruthSample.dataset_id == dataset_id,
                GroundTruthSample.page_id == payload.page_id,
            )
        )
        or 0
    )
    sample = GroundTruthSample(
        dataset_id=dataset.id,
        page_id=payload.page_id,
        split=payload.split,
        ground_truth_text=payload.ground_truth_text,
        version=current_version + 1,
        verified_by=user.id if payload.independently_verified else None,
        independently_verified=payload.independently_verified,
    )
    session.add(sample)
    await session.commit()
    await session.refresh(sample)
    return {"id": str(sample.id), "version": sample.version, "split": sample.split}


@router.post("/ground-truth/datasets/{dataset_id}/lock")
async def lock_ground_truth_dataset(
    dataset_id: UUID, session: SessionDep, user: CurrentUser
) -> dict[str, str | int]:
    await ensure_permission(session, user, GROUND_TRUTH_WRITE)
    dataset = await session.get(GroundTruthDataset, dataset_id)
    if dataset is None:
        raise HTTPException(404, "Không tìm thấy bộ Ground Truth")
    latest = (
        select(GroundTruthSample.page_id, func.max(GroundTruthSample.version).label("version"))
        .where(GroundTruthSample.dataset_id == dataset.id)
        .group_by(GroundTruthSample.page_id)
        .subquery()
    )
    rows = (
        (
            await session.execute(
                select(GroundTruthSample)
                .join(
                    latest,
                    (GroundTruthSample.page_id == latest.c.page_id)
                    & (GroundTruthSample.version == latest.c.version),
                )
                .where(
                    GroundTruthSample.dataset_id == dataset.id,
                    GroundTruthSample.independently_verified.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    calibration_count = sum(item.split == "CALIBRATION" for item in rows)
    evaluation_count = sum(item.split == "EVALUATION" for item in rows)
    if calibration_count < 8 or evaluation_count < 12:
        raise HTTPException(
            409,
            "Cần ít nhất 8 trang hiệu chỉnh và 12 trang đánh giá độc lập; "
            f"hiện có {calibration_count}/{evaluation_count}",
        )
    dataset.calibration_count = calibration_count
    dataset.evaluation_count = evaluation_count
    dataset.status = "LOCKED"
    dataset.locked_at = datetime.now(UTC)
    await session.commit()
    return {
        "status": "LOCKED",
        "calibration_count": calibration_count,
        "evaluation_count": evaluation_count,
    }


@router.get("/ground-truth/datasets/{dataset_id}/export", response_model=None)
async def export_ground_truth(
    dataset_id: UUID, session: SessionDep, _: CurrentUser, format: str = "json"
) -> Response | list[dict[str, Any]]:
    samples = list(
        (
            await session.scalars(
                select(GroundTruthSample)
                .where(GroundTruthSample.dataset_id == dataset_id)
                .order_by(GroundTruthSample.page_id, GroundTruthSample.version)
            )
        ).all()
    )
    if format == "csv":
        import csv
        import io

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "sample_id",
                "page_id",
                "split",
                "version",
                "independently_verified",
                "ground_truth_text",
            ]
        )
        writer.writerows(
            [
                [
                    item.id,
                    item.page_id,
                    item.split,
                    item.version,
                    item.independently_verified,
                    item.ground_truth_text,
                ]
                for item in samples
            ]
        )
        return Response(
            output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="ground-truth-{dataset_id}.csv"'
            },
        )
    return [
        {
            "sample_id": str(item.id),
            "page_id": str(item.page_id),
            "split": item.split,
            "version": item.version,
            "independently_verified": item.independently_verified,
            "ground_truth_text": item.ground_truth_text,
        }
        for item in samples
    ]


async def _benchmark_run_response(
    session: SessionDep, run: BenchmarkRun, include_samples: bool
) -> BenchmarkRunResponse:
    metrics = list(
        (
            await session.scalars(
                select(BenchmarkMetric)
                .where(BenchmarkMetric.run_id == run.id)
                .order_by(BenchmarkMetric.metric_name, BenchmarkMetric.created_at)
            )
        ).all()
    )

    def item(metric: BenchmarkMetric) -> BenchmarkMetricResponse:
        return BenchmarkMetricResponse(
            metric_name=metric.metric_name,
            metric_value=metric.metric_value,
            aggregation=metric.aggregation,
            sample_id=metric.sample_id,
            dimensions=metric.dimensions,
        )

    return BenchmarkRunResponse(
        id=run.id,
        dataset_id=run.dataset_id,
        model_name=run.model_name,
        model_version=run.model_version,
        status=run.status,
        preprocessing_config=run.preprocessing_config,
        started_at=run.started_at,
        finished_at=run.finished_at,
        summary=[item(m) for m in metrics if m.aggregation != "SAMPLE"],
        samples=[item(m) for m in metrics if m.aggregation == "SAMPLE"] if include_samples else [],
    )


@router.post(
    "/ground-truth/datasets/{dataset_id}/benchmark-runs",
    response_model=BenchmarkRunResponse,
    status_code=201,
)
async def create_benchmark_run(
    dataset_id: UUID, payload: BenchmarkRunCreate, session: SessionDep, user: CurrentUser
) -> BenchmarkRunResponse:
    await ensure_permission(session, user, BENCHMARK_RUN)
    from app.services.benchmark_runner import BenchmarkPreconditionError, run_ocr_benchmark

    try:
        run = await run_ocr_benchmark(session, dataset_id, payload.split, payload.note)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except BenchmarkPreconditionError as exc:
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    return await _benchmark_run_response(session, run, include_samples=True)


@router.get(
    "/ground-truth/datasets/{dataset_id}/benchmark-runs",
    response_model=list[BenchmarkRunResponse],
)
async def list_benchmark_runs(
    dataset_id: UUID, session: SessionDep, _: CurrentUser
) -> list[BenchmarkRunResponse]:
    runs = (
        await session.scalars(
            select(BenchmarkRun)
            .where(BenchmarkRun.dataset_id == dataset_id)
            .order_by(BenchmarkRun.started_at.desc())
        )
    ).all()
    return [await _benchmark_run_response(session, run, include_samples=False) for run in runs]


@router.get("/benchmark-runs/{run_id}", response_model=BenchmarkRunResponse)
async def get_benchmark_run(
    run_id: UUID, session: SessionDep, _: CurrentUser, include_samples: bool = True
) -> BenchmarkRunResponse:
    run = await session.get(BenchmarkRun, run_id)
    if run is None:
        raise HTTPException(404, "Không tìm thấy benchmark run")
    return await _benchmark_run_response(session, run, include_samples)


@router.get("/quality/metrics")
async def quality_metrics(session: SessionDep, _: CurrentUser) -> dict[str, Any]:
    run = await session.scalar(
        select(BenchmarkRun)
        .where(BenchmarkRun.status == "COMPLETED")
        .order_by(BenchmarkRun.finished_at.desc())
        .limit(1)
    )
    if run is None:
        return {
            "available": False,
            "reason": "Chưa có benchmark run với Ground Truth; hệ thống không tạo số liệu giả",
            "metrics": [],
        }
    overall = [
        metric
        for metric in (
            await session.scalars(
                select(BenchmarkMetric).where(
                    BenchmarkMetric.run_id == run.id, BenchmarkMetric.aggregation == "MEAN"
                )
            )
        ).all()
        if metric.dimensions.get("group_by") == "all"
    ]
    return {
        "available": True,
        "run_id": str(run.id),
        "dataset_id": str(run.dataset_id),
        "model_name": run.model_name,
        "model_version": run.model_version,
        "split": run.preprocessing_config.get("split"),
        "finished_at": run.finished_at,
        "metrics": [
            {
                "name": metric.metric_name,
                "value": metric.metric_value,
                "sample_count": metric.dimensions.get("sample_count", 0),
            }
            for metric in sorted(overall, key=lambda m: m.metric_name)
        ],
    }


@router.get("/dashboard/metrics")
async def dashboard_metrics(session: SessionDep, _: CurrentUser) -> dict[str, int]:
    async def count(statement: Any) -> int:
        return int(await session.scalar(statement) or 0)

    return {
        "total_books": await count(select(func.count()).select_from(Book)),
        "total_pages": await count(select(func.count()).select_from(DocumentPage)),
        "ocr_completed_pages": await count(
            select(func.count(func.distinct(OCRLine.page_id))).where(OCRLine.is_current.is_(True))
        ),
        "ocr_failed_pages": await count(
            select(func.count())
            .select_from(DocumentPage)
            .where(DocumentPage.status == ProcessingStatus.FAILED)
        ),
        "total_ocr_lines": await count(
            select(func.count()).select_from(OCRLine).where(OCRLine.is_current.is_(True))
        ),
        "total_chunks": await count(select(func.count()).select_from(Chunk)),
        "total_indexed_vectors": await count(
            select(func.count())
            .select_from(VectorIndexRecord)
            .where(VectorIndexRecord.status == IndexStatus.INDEXED.value)
        ),
        "pending_review_issues": await count(
            select(func.count())
            .select_from(OCRValidationIssue)
            .where(OCRValidationIssue.resolved.is_(False))
        ),
        "critical_review_issues": await count(
            select(func.count())
            .select_from(OCRCriticalField)
            .where(OCRCriticalField.verified.is_(False))
        ),
        "verified_chunks": await count(
            select(func.count())
            .select_from(Chunk)
            .where(Chunk.review_status == ReviewStatus.VERIFIED)
        ),
        "unreviewed_chunks": await count(
            select(func.count())
            .select_from(Chunk)
            .where(Chunk.review_status != ReviewStatus.VERIFIED)
        ),
        "stale_vectors": await count(
            select(func.count())
            .select_from(Chunk)
            .where(Chunk.index_status == IndexStatus.STALE.value)
        ),
        "failed_indexing_jobs": await count(
            select(func.count())
            .select_from(ProcessingJob)
            .where(
                ProcessingJob.job_type.in_(["EMBED", "REINDEX"]),
                ProcessingJob.status == ProcessingStatus.FAILED,
            )
        ),
    }


@router.post("/search", response_model=list[SearchHit])
async def keyword_search(
    payload: SearchRequest, session: SessionDep, _: CurrentUser
) -> list[SearchHit]:
    allowed = _search_review_statuses(payload.mode)
    statement = select(Chunk).where(
        Chunk.review_status.in_(allowed),
        Chunk.index_status == IndexStatus.INDEXED.value,
        Chunk.content.ilike(f"%{payload.query}%"),
    )
    if payload.mode == "standard":
        critical_chunks = (
            select(ChunkSource.chunk_id)
            .join(OCRCriticalField, OCRCriticalField.ocr_line_id == ChunkSource.ocr_line_id)
            .where(OCRCriticalField.verified.is_(False))
        )
        statement = statement.where(Chunk.id.not_in(critical_chunks))
    if payload.book_id:
        statement = statement.where(Chunk.book_id == payload.book_id)
    if payload.language:
        statement = statement.where(Chunk.language == payload.language)
    chunks = list((await session.scalars(statement.limit(payload.limit))).all())
    return [
        SearchHit(
            chunk_id=item.id,
            content=item.content,
            title=item.title,
            book_id=item.book_id,
            page_start=item.page_start,
            page_end=item.page_end,
            content_type=item.content_type,
            score=1.0,
            retrieval_method="keyword",
            review_status=item.review_status,
            warning=_search_warning(item.review_status),
        )
        for item in chunks
    ]


@router.post("/search/hybrid", response_model=list[SearchHit])
async def hybrid_search(
    payload: SearchRequest, session: SessionDep, _: CurrentUser
) -> list[SearchHit]:
    from app.workers.tasks import hybrid_query_task

    try:
        rows = hybrid_query_task.apply_async(
            args=[payload.model_dump(mode="json")], queue="embedding"
        ).get(timeout=120)
    except Exception as exc:
        raise HTTPException(503, "Embedding worker hoặc Qdrant chưa sẵn sàng") from exc
    ids = [UUID(row["chunk_id"]) for row in rows]
    chunks = {
        item.id: item
        for item in (
            await session.scalars(
                select(Chunk).where(
                    Chunk.id.in_(ids),
                    Chunk.review_status.in_(_search_review_statuses(payload.mode)),
                    Chunk.index_status == IndexStatus.INDEXED.value,
                )
            )
        ).all()
    }
    return [
        SearchHit(
            chunk_id=chunk.id,
            content=chunk.content,
            title=chunk.title,
            book_id=chunk.book_id,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            content_type=chunk.content_type,
            score=float(row["score"]),
            retrieval_method="hybrid_rrf",
            review_status=chunk.review_status,
            warning=_search_warning(chunk.review_status),
        )
        for row in rows
        if (chunk := chunks.get(UUID(row["chunk_id"]))) is not None
        and int(row.get("payload", {}).get("content_version", -1)) == chunk.content_version
    ]


def _search_review_statuses(mode: str) -> list[ReviewStatus]:
    if mode == "quality":
        return [ReviewStatus.VERIFIED]
    base = [
        ReviewStatus.VERIFIED,
        ReviewStatus.UNREVIEWED,
        ReviewStatus.NEEDS_REVIEW,
        ReviewStatus.NEEDS_SECOND_REVIEW,
    ]
    return [*base, ReviewStatus.UNCERTAIN] if mode == "research" else base


def _search_warning(review_status: ReviewStatus) -> str | None:
    if review_status == ReviewStatus.VERIFIED:
        return None
    if review_status == ReviewStatus.UNCERTAIN:
        return "Nội dung OCR không chắc chắn; cần đối chiếu ảnh gốc"
    return "Nội dung chưa được kiểm duyệt"


@router.get("/jobs", response_model=list[JobResponse])
async def list_jobs(
    session: SessionDep, _: CurrentUser, offset: int = 0, limit: int = Query(50, le=200)
) -> list[ProcessingJob]:
    return list(
        (
            await session.scalars(
                select(ProcessingJob)
                .order_by(ProcessingJob.created_at.desc())
                .offset(offset)
                .limit(limit)
            )
        ).all()
    )


@router.get("/jobs/{job_id}", response_model=JobResponse)
async def get_job(job_id: UUID, session: SessionDep, _: CurrentUser) -> ProcessingJob:
    job = await session.get(ProcessingJob, job_id)
    if job is None:
        raise HTTPException(404, "Không tìm thấy job")
    return job


@router.post("/jobs/{job_id}/cancel", response_model=JobResponse)
async def cancel_job(job_id: UUID, session: SessionDep, user: CurrentUser) -> ProcessingJob:
    await ensure_permission(session, user, JOBS_RUN)
    job = await session.get(ProcessingJob, job_id)
    if job is None:
        raise HTTPException(404, "Không tìm thấy job")
    job.status = ProcessingStatus.CANCELLED
    if job.celery_task_id:
        from app.workers.celery_app import celery_app

        celery_app.control.revoke(job.celery_task_id, terminate=False)
    await session.commit()
    return job


@router.post("/jobs/{job_id}/pause", response_model=JobResponse)
async def pause_job(job_id: UUID, session: SessionDep, user: CurrentUser) -> ProcessingJob:
    await ensure_permission(session, user, JOBS_RUN)
    job = await session.get(ProcessingJob, job_id)
    if job is None:
        raise HTTPException(404, "Không tìm thấy job")
    if job.status not in {ProcessingStatus.QUEUED, ProcessingStatus.PROCESSING}:
        raise HTTPException(409, "Chỉ có thể tạm dừng job đang chờ hoặc đang xử lý")
    job.status = ProcessingStatus.PAUSED
    await session.commit()
    return job


@router.post("/jobs/{job_id}/resume", response_model=JobResponse, status_code=202)
async def resume_job(job_id: UUID, session: SessionDep, user: CurrentUser) -> ProcessingJob:
    await ensure_permission(session, user, JOBS_RUN)
    job = await session.get(ProcessingJob, job_id)
    if job is None:
        raise HTTPException(404, "Không tìm thấy job")
    if job.status != ProcessingStatus.PAUSED:
        raise HTTPException(409, "Job chưa ở trạng thái PAUSED")
    job.status = ProcessingStatus.QUEUED
    job.safe_error = None
    await session.commit()
    job.celery_task_id = dispatch_job(job.job_type, job.id)
    await session.commit()
    return job


@router.post("/jobs/{job_id}/retry", response_model=JobResponse, status_code=202)
async def retry_job(job_id: UUID, session: SessionDep, user: CurrentUser) -> ProcessingJob:
    await ensure_permission(session, user, JOBS_RUN)
    old = await session.get(ProcessingJob, job_id)
    if old is None:
        raise HTTPException(404, "Không tìm thấy job")
    return await _create_job(old.book_id, old.job_type, ProcessRequest(**old.parameters), session)


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(session: SessionDep) -> dict[str, str]:
    try:
        await session.execute(select(1))
    except Exception as exc:
        raise HTTPException(503, "Cơ sở dữ liệu chưa sẵn sàng") from exc
    return {"status": "ready"}
