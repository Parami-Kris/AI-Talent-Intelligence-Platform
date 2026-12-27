import os
import secrets
from typing import Literal
from uuid import uuid4

import mysql.connector
from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from langgraph.types import Command

from backend.app import rate_limit
from backend.app.auth.dependencies import get_current_claims, get_current_user, get_optional_user, require_role
from backend.app.auth.security import (
    GUEST_EMAIL_DOMAIN,
    create_access_token,
    hash_password,
    is_guest_email,
    verify_password,
)
from backend.app.auth.users_repository import create_user, get_user_by_email, upgrade_guest_user
from backend.app.pipeline.ranking_graph import (
    apply_review_decision,
    extract_interrupt_payload,
    pipeline_graph,
)
from backend.app.pipeline_review_repository import (
    get_pending_review,
    mark_review_resolved,
    save_pending_review,
)
from backend.app.candidate_comments_repository import add_comment, get_comments_for_candidate
from backend.app.candidate_job_events_repository import clear_events, get_my_jobs, log_event
from backend.app.ranking_repository import recruiter_has_screened
from backend.app.schemas.auth import (
    GuestLoginRequest,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UpgradeGuestRequest,
    UserResponse,
)
from backend.app.schemas.comments import CommentCreateRequest, CommentListResponse, CommentResponse
from backend.app.schemas.job_seeker_profile import ResumeResponse, SaveResumeRequest
from backend.app.schemas.jobs import JobEventRequest, JobEventResponse, JobSearchResponse, MyJobsResponse
from backend.app.schemas.matches import (
    ExportResumeRequest,
    JobMatchesResponse,
    TailorResumeRequest,
    TailorResumeResponse,
)
from backend.app.schemas.pipeline import (
    PipelineResumeRequest,
    PipelineResumeResponse,
    PipelineRunRequest,
    PipelineRunResponse,
)
from backend.app.schemas.ranking import (
    HealthResponse,
    ParseUploadJobResponse,
    ParseUploadResponse,
    ParseUploadStatusResponse,
    ProfileGapRequest,
    ProfileGapResponse,
    RankCandidatesRequest,
    RankCandidatesResponse,
    RerankShortlistRequest,
    RerankShortlistResponse,
    SaveRankingsRequest,
    SaveRankingsResponse,
    ShortlistUpdateRequest,
    UploadRankCandidatesResponse,
)
from backend.app.services.job_search_service import log_searched_event_safely
from backend.app.services.job_search_service import search_jobs as search_jobs_service
from backend.app.services.profile_gap_service import analyze_profile_gap
from backend.app.services.ranking_service import rank_candidates_for_jd
from backend.app.services.reranking_service import rerank_shortlist_for_jd
from backend.app.services.resume_intake_service import (
    parse_jd_upload,
    parse_resume_upload,
    parse_resumes_batch,
)
from backend.app.upload_progress import complete_job, create_job, fail_job, get_job, update_progress


