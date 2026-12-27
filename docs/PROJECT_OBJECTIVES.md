# AI Talent Intelligence Platform - Objectives and Progress

## Purpose

Build an end-to-end AI recruiting and career intelligence platform that is strong enough for an MSc Advanced AI portfolio and a LinkedIn/GitHub project showcase.

The project should not be just a prompt-based resume scorer. The target is a practical web product that combines document parsing, structured extraction, deterministic checks, LLM reasoning, database persistence, explainability, and eventually a recruiter/student-facing interface.

## Positioning

Portfolio story:

> An AI Talent Intelligence Platform that parses resumes and job descriptions, ranks candidates with evidence-backed scoring, separates hard eligibility from similarity, stores screening runs in MySQL, and helps both recruiters and job seekers make better career decisions through explainable AI workflows.

This should demonstrate:

- applied LLM engineering
- information extraction
- backend/API design
- MySQL database design
- ranking and reranking pipelines
- explainable AI thinking
- end-to-end product development

## Current Tech Direction

### Frontend

Current:

- Vite + React + TypeScript (`web-app/`) for the recruiter dashboard
- TailwindCSS

Planned:

- Recharts or Chart.js for analytics, once there's an analytics view to build

### Backend

Current/planned:

- Python
- FastAPI
- REST APIs
- modular services

### AI/NLP Layer

Current:

- Docling for PDF/text extraction
- Gemini via Google Gen AI SDK (`gemini-3.1-flash-lite` — switched from `gemini-2.5-flash`, which has a much tighter 20/day free quota vs. 500/day) for structured parsing and reasoning
- deterministic skill overlap and eligibility checks
- LLM-based shortlist reranking
- Groq (`llama-3.1-8b-instant`) for job-search related-title query expansion — a separate provider from Gemini specifically so it doesn't compete for Gemini's tighter quota

Potential later additions:

- sentence-transformers for embeddings (evaluated 2026-12-27, not in production - see Near-Term Priority item 4)
- RAG for evidence retrieval and recruiter Q&A
- clustering for talent segmentation
- SHAP or simpler contribution explanations for explainability

### Database

Chosen:

- MySQL

Reason:

- aligns with existing user expertise
- useful for recruiter-facing product persistence
- easier to explain confidently in interviews

Hosting: **TiDB Cloud Serverless** (production, `ai_resume_screening` database) — migrated from Aiven 2026-07-15, because Aiven's free tier auto-powers-off after a period of inactivity, which would hard-fail the app's persistence layer (rankings, pipeline review flow) if someone opens the deployed app while the DB is asleep. HF Space secrets (`MYSQL_HOST`/`PORT`/`USER`/`PASSWORD`/`DATABASE`) point at TiDB. `render.yaml`/Aiven are fully retired.

**(Caught and fixed 2026-08-04)** The auth-era schema (`users`, `candidate_comments`, `job_seeker_profiles`, plus `owner_id`/`is_shortlisted`/`email_normalized`/`phone_normalized` columns on existing tables) had only ever been applied locally — production TiDB was still on the pre-auth schema, meaning login/recruiter accounts/job-seeker accounts were non-functional in production despite being fully built and tested. `setup_mysql.py` can't safely fix this itself (see its gotcha below: `CREATE TABLE IF NOT EXISTS` doesn't retroactively add columns/tables to an existing DB), so the full migration was applied by hand, in dependency order, directly against prod. Verified via a live `SHOW TABLES`/`DESCRIBE` check afterward — all tables, columns, indexes, and the `job_match_usage` FK are now present and correct.

Not chosen for now:

- PostgreSQL/pgvector

Reason:

- useful later for vector search, but not necessary for the current platform foundation
- MySQL is a better fit for the user's current strengths

### Deployment

Chosen:

- frontend: GitHub Pages (`web-app/`), auto-deployed via `.github/workflows/deploy-web-app.yml` on push to `main`
- backend: Hugging Face Spaces (Docker SDK) — tried Render first, but its free tier's 512MB RAM / 0.1 CPU can't reliably run Docling's dependency chain (`torch`/`transformers`/`docling-ibm-models`); HF Spaces' free CPU tier has much more headroom and doesn't require a card on file

Not chosen:

- Render for the backend — kept `render.yaml` in the repo in case a paid tier is worth it later, but not the current path
- a frontend Docker image or Vercel deployment, and further hosted-backend alternatives — both redundant with the already-live GitHub Pages/HF Spaces deployment, so skipped rather than built as unused placeholders (see Phase 6)

AWS is optional and not required for the first strong demo.

## Product Scope

### Product Vision

The platform should become similar in spirit to a lightweight LinkedIn Premium-style intelligence layer:

- recruiters can identify and compare suitable candidates
- job seekers can understand how their profile fits a target role
- users can see what skills, experience, projects, or credentials they still need to become qualified
- recommendations should be evidence-backed rather than generic career advice

The goal is not to clone LinkedIn. The goal is to build a focused AI career intelligence product around resume/JD understanding, qualification gaps, and explainable matching.

### Recruiter Dashboard

Planned features:

- upload one job description
- upload multiple resumes
- choose ranking strategy
- view ranked candidate table
- inspect candidate detail page
- see matched skills, missing must-haves, experience evidence, education evidence
- compare candidates
- export results

