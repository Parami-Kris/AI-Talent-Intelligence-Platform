from typing import Any

from backend.app.ranking_repository import (
    insert_candidate_ranking,
    insert_score_evidence,
    insert_screening_run,
    upsert_candidate,
)
from pipeline.save_rankings_to_mysql import collect_evidence
from pipeline.shortlist_reranker import is_on_shortlist


def save_rankings_payload(
    rankings: dict[str, Any],
    run_name: str,
    source_file: str = "api_payload",
    owner_id: int | None = None,
) -> dict[str, Any]:
    run_id = insert_screening_run(
        run_name=run_name,
        job_title=rankings.get("job_title"),
        ranking_rule=rankings.get("ranking_rule"),
        source_file=source_file,
        owner_id=owner_id,
    )

    results = rankings.get("results", [])
    # A reranked run carries every first-pass candidate, but only the LLM
    # shortlist + manual additions are "shortlisted". A plain first-pass
    # payload (no rerank at all) keeps everyone shortlisted, as before.
    has_shortlist = any(is_on_shortlist(result) for result in results)

    saved_rankings = 0
    for result in results:
        candidate_id = upsert_candidate(
            name=result.get("candidate_name", "Unknown Candidate"),
            email=result.get("email"),
            phone=result.get("phone"),
        )
        ranking_id = insert_candidate_ranking(
            run_id, candidate_id, result, is_shortlisted=is_on_shortlist(result) if has_shortlist else True
        )

        for score_type, evidence_items in collect_evidence(result).items():
            insert_score_evidence(ranking_id, score_type, evidence_items)

        saved_rankings += 1

    return {
        "run_id": run_id,
        "saved_rankings": saved_rankings,
    }