app = FastAPI(
    title="AI Talent Intelligence Platform API",
    description="Backend API for recruiter ranking and job seeker qualification-gap analysis.",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("ALLOWED_ORIGIN", "http://localhost:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse)
def health_check():
    return {
        "status": "ok",
        "service": "ai-talent-intelligence-api",
    }


def _resolve_candidate_id(candidate_id: str, current_user: dict | None) -> str:
    """The job-seeker history routes below accept a client-supplied
    candidate_id for two reasons: logged-out browsing (an unguessable
    crypto.randomUUID() from candidateId.ts, which needs no server-side check)
    and logged-in accounts (a `user-{id}` string derived from the sequential
    users.id - see candidateId.ts). The `user-` form is trivially enumerable,
    so unlike the UUID form it MUST be verified against the actual
    authenticated caller here, or anyone could read/forge/wipe another job
    seeker's history by guessing small integers.
    """
    if candidate_id.startswith("user-"):
        if (
            current_user is None
            or current_user["role"] != "job_seeker"
            or f"user-{current_user['id']}" != candidate_id
        ):
            raise HTTPException(status_code=403, detail="candidate_id does not match the authenticated account.")
    return candidate_id


def _user_response(user: dict) -> UserResponse:
    return UserResponse(
        id=user["id"],
        email=user["email"],
        role=user["role"],
        display_name=user.get("display_name"),
        is_guest=is_guest_email(user["email"]),
    )


# Every route that parses documents or calls an LLM spends shared, org-wide
# Gemini/Mistral/Groq quota, so each is gated behind an account (guest
# accounts included) and a per-account hourly budget. Guests get a smaller
# one since anyone can mint a guest account in one click.
LLM_HOURLY_LIMIT = int(os.environ.get("LLM_HOURLY_LIMIT", "60"))
GUEST_LLM_HOURLY_LIMIT = int(os.environ.get("GUEST_LLM_HOURLY_LIMIT", "20"))
# Site-wide cap on new guest accounts per hour, across all IPs.
GUEST_GLOBAL_HOURLY_LIMIT = int(os.environ.get("GUEST_GLOBAL_HOURLY_LIMIT", "200"))


def _llm_budget(role: str | None = None):
    claims_dependency = require_role(role) if role else get_current_claims

    def _check(current_user: dict = Depends(claims_dependency)) -> dict:
        limit = GUEST_LLM_HOURLY_LIMIT if current_user.get("is_guest") else LLM_HOURLY_LIMIT
        rate_limit.hit(f"llm:user:{current_user['id']}", limit, 3600)
        return current_user

    return _check


@app.post(
    "/auth/register",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit.per_ip("register", limit=5, window_seconds=3600))],
)
def register(request: RegisterRequest):
    if is_guest_email(request.email):
        raise HTTPException(status_code=422, detail="This email domain is reserved.")
    if get_user_by_email(request.email) is not None:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    user_id = create_user(
        email=request.email,
        password_hash=hash_password(request.password),
        role=request.role,
        display_name=request.display_name,
    )
    user = {"id": user_id, "email": request.email, "role": request.role, "display_name": request.display_name}
    return TokenResponse(access_token=create_access_token(user_id, request.role), user=_user_response(user))


@app.post(
    "/auth/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit.per_ip("login", limit=30, window_seconds=900))],
)
def login(request: LoginRequest):
    # Per-email on top of per-IP: the IP key is spoofable (see
    # rate_limit.client_ip), the target account's email isn't, so password
    # guessing against one account is capped regardless of source IP.
    rate_limit.hit(f"login:email:{request.email.lower()}", limit=10, window_seconds=900)

    user = get_user_by_email(request.email)
    if user is None or is_guest_email(user["email"]) or not verify_password(request.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Incorrect email or password.")

    return TokenResponse(access_token=create_access_token(user["id"], user["role"]), user=_user_response(user))


@app.post(
    "/auth/guest",
    response_model=TokenResponse,
    dependencies=[
        Depends(rate_limit.per_ip("guest", limit=10, window_seconds=3600)),
        # Global backstop - per-IP limits can be dodged by spoofing
        # X-Forwarded-For, this can't.
        Depends(lambda: rate_limit.hit("guest:global", GUEST_GLOBAL_HOURLY_LIMIT, 3600)),
    ],
)
def login_as_guest(request: GuestLoginRequest):
    """One-click demo access: creates a real, throwaway `users` row, so guest
    activity is scoped by owner_id/user_id exactly like a normal account's
    and never mixes with anyone else's data. It's unreachable via /auth/login
    (random unknown password, and guest emails are rejected there) and its
    token expires after GUEST_ACCESS_TOKEN_TTL.
    """
    email = f"guest-{secrets.token_hex(8)}@{GUEST_EMAIL_DOMAIN}"
    user_id = create_user(
        email=email,
        password_hash=hash_password(secrets.token_urlsafe(32)),
        role=request.role,
        display_name="Guest",
    )
    user = {"id": user_id, "email": email, "role": request.role, "display_name": "Guest"}
    return TokenResponse(
        access_token=create_access_token(user_id, request.role, is_guest=True),
        user=_user_response(user),
    )


@app.post(
    "/auth/upgrade-guest",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit.per_ip("register", limit=5, window_seconds=3600))],
)
def upgrade_guest(request: UpgradeGuestRequest, current_user: dict = Depends(get_current_claims)):
    """Guest -> real account, keeping the same users.id so all the guest's
    work (saved resume, job history, shortlists, comments) stays attached.
    See users_repository.upgrade_guest_user.
    """
    if not current_user.get("is_guest"):
        raise HTTPException(status_code=403, detail="Only guest sessions can be upgraded.")
    if is_guest_email(request.email):
        raise HTTPException(status_code=422, detail="This email domain is reserved.")
    if get_user_by_email(request.email) is not None:
        raise HTTPException(
            status_code=409,
            detail="An account with this email already exists. Log in to it instead - guest work can't be merged into an existing account.",
        )

    try:
        upgraded = upgrade_guest_user(
            user_id=current_user["id"],
            email=request.email,
            password_hash=hash_password(request.password),
            display_name=request.display_name,
            guest_email_domain=GUEST_EMAIL_DOMAIN,
        )
    except mysql.connector.IntegrityError:
        # Lost a race with a concurrent registration for the same email.
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    if not upgraded:
        # Old guest token reused after the account was already upgraded.
        raise HTTPException(status_code=409, detail="This guest session has already been turned into an account.")

    user = {
        "id": current_user["id"],
        "email": request.email,
        "role": current_user["role"],
        "display_name": request.display_name,
    }
    # Fresh, full-length, non-guest token - the old one still says guest=True.
    return TokenResponse(access_token=create_access_token(user["id"], user["role"]), user=_user_response(user))


