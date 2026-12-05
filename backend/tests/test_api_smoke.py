"""API smoke tests covering health check, 7 core endpoints, and no-key degradation."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.database.seed import load_default_profile


def test_health_check_and_no_key_mode(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["db_projects_count"] >= 3
    assert data["ai_online"] is False
    assert data["mode"] == "NO_KEY_DEMO"


def test_health_check_passes_runtime_model_header_without_leaking_key(
    client: TestClient,
) -> None:
    secret_key = "sk-runtime-health-secret-never-echo"
    resp = client.get(
        "/api/health",
        headers={
            "X-LLM-API-Key": secret_key,
            "X-LLM-Model": "deepseek-chat",
        },
    )
    assert resp.status_code == 200
    assert secret_key not in resp.text
    data = resp.json()
    assert data["ai_online"] is True
    assert data["mode"] == "ONLINE_AI"
    assert data["model"] == "deepseek-chat"

    # Model header alone without API key must stay in NO_KEY_DEMO mode
    no_key_resp = client.get("/api/health", headers={"X-LLM-Model": "deepseek-chat"})
    assert no_key_resp.status_code == 200
    no_key_data = no_key_resp.json()
    assert no_key_data["ai_online"] is False
    assert no_key_data["mode"] == "NO_KEY_DEMO"
    assert no_key_data["model"] is None


def test_search_projects_and_filters(client: TestClient) -> None:
    resp = client.get("/api/projects")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["total"] >= 3
    assert payload["contains_demo_fixtures"] is True
    all_ids = {p["project_id"] for p in payload["items"]}
    assert "DEMO-SYSU-2026F-01" in all_ids

    # Filter by region
    sg_resp = client.get("/api/projects", params={"region": "新加坡"})
    assert sg_resp.status_code == 200
    sg_items = sg_resp.json()["items"]
    assert len(sg_items) >= 1
    assert all("新加坡" in p["country_region"] for p in sg_items)
    assert "DEMO-SYSU-2026F-01" in {p["project_id"] for p in sg_items}

    # Filter by historical batch
    hist_resp = client.get("/api/projects", params={"is_historical_batch": "是"})
    assert hist_resp.status_code == 200
    hist_items = hist_resp.json()["items"]
    assert len(hist_items) >= 1
    assert all(p["is_historical_batch"] == "是" for p in hist_items)
    assert "DEMO-SYSU-2025F-02" in {p["project_id"] for p in hist_items}


def test_check_eligibility_endpoint_four_states(client: TestClient) -> None:
    profile = load_default_profile().model_dump(mode="json")
    resp = client.post("/api/check-eligibility", json={"profile": profile})
    assert resp.status_code == 200
    data = resp.json()
    status_by_id = {r["project_id"]: r["overall_status"] for r in data["results"]}

    assert status_by_id["DEMO-SYSU-2026F-01"] == "NOT_ELIGIBLE"
    assert status_by_id["DEMO-SYSU-2025F-02"] == "NEEDS_VERIFICATION"
    assert status_by_id["DEMO-SYSU-2026F-03"] == "NOT_APPLICABLE"


def test_simulate_endpoint_newly_eligible(client: TestClient) -> None:
    profile = load_default_profile().model_dump(mode="json")
    resp = client.post(
        "/api/simulate",
        json={
            "base_profile": profile,
            "overrides": {
                "gpa": 3.5,
                "language_test_type": "IELTS",
                "language_total_score": 6.5,
                "language_subscores": {"writing": 6.0},
            },
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "DEMO-SYSU-2026F-01" in data["newly_eligible_ids"]


def test_check_timeline_and_generate_plan_no_key_degradation(client: TestClient) -> None:
    profile = load_default_profile().model_dump(mode="json")

    tl_resp = client.post("/api/check-timeline", json={"profile": profile})
    assert tl_resp.status_code == 200
    tl_data = tl_resp.json()
    assert len(tl_data["events"]) > 0
    assert any(c["conflict_type"] == "LATE_LANGUAGE_UNKNOWN" for c in tl_data["conflicts"])

    plan_resp = client.post("/api/generate-plan", json={"profile": profile})
    assert plan_resp.status_code == 200
    plan_data = plan_resp.json()
    assert plan_data["mode"] == "RULE_BASED_NO_KEY"
    assert len(plan_data["source_facts"]) >= 3
    assert len(plan_data["ai_inferences"]) >= 1
    assert len(plan_data["items_to_verify"]) >= 1


def test_parse_notice_no_key_and_cached_sample_and_irrelevant_file(client: TestClient) -> None:
    # 1. No-key live parse must NOT fake results
    no_key_resp = client.post(
        "/api/parse-notice",
        json={
            "raw_text": "关于选拔2026年秋季学期赴某大学校级交换生的通知：面向全校大二本科生，要求GPA不低于3.3，雅思总分6.5，网申截止日期2026年3月25日。"
        },
    )
    assert no_key_resp.status_code == 200
    no_key_data = no_key_resp.json()
    assert no_key_data["mode"] == "UNAVAILABLE_NO_KEY"
    assert no_key_data["is_live_ai"] is False
    assert no_key_data["draft_project"] is None

    # 2. Cached sample parse switch returns explicitly labeled demo result
    sample_resp = client.post("/api/parse-notice", json={"use_cached_sample": True})
    assert sample_resp.status_code == 200
    sample_data = sample_resp.json()
    assert sample_data["mode"] == "CACHED_SAMPLE"
    assert sample_data["is_cached_sample"] is True
    assert sample_data["draft_project"]["project_id"] == "SESSION-DEMO-EDIN-2026F"
    assert len(sample_data["uncertain_fields"]) >= 1

    # 3. Uploading an irrelevant file reports DOCUMENT_ERROR
    irrelevant_resp = client.post(
        "/api/parse-notice",
        files={"file": ("shopping_list.txt", "今天去超市买苹果香蕉和牛奶，明天去公园散步。".encode("utf-8"), "text/plain")},
    )
    assert irrelevant_resp.status_code == 200
    assert irrelevant_resp.json()["mode"] == "DOCUMENT_ERROR"


def test_verify_evidence_endpoint(client: TestClient) -> None:
    resp = client.post("/api/verify-evidence", json={"project_id": "DEMO-SYSU-2026F-01"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["passed"] is True
    assert data["coverage_ratio"] == 1.0


def test_static_homepage_served_by_fastapi(client: TestClient) -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "ExchangePilot" in resp.text

