import json
import os

import httpx
from google import genai
from google.genai import types as genai_types

# Job-seeker Gemini: a SEPARATE Google account's key (GOOGLE_API_KEY_2), so
# tailoring/matching never eat the recruiter pipeline's GOOGLE_API_KEY quota -
# the quota-isolation reason separate providers were chosen for these features in
# the first place still holds. gemini-2.5-* is closed to new accounts (404),
# hence a 3.x model. thinking_level=low keeps latency down; these are
# structured rewrite/scoring tasks, not multi-step reasoning. flash-lite was
# as accurate as Groq and as fast (~1.7s) on the benchmark scenarios; the
# non-lite flash models took 20-160s and returned 503 "high demand".
JOB_SEEKER_GEMINI_MODEL = os.environ.get("JOB_SEEKER_GEMINI_MODEL", "gemini-3.1-flash-lite")
JOB_SEEKER_GEMINI_THINKING = os.environ.get("JOB_SEEKER_GEMINI_THINKING", "low")
_gemini_client: genai.Client | None = None

GROQ_BASE_URL = "https://api.groq.com/openai/v1/chat/completions"
# llama-3.1-8b-instant was retired by Groq (404 model_not_found, found
# 2026-12-27), which silently broke this whole fallback. gpt-oss-120b supports
# json_object mode and responds in well under a second; env-overridable so
# the next retirement is a config change, not a deploy.
GROQ_MODEL = os.environ.get("GROQ_CHAT_MODEL", "openai/gpt-oss-120b")


def _get_gemini_client() -> genai.Client | None:
    global _gemini_client
    api_key = os.environ.get("GOOGLE_API_KEY_2")
    if not api_key:
        return None
    if _gemini_client is None:
        _gemini_client = genai.Client(api_key=api_key)
    return _gemini_client


def _call_gemini(prompt: str, max_tokens: int) -> dict | None:
    client = _get_gemini_client()
    if client is None:
        return None

    try:
        config = genai_types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.3,
            # Gemini 3 counts thinking tokens against max_output_tokens, so
            # leave headroom on top of the answer budget callers ask for.
            max_output_tokens=max_tokens + 4000,
            thinking_config=genai_types.ThinkingConfig(thinking_level=JOB_SEEKER_GEMINI_THINKING),
        )
        response = client.models.generate_content(
            model=JOB_SEEKER_GEMINI_MODEL, contents=prompt, config=config
        )
        if not response.text:
            return None
        result = json.loads(response.text)
        return result if isinstance(result, dict) else None
    except Exception:
        # The SDK raises its own error types (APIError, quota 429s, network);
        # any failure just means "try the next provider".
        return None


def _call_groq(prompt: str, max_tokens: int) -> dict | None:
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return None

    try:
        response = httpx.post(
            GROQ_BASE_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": GROQ_MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.3,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
            },
            timeout=30,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return json.loads(content)
    except (httpx.HTTPError, KeyError, IndexError, TypeError, json.JSONDecodeError):
        return None


def chat_completion_json(prompt: str, max_tokens: int = 2000) -> dict | None:
    """Shared provider for the job-matching and resume-tailoring features:
    Groq first (primary), then Gemini on a separate Google account
    (GOOGLE_API_KEY_2) if Groq errors (e.g. its 100-requests/day free-tier
    limit), has no key configured, or its response doesn't parse as JSON.
    Returns None (never raises) if both fail or neither key is set, so
    callers degrade gracefully the same way job_search_service.py's Groq query
    expansion already does - a missing/failed LLM call skips the feature, not
    the whole request.

    Mistral was primary until 2026-12-27; its Free plan stopped including API
    calls (402 billing_no_api_budget_configured), so it was replaced here.
    """
    result = _call_groq(prompt, max_tokens)
    if result is not None:
        return result
    return _call_gemini(prompt, max_tokens)