@app.get("/auth/me", response_model=UserResponse)
def get_me(current_user: dict = Depends(get_current_user)):
    return _user_response(current_user)


@app.post("/rank-candidates", response_model=RankCandidatesResponse)
def rank_candidates(request: RankCandidatesRequest, current_user: dict = Depends(_llm_budget("recruiter"))):
    return rank_candidates_for_jd(
        jd=request.jd,
        candidates=request.candidates,
    )


@app.post("/rerank-shortlist", response_model=RerankShortlistResponse)
def rerank_shortlist(request: RerankShortlistRequest, current_user: dict = Depends(_llm_budget("recruiter"))):
    return rerank_shortlist_for_jd(
        jd=request.jd,
        batch_rankings=request.batch_rankings,
        candidates=request.candidates,
        top_n=request.top_n,
    )


@app.get(
    "/jobs/search",
    response_model=JobSearchResponse,
    # Stays public (logged-out browsing is a deliberate feature, see
    # candidateId.ts), but each search spends SerpApi/Bright Data/Groq quota.
    dependencies=[Depends(rate_limit.per_ip("job_search", limit=30, window_seconds=600))],
)
def search_jobs(
    background_tasks: BackgroundTasks,
    query: str = "",
    location: str | None = None,
    country: str = "us",
    candidate_id: str | None = None,
    current_user: dict | None = Depends(get_optional_user),
):
    if candidate_id:
        candidate_id = _resolve_candidate_id(candidate_id, current_user)

    try:
        result = search_jobs_service(query=query, location=location, country=country, candidate_id=candidate_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if candidate_id:
        # Deferred until after the response is sent - a synchronous DB write here
        # previously added a real remote-DB round trip to every search request.
        background_tasks.add_task(log_searched_event_safely, candidate_id, result["used_query"])

    return result


@app.post("/jobs/events", response_model=JobEventResponse)
def log_job_event(request: JobEventRequest, current_user: dict | None = Depends(get_optional_user)):
    candidate_id = _resolve_candidate_id(request.candidate_id, current_user)
    log_event(
        candidate_id,
        request.event_type,
        job_source=request.job_source,
        job_external_id=request.job_external_id,
        job_title=request.job_title,
        company=request.company,
        location=request.location,
        job_url=request.job_url,
    )
    return JobEventResponse()


@app.get("/jobs/my-jobs", response_model=MyJobsResponse)
def my_jobs(candidate_id: str, current_user: dict | None = Depends(get_optional_user)):
    candidate_id = _resolve_candidate_id(candidate_id, current_user)
    return get_my_jobs(candidate_id)


@app.delete("/jobs/events", response_model=JobEventResponse)
def clear_job_events(
    candidate_id: str,
    event_type: Literal["viewed", "applied", "liked"],
    current_user: dict | None = Depends(get_optional_user),
):
    candidate_id = _resolve_candidate_id(candidate_id, current_user)
    clear_events(candidate_id, event_type)
    return JobEventResponse()


@app.post("/analyze-profile-gap", response_model=ProfileGapResponse)
def profile_gap(request: ProfileGapRequest, current_user: dict = Depends(get_current_claims)):
    return analyze_profile_gap(
        jd=request.jd,
        candidate=request.candidate,
        target_role=request.target_role,
    )


@app.post("/tailor-resume", response_model=TailorResumeResponse)
def tailor_resume_endpoint(request: TailorResumeRequest, current_user: dict = Depends(_llm_budget())):
    from backend.app.services.resume_tailoring_service import tailor_resume

    return tailor_resume(jd=request.jd, candidate=request.candidate, target_role=request.target_role)


_EXPORT_MEDIA_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


@app.post("/tailor-resume/export")
def export_tailored_resume(request: ExportResumeRequest, current_user: dict = Depends(get_current_claims)):
    """Renders a /tailor-resume result to .docx or .pdf. Stateless - the
    client sends back the structured resume it already has, so nothing is
    stored and no LLM is called (hence a plain per-account limit rather than
    the LLM budget).
    """
    from backend.app.services.resume_export_service import build_docx, build_pdf, export_filename

    rate_limit.hit(f"export:user:{current_user['id']}", limit=120, window_seconds=3600)

    resume = request.resume.model_dump()
    content = build_docx(resume) if request.format == "docx" else build_pdf(resume)
    filename = export_filename(resume, request.format)
    return Response(
        content=content,
        media_type=_EXPORT_MEDIA_TYPES[request.format],
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/save-rankings", response_model=SaveRankingsResponse)
def save_rankings(request: SaveRankingsRequest, current_user: dict = Depends(require_role("recruiter"))):
    from backend.app.services.persistence_service import save_rankings_payload

    # owner_id ties the run to its recruiter, same as /pipeline/resume -
    # previously this route wrote ownerless runs no one's history could see.
    return save_rankings_payload(
        rankings=request.rankings,
        run_name=request.run_name,
        source_file=request.source_file,
        owner_id=current_user["id"],
    )


@app.post("/upload/rank-candidates", response_model=UploadRankCandidatesResponse)
async def upload_rank_candidates(
    jd_file: UploadFile = File(...),
    resume_files: list[UploadFile] = File(...),
    current_user: dict = Depends(_llm_budget("recruiter")),
):
    jd_content = await jd_file.read()
    try:
        jd = parse_jd_upload(jd_content, jd_file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    files = [(await resume_file.read(), resume_file.filename) for resume_file in resume_files]
    batch = parse_resumes_batch(files)

    if not batch["candidates"]:
        raise HTTPException(
            status_code=422,
            detail={"message": "No resumes could be parsed.", "failures": batch["failures"]},
        )

    ranking = rank_candidates_for_jd(jd=jd, candidates=batch["candidates"])
    ranking["parse_failures"] = batch["failures"]
    return ranking


@app.post("/upload/parse-jd")
async def upload_parse_jd(jd_file: UploadFile = File(...), current_user: dict = Depends(_llm_budget())):
    """JD-only parse, so a job seeker reusing their saved resume (see
    /job-seeker/resume) doesn't have to re-upload a resume file just to parse
    the JD they actually want analyzed - /upload/parse always required both.
    """
    jd_content = await jd_file.read()
    try:
        jd = parse_jd_upload(jd_content, jd_file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"jd": jd}


@app.post("/upload/parse-resume")
async def upload_parse_resume(resume_file: UploadFile = File(...), current_user: dict = Depends(_llm_budget())):
    """Resume-only parse, mirroring /upload/parse-jd - lets the Profile page
    save a resume on its own, without needing a JD to pair it with the way
    /upload/parse always required.
    """
    resume_content = await resume_file.read()
    try:
        candidate = parse_resume_upload(resume_content, resume_file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"candidate": candidate}


@app.post("/upload/parse", response_model=ParseUploadResponse)
async def upload_parse(
    jd_file: UploadFile = File(...),
    resume_files: list[UploadFile] = File(...),
    current_user: dict = Depends(_llm_budget()),
):
    # Job seekers use this route too (one JD + their own resume, see
    # ProfileGapForm/JobFitCheck) - only recruiters get to batch-parse many
    # resumes in one call, since each one is a separate Docling/Gemini parse.
    if current_user["role"] != "recruiter" and len(resume_files) > 1:
        raise HTTPException(status_code=422, detail="Only one resume can be parsed at a time.")

    jd_content = await jd_file.read()
    try:
        jd = parse_jd_upload(jd_content, jd_file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    files = [(await resume_file.read(), resume_file.filename) for resume_file in resume_files]
    batch = parse_resumes_batch(files)

    if not batch["candidates"]:
        raise HTTPException(
            status_code=422,
            detail={"message": "No resumes could be parsed.", "failures": batch["failures"]},
        )

    return {"jd": jd, "candidates": batch["candidates"], "failures": batch["failures"]}


@app.post("/upload/parse/start", response_model=ParseUploadJobResponse)
async def start_upload_parse(
    background_tasks: BackgroundTasks,
    jd_file: UploadFile = File(...),
    resume_files: list[UploadFile] = File(...),
    current_user: dict = Depends(_llm_budget("recruiter")),
):
    jd_content = await jd_file.read()
    jd_filename = jd_file.filename
    files = [(await resume_file.read(), resume_file.filename) for resume_file in resume_files]

    job_id = create_job(total=len(files), owner_id=current_user["id"])

    def run_job():
        try:
            jd = parse_jd_upload(jd_content, jd_filename)
        except ValueError as exc:
            fail_job(job_id, str(exc))
            return

        batch = parse_resumes_batch(
            files,
            on_progress=lambda **kwargs: update_progress(job_id, **kwargs),
        )

        if not batch["candidates"]:
            fail_job(job_id, "No resumes could be parsed.")
            return

        complete_job(job_id, {"jd": jd, "candidates": batch["candidates"], "failures": batch["failures"]})

    # Starlette runs sync background callables in a worker thread, so this heavy
    # Docling/Gemini work no longer blocks the event loop the way the original
    # synchronous /upload/parse route did - /upload/parse/status stays responsive
    # while it runs.
    background_tasks.add_task(run_job)
    return ParseUploadJobResponse(job_id=job_id, total=len(files))


@app.get("/upload/parse/status/{job_id}", response_model=ParseUploadStatusResponse)
def get_upload_parse_status(job_id: str, current_user: dict = Depends(require_role("recruiter"))):
    job = get_job(job_id)
    # Same 404 for "not yours" as "doesn't exist", so job ids can't be probed.
    if job is None or job.get("owner_id") != current_user["id"]:
        raise HTTPException(status_code=404, detail=f"No upload job found for '{job_id}'.")

    result = job.get("result") or {}
    return ParseUploadStatusResponse(
        status=job["status"],
        total=job["total"],
        processed=job["processed"],
        current_filename=job["current_filename"],
        failures=result.get("failures", []),
        error=job.get("error"),
        jd=result.get("jd"),
        candidates=result.get("candidates"),
    )


@app.post("/pipeline/run", response_model=PipelineRunResponse)
def run_pipeline(request: PipelineRunRequest, current_user: dict = Depends(require_role("recruiter"))):
    thread_id = request.thread_id or str(uuid4())
    config = {"configurable": {"thread_id": thread_id}}

    result = pipeline_graph.invoke(
        {
            "jd": request.jd,
            "candidates": request.candidates,
            "run_name": request.run_name,
            "source_file": request.source_file,
            "top_n": request.top_n,
            "owner_id": current_user["id"],
        },
        config=config,
    )

    review_payload = extract_interrupt_payload(result)
    if review_payload is not None:
        # Persisted *before* returning to the caller, so approve/reject/edit
        # works whether it happens 10 seconds or 10 hours later - resume reads
        # this row, not the in-memory LangGraph checkpoint (which won't survive
        # a process restart/redeploy).
        save_pending_review(
            thread_id=thread_id,
            jd=request.jd,
            candidates=request.candidates,
            batch_ranking=result.get("batch_ranking"),
            reranked=result.get("reranked"),
            run_name=request.run_name,
            source_file=request.source_file,
            top_n=request.top_n,
            owner_id=current_user["id"],
        )
        return PipelineRunResponse(
            thread_id=thread_id,
            status="awaiting_review",
            batch_ranking=result.get("batch_ranking"),
            review_payload=review_payload,
        )

    return PipelineRunResponse(
        thread_id=thread_id,
        status=result.get("status", "no_eligible_candidates"),
        batch_ranking=result.get("batch_ranking"),
    )


@app.post("/pipeline/resume", response_model=PipelineResumeResponse)
def resume_pipeline(request: PipelineResumeRequest, current_user: dict = Depends(require_role("recruiter"))):
    from backend.app.services.persistence_service import save_rankings_payload

    config = {"configurable": {"thread_id": request.thread_id}}
    decision = {
        "action": request.action,
        "manual_additions": [addition.model_dump() for addition in request.manual_additions],
        "edited_results": request.edited_results,
        "reviewer": request.reviewer,
        "notes": request.notes,
    }

    # Fast path: the in-memory LangGraph checkpoint is still alive (no process
    # restart/redeploy since /pipeline/run) - resume through the graph directly
    # and skip the MySQL read entirely. get_state() is a non-destructive check;
    # a non-empty `next` means this thread is genuinely paused at the interrupt.
    state = pipeline_graph.get_state(config)
    if state.next:
        if state.values.get("owner_id") != current_user["id"]:
            raise HTTPException(status_code=404, detail=f"No pending review found for thread_id '{request.thread_id}'.")

        result = pipeline_graph.invoke(Command(resume=decision), config=config)
        status = result.get("status", "rejected")
        mark_review_resolved(request.thread_id, status)
        return PipelineResumeResponse(
            thread_id=request.thread_id,
            status=status,
            reranked=result.get("reranked"),
            persistence_result=result.get("persistence_result"),
        )

    # Durable fallback: the checkpoint is gone (process restart/redeploy, or
    # this thread was already resolved) - read the pending state persisted to
    # MySQL at /pipeline/run time instead.
    pending = get_pending_review(request.thread_id)
    if pending is None or pending["owner_id"] != current_user["id"]:
        raise HTTPException(status_code=404, detail=f"No pending review found for thread_id '{request.thread_id}'.")
    if pending["status"] != "awaiting_review":
        raise HTTPException(
            status_code=409,
            detail=f"Review for thread_id '{request.thread_id}' was already resolved as '{pending['status']}'.",
        )

    if request.action not in ("approve", "edit"):
        mark_review_resolved(request.thread_id, "rejected")
        return PipelineResumeResponse(thread_id=request.thread_id, status="rejected", reranked=None, persistence_result=None)

    reranked = apply_review_decision(pending["reranked"], pending["batch_ranking"], decision)
    persistence_result = save_rankings_payload(
        rankings=reranked,
        run_name=pending["run_name"] or "LangGraph pipeline run",
        source_file=pending["source_file"] or "langgraph_pipeline",
        owner_id=pending["owner_id"],
    )
    mark_review_resolved(request.thread_id, "persisted")

    return PipelineResumeResponse(
        thread_id=request.thread_id,
        status="persisted",
        reranked=reranked,
        persistence_result=persistence_result,
    )


@app.get("/runs")
def list_runs(current_user: dict = Depends(require_role("recruiter"))):
    from backend.app.ranking_repository import list_runs_for_owner

    return {"runs": list_runs_for_owner(current_user["id"])}


@app.get("/runs/{run_id}")
def get_run(run_id: int, current_user: dict = Depends(require_role("recruiter"))):
    from backend.app.ranking_repository import get_run_detail

    run = get_run_detail(run_id, current_user["id"])
    if run is None:
        raise HTTPException(status_code=404, detail=f"No run found with id '{run_id}'.")
    return run


@app.patch("/runs/{run_id}/candidates/{candidate_id}/shortlist")
def update_shortlist(
    run_id: int,
    candidate_id: int,
    request: ShortlistUpdateRequest,
    current_user: dict = Depends(require_role("recruiter")),
):
    from backend.app.ranking_repository import set_shortlisted

    updated = set_shortlisted(run_id, candidate_id, current_user["id"], request.is_shortlisted)
    if not updated:
        raise HTTPException(
            status_code=404,
            detail=f"No candidate '{candidate_id}' found in run '{run_id}'.",
        )
    return {"run_id": run_id, "candidate_id": candidate_id, "is_shortlisted": request.is_shortlisted}


@app.get("/candidates/{candidate_id}/comments", response_model=CommentListResponse)
def list_candidate_comments(candidate_id: int, current_user: dict = Depends(require_role("recruiter"))):
    if not recruiter_has_screened(candidate_id, current_user["id"]):
        raise HTTPException(status_code=404, detail=f"No candidate found with id '{candidate_id}'.")
    return CommentListResponse(comments=get_comments_for_candidate(candidate_id, current_user["id"]))


@app.post("/candidates/{candidate_id}/comments", response_model=CommentResponse)
def create_candidate_comment(
    candidate_id: int,
    request: CommentCreateRequest,
    current_user: dict = Depends(require_role("recruiter")),
):
    if not recruiter_has_screened(candidate_id, current_user["id"]):
        raise HTTPException(status_code=404, detail=f"No candidate found with id '{candidate_id}'.")

    comment_id = add_comment(candidate_id, current_user["id"], request.comment_text, request.is_caution)
    comments = get_comments_for_candidate(candidate_id, current_user["id"])
    return next(comment for comment in comments if comment["id"] == comment_id)


@app.get("/job-seeker/resume", response_model=ResumeResponse)
def get_saved_resume(current_user: dict = Depends(require_role("job_seeker"))):
    from backend.app.job_seeker_profile_repository import get_resume

    resume = get_resume(current_user["id"])
    return ResumeResponse(**resume) if resume else ResumeResponse()


@app.put("/job-seeker/resume", response_model=ResumeResponse)
def put_saved_resume(request: SaveResumeRequest, current_user: dict = Depends(require_role("job_seeker"))):
    from backend.app.job_seeker_profile_repository import get_resume, save_resume

    save_resume(current_user["id"], request.resume_filename, request.parsed_resume)
    return ResumeResponse(**get_resume(current_user["id"]))


@app.get("/job-seeker/matches", response_model=JobMatchesResponse)
def get_job_matches(
    query: str = "",
    location: str | None = None,
    country: str = "us",
    top_n: int = 10,
    current_user: dict = Depends(require_role("job_seeker")),
):
    from backend.app.job_cache_repository import get_cached_scores, job_key, resume_hash, save_scores
    from backend.app.job_match_usage_repository import get_today_usage, increment_usage
    from backend.app.job_seeker_profile_repository import get_resume
    from backend.app.services.job_matching_service import (
        GUEST_JOB_MATCH_DAILY_LIMIT,
        JOB_MATCH_BATCH_CAP,
        JOB_MATCH_DAILY_LIMIT,
        score_jobs_for_resume,
    )

    resume = get_resume(current_user["id"])
    if resume is None or not resume.get("parsed_resume"):
        raise HTTPException(status_code=404, detail="Save a resume first to see personalized matches.")

    daily_limit = GUEST_JOB_MATCH_DAILY_LIMIT if current_user.get("is_guest") else JOB_MATCH_DAILY_LIMIT
    used_today = get_today_usage(current_user["id"])
    remaining = max(daily_limit - used_today, 0)

    # Server-side clamp, not just a UI hint. Not clamped by the remaining
    # quota any more: cached scores below are free, so someone out of quota
    # can still revisit matches they've already paid for.
    capped_top_n = max(1, min(top_n, JOB_MATCH_BATCH_CAP))

    try:
        search_result = search_jobs_service(
            query=query,
            location=location,
            country=country,
            candidate_id=f"user-{current_user['id']}",
            primary_source="brightdata",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    parsed_resume = resume["parsed_resume"]
    pool = search_result["results"][:JOB_MATCH_BATCH_CAP]
    digest = resume_hash(parsed_resume)
    try:
        cached_scores = get_cached_scores(current_user["id"], digest, [job_key(job) for job in pool])
    except Exception:
        cached_scores = {}  # best-effort - a DB problem just means re-scoring

    uncached = [job for job in pool if job_key(job) not in cached_scores]
    if uncached and remaining <= 0 and not cached_scores:
        raise HTTPException(
            status_code=429,
            detail="You've reached today's job-matching limit. Try again tomorrow.",
        )

    # The quota is charged for every job actually sent to the LLM - cached
    # scores cost nothing, and charging only the returned top_n (the old
    # behaviour) let top_n=1 buy a full 25-job scoring call for 1 unit.
    # Scoring is capped to what's left of the quota so the day's last call
    # can't overshoot.
    to_score = uncached[:remaining]
    fresh = score_jobs_for_resume(parsed_resume, to_score) if to_score else []
    try:
        # Failed scores (None) aren't cached - see save_scores.
        save_scores(
            current_user["id"],
            digest,
            {
                job_key(job): {"match_percentage": job["match_percentage"], "match_reason": job["match_reason"]}
                for job in fresh
                if isinstance(job.get("match_percentage"), (int, float))
            },
        )
    except Exception:
        pass

    scored = [{**job, **cached_scores[job_key(job)]} for job in pool if job_key(job) in cached_scores] + fresh
    scored.sort(
        key=lambda job: job["match_percentage"] if job["match_percentage"] is not None else -1,
        reverse=True,
    )
    top_results = scored[:capped_top_n]

    if to_score:
        increment_usage(current_user["id"], len(to_score))

    return JobMatchesResponse(
        results=top_results,
        quota_remaining_today=max(remaining - len(to_score), 0),
    )