Ranking strategy ideas:

- balanced
- skills-first
- experience-first
- education-first
- impressive-profile

### Candidate Detail Page

Should show:

- final rank
- overall score
- eligibility status
- missing must-haves
- skill evidence
- experience years
- experience relevance
- education match
- strengths
- weaknesses
- audit trail of why the candidate was ranked that way

### Student Dashboard

Also called the job seeker dashboard.

Planned features:

- upload own resume
- paste a job description
- get match score and skill gaps
- get role suggestions
- get career advisor recommendations
- compare resume skills against market demand
- see what else the profile needs to qualify for a specific role
- receive missing must-have skills
- receive missing experience signals
- receive suggested projects to prove missing skills
- receive resume improvement recommendations
- receive learning roadmap suggestions

Example target-role output:

```json
{
  "target_role": "Machine Learning Engineer",
  "current_fit": "partial",
  "qualification_gaps": {
    "missing_required_skills": ["Docker", "Model Deployment", "AWS"],
    "missing_experience_signals": ["production ML deployment", "monitoring deployed models"],
    "missing_project_evidence": ["end-to-end deployed ML project"]
  },
  "recommended_actions": [
    "Build and deploy one ML model with FastAPI and Docker",
    "Add model monitoring or evaluation metrics to a project",
    "Rewrite resume bullets to show deployment and production ownership"
  ]
}
```

This becomes a second mode of the same platform after the recruiter workflow is stable, but it should be part of the main product vision from the start.

### Profile Qualification Analyzer

This feature answers:

> What else does my profile need to have to qualify for this specific role?

Inputs:

- candidate resume/profile
- target job description
- optional target role title

Outputs:

- current fit level
- missing must-have skills
- missing preferred skills
- missing years/seniority signals
- missing project evidence
- missing domain experience
- suggested projects
- suggested resume bullet improvements
- suggested learning roadmap

This feature reuses the same matching engine, but changes the framing:

- recruiter mode ranks candidates for a job
- job seeker mode explains how one candidate can become stronger for a job

## AI Pipeline

Current and planned pipeline:

```text
Resume PDFs
  -> text extraction
  -> structured resume parsing
  -> skill normalization
  -> candidate profile JSON
  -> MySQL persistence

Job description
  -> structured JD parsing
  -> required/preferred skills
  -> responsibilities
  -> experience and education requirements

Candidate profiles + JD
  -> deterministic eligibility and score checks
  -> batch ranking
  -> shortlist selection
  -> LLM experience relevance reranking
  -> human review checkpoint (recruiter approves, edits, or rejects; can
     manually add a non-shortlisted candidate with a justification)
  -> final rankings
  -> database storage
  -> web dashboard

Candidate profile + target role/JD
  -> qualification gap analysis
  -> missing must-have detection
  -> missing evidence detection
  -> project and learning recommendations
  -> job seeker dashboard
```

## Design Principles

1. Eligibility is not similarity.

   A candidate can have many overlapping skills but still fail a hard requirement such as years of experience or required must-have skills.

2. Required skills are must-haves.

   The project currently treats `required_skills` as hard requirements.

3. Every score needs evidence.

   Scores should include matched items, missing items, and evidence from the resume/JD.

4. LLMs should be used where judgment is needed.

   Deterministic logic should handle cheap checks such as skill overlap and experience years. LLMs should handle nuanced comparison, parsing, and relevance reasoning.

5. The system should support human review.

   The platform should assist recruiters, not become an opaque automatic rejection machine.

6. Avoid decorative AI.

   RAG, embeddings, clustering, and explainability should be added only when they serve a real product purpose.

## What Is Already Done

### Resume and JD parsing

Implemented:

- `pipeline/parser.py`
- `pipeline/llm_parser.py`
- `pipeline/jd_parser.py`
- `candidate_profiles.json`
- `parsed_jd.json`

Current capabilities:

- extract resume text from PDF
- parse resume into structured JSON
- parse JD into structured JSON
- normalize skills using LLM prompt instructions

### Single candidate matching

Implemented:

- `pipeline/matcher.py`
- `match_analysis.json`

Current capabilities:

- skill match score
- education match
- experience match
- overall score
- eligibility object
- matched/missing/evidence for scores
- separation of eligibility from similarity

### Batch ranking

Implemented:

- `synthetic_candidates.json`
- `pipeline/batch_ranker.py`
- `batch_rankings.json`

Current capabilities:

- ranks multiple candidates against one JD
- deterministic skill scoring
- deterministic experience years pre-check
- batched education matching when education requirement exists
- local short-circuit when education is not specified

### Shortlist reranking

Implemented:

- `pipeline/shortlist_reranker.py`
- `final_rankings.json`

Current capabilities:

- reads first-pass batch results
- selects top N candidates
- uses one batched LLM call to judge experience relevance
- produces final rank and final score
- catches cases where years are present but domain relevance is weak

### LangGraph human-in-the-loop pipeline

Implemented:

- `backend/app/pipeline/ranking_graph.py`
- `backend/app/schemas/pipeline.py`
- `POST /pipeline/run`, `POST /pipeline/resume`

Current capabilities:

