"""Only the LLM shortlist + manual additions count as shortlisted after review.

merge_rerank_results carries every first-pass candidate forward, and
candidate_rankings.is_shortlisted defaulted to TRUE, so a top-2 review used to
save (and show) all candidates as the final shortlist.
"""

from backend.app.pipeline.ranking_graph import apply_review_decision
from backend.app.services import persistence_service


def _result(name, relevance=None, **extra):
    return {"candidate_name": name, "rank": 1, "overall_score": 50, "is_eligible": False,
            "experience_relevance": {"experience_relevance_score": relevance} if relevance is not None else None, **extra}


def _reranked():
    results = [_result("A", 98), _result("B", 55), _result("C"), _result("D")]
    summary = [{"candidate_name": r["candidate_name"], "final_rank": i} for i, r in enumerate(results, start=1)]
    return {"results": results, "summary": summary}


def test_review_edit_flags_llm_shortlist_and_manual_addition_only():
    reranked = apply_review_decision(
        _reranked(),
        {"results": []},
        {"action": "edit", "manual_additions": [{"candidate_name": "D", "override_reason": "strong interview"}]},
    )

    flags = {row["candidate_name"]: (row["is_shortlisted"], row["manually_added"]) for row in reranked["summary"]}
    assert flags == {"A": (True, False), "B": (True, False), "C": (False, False), "D": (True, True)}
    assert next(r for r in reranked["summary"] if r["candidate_name"] == "D")["override_reason"] == "strong interview"


def test_review_edit_adds_summary_row_for_candidate_missing_from_reranked_results():
    reranked = apply_review_decision(
        _reranked(),
        {"results": [_result("E")]},
        {"action": "edit", "manual_additions": [{"candidate_name": "E", "override_reason": "referral"}]},
    )

    row = next(r for r in reranked["summary"] if r["candidate_name"] == "E")
    assert row["is_shortlisted"] is True and row["manually_added"] is True


def _capture_inserts(monkeypatch):
    saved = {}
    monkeypatch.setattr(persistence_service, "insert_screening_run", lambda **kwargs: 1)
    monkeypatch.setattr(persistence_service, "upsert_candidate", lambda name, email, phone=None: name)
    monkeypatch.setattr(persistence_service, "insert_score_evidence", lambda *a: None)
    monkeypatch.setattr(persistence_service, "collect_evidence", lambda result: {})

    def insert(run_id, candidate_id, result, is_shortlisted=True):
        saved[candidate_id] = is_shortlisted
        return 1

    monkeypatch.setattr(persistence_service, "insert_candidate_ranking", insert)
    return saved


def test_persisting_a_reranked_run_saves_only_the_shortlist_as_shortlisted(monkeypatch):
    saved = _capture_inserts(monkeypatch)
    results = [_result("A", 98), _result("B", 55), _result("C"), _result("D", manually_added=True)]

    result = persistence_service.save_rankings_payload({"results": results}, run_name="r")

    assert saved == {"A": True, "B": True, "C": False, "D": True}
    assert result["saved_rankings"] == 4  # everyone is still saved, for later review


def test_persisting_a_plain_first_pass_payload_keeps_everyone_shortlisted(monkeypatch):
    saved = _capture_inserts(monkeypatch)

    persistence_service.save_rankings_payload({"results": [_result("A"), _result("B")]}, run_name="r")

    assert saved == {"A": True, "B": True}