- explicit `StateGraph` orchestrating the existing rank -> rerank -> persist services (no ranking logic reimplemented)
- conditional edge that skips reranking/persistence entirely when zero candidates are eligible
- human-in-the-loop interrupt before persistence: a recruiter can `approve` the shortlist as-is, `reject` the run, or `edit` it
- editing supports `manual_additions` — flagging a candidate who wasn't LLM-shortlisted (e.g. one who interviewed well but whose resume underrepresented them) with a required `override_reason`, so the persisted record still carries evidence for the override
- `/pipeline/run` uses LangGraph's `interrupt()` to pause for review, but resume is durable: the moment the interrupt fires, the full pending state (JD, candidates, batch ranking, reranked shortlist) is persisted to a `pipeline_reviews` MySQL table (`backend/app/pipeline_review_repository.py`) *before* the response is returned. `/pipeline/resume` reads from that table — not from LangGraph's in-memory checkpoint — so approve/edit/reject works correctly whether it happens seconds or hours later, and survives a full backend process restart (verified manually: killed the process mid-review, restarted it, resumed successfully against the same `thread_id`). The decision-application logic (`apply_review_decision`) is a pure function shared between the graph's own `human_review_node` and the durable resume route, so there's one source of truth for the manual-add/edit behavior either way.
- additive: `/rank-candidates`, `/rerank-shortlist`, `/save-rankings` are unchanged

### MySQL foundation

Implemented:

- `backend/schema.sql`
- `backend/app/db.py`
- `backend/app/ranking_repository.py`
- `setup_mysql.py`
- `pipeline/save_rankings_to_mysql.py`
- `.env.example`

Current capabilities:

- create MySQL database/tables
- store screening runs
- store candidates
- store candidate rankings
- store evidence rows
- keep full ranking JSON for audit/debugging
- cache job-search query expansions (`query_expansions` table)

### FastAPI backend

Implemented:

- `backend/app/main.py`
- `backend/app/schemas/ranking.py`
- `backend/app/services/ranking_service.py`
- `backend/app/services/reranking_service.py`
- `backend/app/services/profile_gap_service.py`
- `backend/app/services/persistence_service.py`
- `backend/app/services/input_service.py`
- `backend/app/services/resume_intake_service.py`

Current capabilities (32 routes total):

- `GET /health`
- `POST /auth/register`, `POST /auth/login`, `GET /auth/me` (JWT-based recruiter/job-seeker accounts, see Authentication section below)
- `POST /auth/guest`, `POST /auth/upgrade-guest` (one-click guest sessions, and turning one into a real account in place — see Guest access below)
- `POST /rank-candidates` (batch ranking over pre-parsed JSON)
- `POST /rerank-shortlist` (LLM shortlist reranking)
- `GET /jobs/search`, `POST /jobs/events`, `GET /jobs/my-jobs`, `DELETE /jobs/events` (job seeker "search real jobs" feature + activity history — SerpApi/Bright Data primary, plus country-specific local job board scraping for SerpApi-unsupported countries; see below)
- `POST /analyze-profile-gap` (job seeker qualification-gap analysis)
- `POST /tailor-resume` (LLM resume tailoring for a specific job, see below)
- `POST /tailor-resume/export` (renders a tailored resume as .docx or .pdf)
- `POST /save-rankings` (persist a ranking payload to MySQL)
- `POST /upload/rank-candidates` (multipart upload: one JD file + multiple resume files, parses each via Docling/Gemini, ranks the batch, and reports per-resume parse failures without stopping the batch)
- `POST /upload/parse-jd`, `POST /upload/parse-resume`, `POST /upload/parse`, `POST /upload/parse/start`, `GET /upload/parse/status/{job_id}` (single-document parsing, sync and background-tracked)
- `POST /pipeline/run` / `POST /pipeline/resume` (LangGraph human-in-the-loop pipeline, see above)
- `GET /runs`, `GET /runs/{run_id}`, `PATCH /runs/{run_id}/candidates/{candidate_id}/shortlist` (recruiter shortlist history, multi-tenant — scoped to the authenticated recruiter's own `owner_id`)
- `GET /candidates/{candidate_id}/comments`, `POST /candidates/{candidate_id}/comments` (recruiter candidate comments with an explicit caution flag)
- `GET /job-seeker/resume`, `PUT /job-seeker/resume` (saved resume, backs the Profile page)
- `GET /job-seeker/matches` (personalized job matches — LLM match-scoring against the saved resume, see below)
- every route declares a Pydantic `response_model` (`backend/app/schemas/`), not plain dicts

### Job search (job seeker "search real jobs")

Implemented:

- `backend/app/services/job_search_service.py`
- `backend/app/query_expansion_repository.py`
- `backend/app/schemas/jobs.py`
- `web-app/src/features/job-seeker/JobSearchResultsPage.tsx` (Indeed-style list/detail page), `JobFitCheck.tsx` (per-job "analyze your fit" using only a resume, no JD upload needed since the job's own description is used)

Current capabilities:

- searches SerpApi's Google Jobs engine first (full descriptions, direct apply links); automatically falls back to Bright Data (Web Unlocker product, HTML-parsed) if SerpApi fails or its free-tier quota (250/month) is exhausted — Bright Data also returns full descriptions once you know the right target (`udm=8` jobs-vertical param, not the deprecated `ibp=htl;jobs`)
- Groq generates up to 3 related job titles per query (e.g. "ML Engineer" also searches "Applied Scientist") and fans out the search across all of them, merging/deduping results; expansions are cached in a MySQL `query_expansions` table so repeat searches don't re-call Groq
- rejected sources, documented so they aren't re-investigated: Adzuna/Jooble (hard ~300-500 char description truncation, no API-level fix), Remotive (full descriptions but remote-jobs-only, dropped for narrower coverage), LinkedIn scraping including Bright Data's own LinkedIn dataset product (declined — ToS/legal risk), JobsPipe (worse free tier than SerpApi, requires a card)
- **(Added 2026-08-04) Country-specific local job board scraping**: SerpApi's `google_jobs` engine rejects Ireland/Australia/New Zealand/Poland outright, and Bright Data's Google-Jobs-vertical scrape is also confirmed empty for those markets — `COUNTRY_JOB_BOARD_SCRAPERS` in `job_search_service.py` routes those four straight to the locally-dominant board instead (Indeed's own country sites for ie/au/nz, pracuj.pl for pl), scraped directly via the same Bright Data Web Unlocker zone, for full (not snippet-truncated) descriptions. SEEK was evaluated for au/nz but rejected — its `robots.txt` disallows `*/job/*`, which Bright Data's standard access tier respects and blocks, so it can't return full descriptions without upgraded account access; Indeed already covers those markets too, so it's reused as-is instead of a SEEK-specific scraper.

### Authentication and multi-tenancy

Implemented:

- `backend/app/auth/` — `security.py` (JWT via PyJWT + bcrypt), `dependencies.py` (`get_current_claims`/`require_role`, with a 5-minute verified-role cache), `users_repository.py`; `backend/app/schemas/auth.py`; `users` table (`role` is `recruiter` or `job_seeker`, one persona per account)
- `POST /auth/register`, `POST /auth/login`, `GET /auth/me`; `require_role` dependency gates recruiter-only and job-seeker-only routes
- Individual-account tenancy: a recruiter's `screening_runs`/`pipeline_reviews` are scoped to their own `owner_id`, not shared with other recruiters even when they screen the same candidate (`candidates` stays a global table, matched by email — see its schema comment)
- IDOR fix: job-seeker `candidate_id` (the localStorage-generated job-search identity) is validated against the authenticated account rather than trusted as a client-supplied value
- **(Added 2026-12-24) Every route that parses documents or calls an LLM requires an account.** Recruiter-only: `/rank-candidates`, `/rerank-shortlist`, `/save-rankings` (now records `owner_id` — it used to write ownerless runs), `/upload/rank-candidates`, `/upload/parse/start`, `/upload/parse/status/{job_id}` (scoped to the recruiter who started the job). Any account: `/analyze-profile-gap`, `/tailor-resume`, `/upload/parse-jd`, `/upload/parse-resume`, `/upload/parse` (non-recruiters limited to one resume per call). Only `/health`, `/auth/*` and `/jobs/search` (logged-out browsing is deliberate) stay public.
- **Rate limits** (`backend/app/rate_limit.py`, in-memory, single Uvicorn worker): login 10/15min per email + 30/15min per IP; register 5/hour per IP; guest creation 10/hour per IP + 200/hour site-wide; `/jobs/search` 30/10min per IP; LLM/parse routes 60/hour per account (20 for guests). Per-IP keys use the leftmost `X-Forwarded-For` entry, which is spoofable — they're a speed bump, backed by the unspoofable per-email/per-account/global limits. All limits are env-configurable (see `.env.example`).
- Job-match quota now charges every job actually sent to the LLM (up to 25 per call), not just the `top_n` returned — previously `top_n=1` bought a full scoring call for 1 unit.

### Guest access

Implemented (2026-12-24/26):

- `POST /auth/guest {role}` — creates a real throwaway `users` row (email `guest-<random>@guest.invalid`, random unusable password, display name "Guest"), so all existing `owner_id`/`user_id` scoping applies unchanged. No schema change: guests are identified by the reserved `.invalid` email domain plus a signed `guest: true` JWT claim. Guest tokens last 24h (vs. 7 days); `/auth/login` rejects guest emails.
- Guests get smaller budgets: 20 LLM calls/hour, 25 job matches/day (`GUEST_JOB_MATCH_DAILY_LIMIT`).
- `POST /auth/upgrade-guest` — turns the guest into a real account **in place** (sets email/password/name on the same `users.id`), so the saved resume, job history, shortlists and comments all carry over with nothing copied. The UPDATE only matches a still-guest row, so a stale guest token can't re-run it. An email that already has an account gets a 409 — merging guest work into an existing account is deliberately not supported.
- Frontend: "Try as a guest recruiter / job seeker" on the login page (`GuestLoginButtons.tsx`); an inline "log in or continue as guest" prompt (`SignInPrompt.tsx`) on the job-seeker page and the job-search fit check, which logged-out visitors can still reach; a "Guest" badge with "Create account" (upgrades in place, role fixed to the guest's) and "Exit guest" in the nav.
- Not done: deleting old guest rows (they accumulate); carrying over job history from *before* the guest session (fully logged-out browsing uses a localStorage UUID, not an account).

### Recruiter shortlist history and candidate comments

Implemented:

- `GET /runs`, `GET /runs/{run_id}`, `PATCH /runs/{run_id}/candidates/{candidate_id}/shortlist` — "My Shortlists" history, scoped to the recruiter's own `owner_id`
- `candidate_comments` table + `GET`/`POST /candidates/{candidate_id}/comments` — free-text notes scoped to `author_id`, plus an explicit `is_caution` checkbox (the LLM also reasons over comment text for caution signals, but the checkbox guarantees a flag surfaces even when phrasing is ambiguous)

### Job seeker saved resume, profile page, and job history

Implemented:

- `job_seeker_profiles` table, `GET`/`PUT /job-seeker/resume`
- `web-app/src/features/job-seeker/ProfilePage.tsx` — explicit save/manage flow for a job seeker's resume (nav link shows the user's name once logged in), separate from the implicit background-save `ProfileGapForm.tsx` already had
- `web-app/src/features/job-seeker/MyJobsPage.tsx` — liked/applied job history with an explicit "did you apply?" confirmation (can't detect a real application, only a click-through), plus the ability to clear history

### Resume tailoring and personalized job matches

Implemented:

- `backend/app/services/llm_provider.py` — shared Groq-primary (`openai/gpt-oss-120b`, `GROQ_CHAT_MODEL`)/Gemini-fallback JSON chat helper. The Gemini fallback (`gemini-3.1-flash-lite`, `JOB_SEEKER_GEMINI_MODEL`) uses `GOOGLE_API_KEY_2` from a separate Google account so job-seeker features never spend the recruiter pipeline's quota. Mistral was primary until 2026-12-27, when its Free plan stopped including API calls (402 `billing_no_api_budget_configured`); it was replaced rather than paid for. On the benchmark scenarios flash-lite matched Groq's accuracy at the same ~1.7s; non-lite Gemini flash models took 20-160s and hit 503s
- `backend/app/services/resume_tailoring_service.py` + `POST /tailor-resume` — rewrites summary/experience emphasis for a specific job, grounded in the existing deterministic gap analysis so it can't fabricate experience; also surfaces skills genuinely demonstrated in experience/projects prose but missing from the skills section (contextual read, not keyword matching — e.g. "built REST APIs with Flask" surfaces Flask even if "Flask" never appears in the skills list)
- `backend/app/services/job_matching_service.py` + `GET /job-seeker/matches` — scores a pooled job search against the user's saved resume with match%, sorted best-first; `job_match_usage` table enforces a per-user daily quota (default 100/day, `JOB_MATCH_DAILY_LIMIT` env var) since Groq/Gemini quotas are shared org-wide, not per-user
- `web-app/src/features/job-seeker/MatchesPage.tsx`, `TailorResumePanel.tsx` — job-seeker-only nav section; each matched job shows "Tailor my resume" rather than the full gap-analysis flow, since the match% already substitutes for it

### Malformed LLM JSON handling

Implemented:

- `backend/app/utils/llm_json.py::parse_llm_json` — shared strip-fences + try/except + `{"error", "raw_response"}` pattern (previously only `llm_parser.extract_structured_resume` had this)
- `jd_parser.extract_structured_jd` now returns `{"error": ..., "raw_response": ...}` on failure instead of a bare `{}`, and `resume_intake_service.parse_jd_upload` surfaces that error the same way the resume path already did
- `matcher.education_match` / `experience_match` / `analyze_match` no longer raise an uncaught `JSONDecodeError` on malformed output
- `batch_ranker.batch_education_match` and `shortlist_reranker.rerank_experience_relevance` — the two functions actually on the live `/rank-candidates` and `/rerank-shortlist` paths — degrade gracefully on a parse failure (fall back to "not evaluated" stubs / first-pass score carried forward) instead of 500ing the whole request

### Automated tests

Implemented:

- `tests/` (pytest) covering parser, matcher, batch ranker, shortlist reranker, input service, resume intake service, the LangGraph pipeline, and every FastAPI route (including response-model validation)
- `conftest.py` at repo root so tests can import the top-level scripts as modules
- `tests/_fakes.py` — a small fake Gemini client/response pair (no new mocking dependency) used to test the Gemini-calling functions without hitting the real API
- Gemini-calling functions now have success + malformed-JSON test coverage: `education_match`, `experience_match`, `analyze_match`, `extract_structured_jd`, `batch_education_match`, `rerank_experience_relevance`
- `tests/test_api_auth_guards.py` — real-JWT coverage (no dependency override) of route auth gating, guest login/upgrade, rate limits, and job-match quota accounting
- **(Added 2026-12-27) Tests gate deploys**: the backend workflow runs `pytest` on Python 3.11 (matching the Dockerfile) with dummy secrets and an unreachable MySQL before pushing to the Space; the web-app workflow runs `npm test` before building. A failing test blocks the deploy. The suite is fully hermetic — it fakes every LLM/DB/HTTP call — so CI needs no real credentials.

## Current Completion Estimate

Approximate status: 90-95%.

The project has a working AI pipeline prototype (including a LangGraph-orchestrated, human-in-the-loop pipeline with a relative-score fallback so a strict all-must-haves gate doesn't dead-end real batches), a FastAPI backend with typed request/response schemas and JWT-based recruiter/job-seeker authentication with multi-tenant scoping, malformed-LLM-JSON handling, background-threaded resume parsing with live progress tracking, persistence on TiDB Cloud (production-stable, full auth-era schema confirmed applied 2026-08-04), a synthetic benchmark suite backing the ranking-quality claims plus a labeled LLM judgment-quality benchmark (education-match/experience-relevance scored against the live model, 8/8 agreement with human labels), local reproducibility via `docker-compose.yml`, and — all live in `web-app/` (deployed to GitHub Pages, backend on Hugging Face Spaces) — the recruiter dashboard (candidate comparison, CSV export, shortlist history, candidate comments), the job seeker dashboard (qualification-gap analysis, resume tailoring, personalized job matches with LLM scoring, saved-resume profile page, "search real jobs" with country-specific full-description scraping for markets SerpApi/Google don't cover, and liked/applied job history). It is not yet a complete product — remaining gaps are UI polish and demo assets, not core functionality.

Major missing pieces:

- further UI/UX polish
- documentation and demo assets

## Known Issues

- (Resolved 2026-12-27) Job-seeker LLM features were silently degraded: Groq retired `llama-3.1-8b-instant` (404) and Mistral's Free plan stopped including API calls (402 `billing_no_api_budget_configured`). Groq now uses `openai/gpt-oss-120b`/`gpt-oss-20b` (env-overridable) and Mistral was replaced by a Gemini fallback on a second Google account's key (`GOOGLE_API_KEY_2`). Groq's free tier on this key is 100 requests/day and 8K tokens/min per model.
- (Resolved) The repo previously had no commits. It now has an initial commit and is pushed to `https://github.com/Parami-Kris/AI-Talent-Intelligence-Platform`.
- (Resolved) The LangGraph pipeline's resume step used to depend on an in-memory checkpointer that wouldn't survive a process restart. Fixed via a durable `pipeline_reviews` MySQL table — see the LangGraph section above.
- (Resolved) Render's free tier couldn't run the backend — Docling's dependency chain (`torch`/`transformers`/`docling-ibm-models`) is too heavy for its 512MB RAM / 0.1 CPU, causing either OOM kills or startup timeouts. Moved backend hosting to Hugging Face Spaces (Docker SDK), which has much more headroom on its free CPU tier.
- (Resolved 2026-07-15) Aiven's free-tier MySQL auto-powered-off after inactivity, which would hard-fail the app's core persistence if hit while asleep. Migrated production to TiDB Cloud Serverless (verified via a direct connection: schema present, all 6 tables match `backend/schema.sql`; HF Space secrets `MYSQL_HOST`/`PORT`/`USER`/`PASSWORD`/`DATABASE` all updated to point at it, `MYSQL_DATABASE=ai_resume_screening`).
- (Resolved 2026-08-04) Production TiDB was still on the pre-auth schema — `users` and every table/column added since (`candidate_comments`, `job_seeker_profiles`, `owner_id`/`is_shortlisted`/`email_normalized`/`phone_normalized`, `job_match_usage`) had only ever been applied locally, so recruiter/job-seeker login was non-functional in production despite being fully built and tested. Applied the full migration by hand, in dependency order, directly against prod TiDB; verified via a live schema check afterward. See the Database section above for the full story and the "new table on an existing prod DB" gotcha that caused it.

## Next Engineering Tasks

### Phase 1 - Backend foundation (done)

Goal: turn scripts into backend services without breaking current scripts.

Done:

- FastAPI app with health, ranking, reranking, profile-gap, persistence, upload, and LangGraph pipeline endpoints
- ranking logic in service modules
- request and response schemas (Pydantic)
- connected to the MySQL repository layer
- shared malformed-LLM-JSON error handling (`pipeline/jd_parser.py`, `pipeline/matcher.py`, `pipeline/batch_ranker.py`, `pipeline/shortlist_reranker.py`)
- mocked test coverage for the Gemini-calling functions

### Phase 2 - Multi-resume ingestion (mostly done)

Goal: support real batches instead of only synthetic JSON.

Done:

- `POST /upload/rank-candidates` accepts a JD file plus multiple resume files (PDF/DOCX/TXT via Docling)
- parses each resume independently and reports failures without stopping the batch
- reuses `pipeline/parser.py` / `pipeline/llm_parser.py` / `pipeline/jd_parser.py` for extraction

Still open:

- a CLI equivalent (`parse_resumes_folder.py`) for local/offline batch parsing of a folder of PDFs
- store parsed candidates (not just rankings) in MySQL

### Phase 3 - Web app (done)

Goal: build a recruiter-facing interface first, then extend it into a job seeker interface.

Done:

- React (Vite + TypeScript) frontend, deployed to GitHub Pages
- upload JD / upload resumes / run ranking / show ranking table (card and table views)
- candidate detail drawer, evidence and missing must-haves
- final reranking result and human review flow

Job seeker mode (done):

- upload own resume, with a paste-text-or-upload-file toggle for the JD
- qualification gaps, missing must-haves, suggested projects, resume improvement recommendations, role-readiness score
- route at `/job-seeker`, reachable from the main nav
- job search recommendation memory (added 2026-07-15): an anonymous, localStorage-generated `candidate_id` (upgradeable to an email-based identity later with no schema change) is attached to search/view/apply/like activity, logged to a new `candidate_job_events` table. Signals are weighted `liked` (3) > `applied`, inferred from clicking the external posting link (2) > `viewed`, from opening a result's detail (1) — deliberately content-based/frequency-based rather than embeddings or collaborative filtering, since there's no real user base yet to make either of those worthwhile. When a candidate searches with an empty keyword, `GET /jobs/search` falls back to their highest-weighted past job title instead of erroring, with the UI showing "No keyword entered — showing results for X, based on jobs you've liked, applied to, or viewed." Falls back to a 422 ("enter a keyword") only when there's truly no history yet.

Recruiter dashboard additions since initial Phase 3 (done):

- candidate detail moved from an overlay drawer to a persistent split view (compact list + docked profile panel), used consistently across the review, final-results, and no-eligible-candidates screens
- job-hopper detection (`job_stability` signal on every ranked candidate — flags frequent short stints without auto-disqualifying, per the human-review design principle)
- relative-score fallback shortlist: when zero candidates meet every hard must-have, the pipeline no longer dead-ends — it shortlists from whoever clears a 50/100 floor (anchored to the batch's top scorer, still capped by the requested shortlist size) instead
- deterministic per-candidate education summary (`"<degree> from <institution> (<year>)"`), shown regardless of whether the JD has an education requirement, independent of LLM evidence-text quality
- fixed a JD-parser bug where a placeholder value like `"Not specified"` for `education_required` was treated as a real requirement, sending every candidate through pointless (and uniformly low-scoring) LLM education evaluation
- multi-select candidate comparison (side-by-side table: score, skills matched/missing, experience, education, job stability, LLM relevance)
- CSV export of any candidate group/results table
- resume-parsing progress tracking (`POST /upload/parse/start` + `GET /upload/parse/status/{job_id}`, polled by the frontend) — Docling/Gemini parsing now runs in a background thread instead of blocking the whole server, and the UI shows live "X of Y resumes parsed" + an ETA instead of a blind wait

### Phase 4 - Explainability and evaluation (done)

Goal: make it credible as an Advanced AI project.

Done:

- synthetic benchmark scenarios (`benchmarks/scenarios.py`) covering eligibility gating, job-hopper detection, the "no education requirement" edge case, and the relative-score fallback pool — run via `python -m benchmarks.run_evaluation` (also wired into the normal `pytest` suite via `tests/test_benchmarks.py`)
- first-pass vs. reranked comparison scenario, demonstrating why the LLM reranking stage changes candidate order
- LLM judgment-quality benchmark (`benchmarks/llm_quality_scenarios.py` + `run_llm_quality_eval.py`): 8 hand-labeled cases run against the *live* Gemini API to check `education_match` and `rerank_experience_relevance`'s actual judgment quality, not just the parsing/blending code around them — makes real API calls, so it's opt-in (`python -m benchmarks.run_llm_quality_eval`, or `RUN_LLM_QUALITY_BENCHMARK=1 pytest tests/test_llm_quality_eval.py`) rather than part of the default pytest run. Current result: 8/8 agreement with the human-labeled expectations.
- `benchmarks/README.md` documents both benchmark suites and what each does and doesn't cover

Not done (deliberately out of scope for now):

- score contribution view (a per-candidate breakdown UI of how much each factor contributed to the final score — the raw numbers are already visible in the candidate detail panel, but not a dedicated visualization)
- fairness/human-review limitations write-up
- clustering visualization (optional even in the original plan)

### Phase 5 - RAG and embeddings, only if useful

(2026-12-27: evaluated for semantic skill matching and job pre-ranking; both switched off - see item 4 under Near-Term Priority.)

Potential useful RAG features:

- retrieve exact resume evidence chunks behind a score
- recruiter Q&A over candidates
- job seeker Q&A over profile gaps
- skill ontology retrieval instead of hardcoded aliases

Avoid adding RAG only for buzzwords.

### Phase 6 - Docker and local reproducibility (done)

Goal: let someone clone the repo and run the full stack locally without manually
installing Docling's heavy dependency chain (torch/transformers/docling-ibm-models)
or standing up a local MySQL — production deployment itself was already solved
(HF Spaces + GitHub Pages + TiDB Cloud), so this phase was scoped down to just
that gap.

Done:

- `Dockerfile` for the backend (already existed for the HF Spaces deploy, reused as-is)
- `docker-compose.yml`: backend + a local MySQL 8 service auto-initialized from `backend/schema.sql`, `docker compose up --build` — see README's "Local development with Docker" section

Deliberately not done (would be redundant, not deferred-for-later):

- frontend Docker or Vercel deployment — the frontend already auto-deploys to GitHub Pages on every push to `main`
- an additional/alternative hosted backend — already live on Hugging Face Spaces; `render.yaml` is kept in the repo from an earlier attempt in case a paid tier is worth revisiting, but nothing further is planned here

## Near-Term Priority

Phases 1-6 are done, plus the production DB migration to TiDB (including the full auth-era schema, confirmed applied 2026-08-04), authentication/multi-tenancy, recruiter shortlist history and comments, the job seeker resume-tailoring/personalized-matches/profile-page/country-scraping features, and (Dec 2026) route auth/rate limiting and guest access. Plan as of 2026-12-27, each item checked against the code first:

**A. Housekeeping** — done 2026-12-27: guest/auth commits pushed, this doc updated, local `.venv` rebuilt on Python 3.11 to match the Dockerfile and CI (`lxml<6` has no Python 3.14 wheel on Windows, so a 3.14 venv can't install `requirements.txt`).

**B. Safety net** — done 2026-12-27: tests gate both deploys (see Automated tests).

**C. Job seeker output** (~½ day)
1. ~~Sample data for guests~~ — decided against (2026-12-27): real users bring their own JD/resumes, and showing the recruiter flow to people evaluating the project is the demo video's job, not the site's. A "how it works" walkthrough of the recruiter stage may be added later.
2. ~~Tailored resume download as .docx (PDF optional)~~ — done 2026-12-27: `POST /tailor-resume/export` renders the structured `tailored_resume` as .docx (python-docx) or PDF (fpdf2 + bundled DejaVu fonts); `TailorResumePanel.tsx` offers Copy, Download .docx and Download .pdf, falling back to .txt for older plain-text results.

**D. Cost and speed** (~½ day)
3. ~~Cache job search results and match scores~~ — done 2026-12-27: `job_cache_repository.py` adds `job_search_cache` (per search term, 12h TTL, `JOB_SEARCH_CACHE_TTL_HOURS`) and `job_match_scores` (per user + resume hash + job, 7-day TTL, `JOB_MATCH_SCORE_TTL_HOURS`); tables self-create on first use. Revisiting matches costs no LLM calls or quota; editing the resume re-scores.

**E. Headline feature** (2-3 days) — Phase 5, now with a concrete need
4. ~~Embedding-based skill matching~~ — evaluated 2026-12-27 and **switched off**. Semantic skill matching was rejected: no similarity threshold separates synonyms from look-alikes (bge-small: `Java`~`JavaScript` 0.83), and skill matching feeds hard eligibility. Embedding pre-ranking of the job-match pool works on clean data but cost ~23s model load + 6-8s per request on a laptop (worse on HF's free CPU), degraded badly on realistic boilerplate (17 mis-ordered pairs in one case), and only picks which 25 of ~40 results get scored. `backend/app/services/embedding_service.py` is kept and unit-tested but not called by any route, and `sentence-transformers` is not in `requirements.txt`; evidence in `benchmarks/run_embedding_eval.py`, `benchmarks/embedding_report.md` and `benchmarks/README.md`. The real problem behind it - job matching only sent the LLM the first 600 chars of each description, which on live SerpApi results was almost always company blurb - is fixed instead (2026-12-27): `job_matching_service._job_excerpt` keeps a ~150-char intro plus the requirements section (explicit headings like "Requirements"/"Required Qualifications"/"Must-Have" preferred over soft ones like "About you"; inline headings in line-break-free postings handled) within the same 600-char budget. On 10 live postings it found the right section in all 9 long ones, and match reasons switched from guesses ("Python, AWS Lambda and Docker suit remote backend work" for a Java/Spring role, 60%) to the stated requirements (20%, "lacks Java/Spring Boot and required senior-level experience").

**F. Features — pick by interest** (~1 day each, none built)
5. Cover letter generation, reusing the tailoring inputs (JD + resume + gap analysis).
6. Application tracker stages — partly built: My Jobs has liked/applied with a "did you apply?" confirmation; add saved → applied → interview → offer/rejected, notes and dates (extends `candidate_job_events`).
7. Recruiter interview questions generated from each shortlisted candidate's gaps and weak evidence.
8. Job alerts — saved search, daily run, email for new high-scoring jobs. Heaviest (scheduler + email); depends on 3.

**Backlog**: delete guest accounts older than 7 days; store parsed candidates in MySQL (Phase 2 leftover); score contribution view (Phase 4, out of scope); folder-parsing CLI (Phase 2 leftover).

## Notes for Recruiter/LinkedIn Positioning

Avoid presenting the project as:

> I used Gemini to score resumes.

Present it as:

> I built an end-to-end AI Talent Intelligence Platform with document parsing, structured resume/JD extraction, deterministic eligibility checks, evidence-backed ranking with a relative-scoring fallback for realistic (non-100%) candidate pools, job-hopping/tenure signals surfaced for human review rather than auto-rejection, a LangGraph-orchestrated ranking pipeline with a human-in-the-loop review checkpoint (including candidate comparison and CSV export), job seeker qualification-gap analysis, LLM-based shortlist reranking, a synthetic benchmark suite backing the ranking-quality claims, MySQL persistence, and recruiter/job-seeker dashboards.

Possible resume bullet:

> Built an AI-assisted talent intelligence platform using Python, Gemini, LangGraph, Docling, and MySQL, combining structured resume/JD parsing, deterministic eligibility checks with a relative-scoring fallback, evidence-backed scoring, batch ranking, LLM-based shortlist reranking, a stateful human-in-the-loop review pipeline with candidate comparison, a synthetic benchmark suite for ranking-quality evaluation, and job seeker qualification-gap analysis.
