"""Unit tests for P1 freeze polish: deterministic extractor temporal calibration & SSRF-safe Feishu push."""

from __future__ import annotations

import json
import logging
from datetime import date
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.ai.client import DeepSeekClient
from backend.ai.extractor import extract_notice_with_report, reconcile_temporal_fields
from backend.api import notify as notify_module
from backend.api.notify import build_feishu_card_payload, validate_feishu_webhook_url
from backend.main import app
from backend.schemas import (
    ApplicationStatus,
    ProjectTimelineSummary,
    RiskLevel,
    TimelineConflict,
    TriState,
)


class _FakeOpenAIClient:
    def __init__(self, content: str) -> None:
        self._content = content
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **_kwargs: Any) -> Any:
        msg = SimpleNamespace(content=self._content)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")])


# ---------------------------------------------------------------------------
# 1. Deterministic is_historical_batch & application_status calibration tests
# ---------------------------------------------------------------------------


def test_reconcile_temporal_fields_calibrates_2026f_edge_batches_deterministically() -> None:
    ref = date(2026, 12, 6)

    # Case A: Explicit end_ym="2027-01" >= 2026-12 + past deadline 2026-02-08
    # Even if LLM drifted to historical="是" and status="开放", Python deterministically corrects both.
    case_a: dict[str, Any] = {
        "exchange_period": {"start_ym": "2026-08", "end_ym": "2027-01"},
        "application_deadline": "2026-02-08",
        "is_historical_batch": "是",
        "application_status": "开放",
    }
    reconcile_temporal_fields(case_a, reference_date=ref)
    assert case_a["is_historical_batch"] == "否"
    assert case_a["application_status"] == "截止"

    # Case B: Explicit end_ym="2026-06" < 2026-12 -> definitely historical
    case_b: dict[str, Any] = {
        "exchange_period": {"start_ym": "2026-03", "end_ym": "2026-06"},
        "application_deadline": "2025-10-08",
        "is_historical_batch": "否",
        "application_status": "状态待核实",
    }
    reconcile_temporal_fields(case_b, reference_date=ref)
    assert case_b["is_historical_batch"] == "是"
    assert case_b["application_status"] == "截止"

    # Case C: Missing end_ym, 2026F edge batch with deadline 2026-03-20 (< 365 days before 2026-12-06)
    # -> application_status="截止", is_historical_batch="未知" (eliminates LLM 是/否 drift)
    case_c: dict[str, Any] = {
        "exchange_period": {"start_ym": None, "end_ym": None, "raw_text": "2026年秋季学期"},
        "application_deadline": "2026-03-20",
        "is_historical_batch": "是",
        "application_status": "开放",
    }
    reconcile_temporal_fields(case_c, reference_date=ref)
    assert case_c["is_historical_batch"] == "未知"
    assert case_c["application_status"] == "截止"

    # Case D: Missing end_ym, deadline >= 365 days ago (2025-03-14 vs 2026-12-06) -> historical="是"
    case_d: dict[str, Any] = {
        "exchange_period": {"start_ym": None, "end_ym": None, "raw_text": "2025年秋季学期"},
        "application_deadline": "2025-03-14",
        "is_historical_batch": "未知",
        "application_status": "状态待核实",
    }
    reconcile_temporal_fields(case_d, reference_date=ref)
    assert case_d["is_historical_batch"] == "是"
    assert case_d["application_status"] == "截止"

    # Case E: Future deadline 2027-01-15 >= 2026-12-06 -> historical="否", status="开放" (unless "尚未开放")
    case_e_open: dict[str, Any] = {
        "exchange_period": None,
        "application_deadline": "2027-01-15",
        "is_historical_batch": "是",
        "application_status": "截止",
    }
    reconcile_temporal_fields(case_e_open, reference_date=ref)
    assert case_e_open["is_historical_batch"] == "否"
    assert case_e_open["application_status"] == "开放"

    case_e_not_yet: dict[str, Any] = {
        "exchange_period": None,
        "application_deadline": "2027-01-15",
        "is_historical_batch": "未知",
        "application_status": "尚未开放",
    }
    reconcile_temporal_fields(case_e_not_yet, reference_date=ref)
    assert case_e_not_yet["is_historical_batch"] == "否"
    assert case_e_not_yet["application_status"] == "尚未开放"

    # Case F: Both end_ym and application_deadline missing/conflict-nulled (like Springfield 2025F)
    # -> preserve model/original judgments untouched!
    case_f: dict[str, Any] = {
        "exchange_period": {"start_ym": None, "end_ym": None, "raw_text": "2025年秋季学期"},
        "application_deadline": None,
        "is_historical_batch": "是",
        "application_status": "截止",
    }
    reconcile_temporal_fields(case_f, reference_date=ref)
    assert case_f["is_historical_batch"] == "是"
    assert case_f["application_status"] == "截止"


def test_extractor_pipeline_applies_fixed_reference_date_and_resets_fabricated_deadline() -> None:
    notice = (
        "旅游学院关于选派本科生于2026年秋季学期赴日本立教大学交流学习的通知\n"
        "学习时间：2026年8月—2027年1月。\n"
        "选派对象：旅游学院全日制本科生。\n"
        "报名截止：2026年2月8日前。"
    )
    drifted_payload = {
        "is_valid_exchange_notice": True,
        "rejection_reason": None,
        "draft_project": {
            "project_id": "SESSION-REF-DATE-1",
            "university": "立教大学",
            "country_region": "日本",
            "project_type": "院级",
            "academic_term": "2026秋",
            "eligible_students": {
                "all_colleges": False,
                "colleges": ["旅游学院"],
                "majors": [],
                "grades": [],
                "raw_text": "旅游学院全日制本科生",
            },
            "gpa_requirement": None,
            "language_requirements": None,
            "application_deadline": "2026-02-08",
            "application_status": "开放",  # Wrong relative to 2026-12-06
            "allow_late_language": "未知",
            "exchange_period": {"start_ym": "2026-08", "end_ym": "2027-01", "raw_text": "2026年8月—2027年1月"},
            "is_historical_batch": "是",  # Wrong relative to 2026-12-06 since end_ym=2027-01
            "evidence": {
                "eligible_students": [{"quote": "旅游学院全日制本科生", "location": "正文第3段", "is_missing": False}],
                "application_deadline": [{"quote": "报名截止：2026年2月8日前", "location": "正文第4段", "is_missing": False}],
                "exchange_period": [{"quote": "学习时间：2026年8月—2027年1月", "location": "正文第2段", "is_missing": False}],
            },
        },
        "missing_fields": {},
        "uncertain_fields": [],
    }

    client = DeepSeekClient(
        api_key="sk-test-fixed-date",
        openai_client=_FakeOpenAIClient(json.dumps(drifted_payload, ensure_ascii=False)),
    )
    res_dec = extract_notice_with_report(
        raw_text=notice,
        reference_date=date(2026, 12, 6),
        client=client,
    )
    assert res_dec.response.draft_project is not None
    assert res_dec.response.draft_project.is_historical_batch == TriState.NO
    assert res_dec.response.draft_project.application_status == ApplicationStatus.CLOSED

    # Same notice evaluated on 2026-02-01 (before deadline): must be OPEN & non-historical
    client_early = DeepSeekClient(
        api_key="sk-test-fixed-date",
        openai_client=_FakeOpenAIClient(json.dumps(drifted_payload, ensure_ascii=False)),
    )
    res_early = extract_notice_with_report(
        raw_text=notice,
        reference_date=date(2026, 2, 1),
        client=client_early,
    )
    assert res_early.response.draft_project is not None
    assert res_early.response.draft_project.is_historical_batch == TriState.NO
    assert res_early.response.draft_project.application_status == ApplicationStatus.OPEN

    # Same notice evaluated on 2027-03-01 (after end_ym=2027-01): must be historical & CLOSED
    client_late = DeepSeekClient(
        api_key="sk-test-fixed-date",
        openai_client=_FakeOpenAIClient(json.dumps(drifted_payload, ensure_ascii=False)),
    )
    res_late = extract_notice_with_report(
        raw_text=notice,
        reference_date=date(2027, 3, 1),
        client=client_late,
    )
    assert res_late.response.draft_project is not None
    assert res_late.response.draft_project.is_historical_batch == TriState.YES
    assert res_late.response.draft_project.application_status == ApplicationStatus.CLOSED


# ---------------------------------------------------------------------------
# 2. Feishu Webhook SSRF Protection, Card Builder & Privacy Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://127.0.0.1:8000/api/health",
        "http://169.254.169.254/latest/meta-data/",
        "https://localhost/open-apis/bot/v2/hook/abcdef123456",
        "https://evil.example.com/open-apis/bot/v2/hook/abcdef123456",
        "http://open.feishu.cn/open-apis/bot/v2/hook/abcdef123456",
        "https://open.feishu.cn@evil.com/open-apis/bot/v2/hook/abcdef123456",
        "https://open.feishu.cn:8443/open-apis/bot/v2/hook/abcdef123456",
        "https://open.feishu.cn/open-apis/bot/v2/hook/../../admin",
        "https://open.feishu.cn/open-apis/bot/v2/hook/abcdef123456?next=http://127.0.0.1",
        "https://open.feishu.cn/open-apis/bot/v2/hook/",
        "https://open.feishu.cn/open-apis/bot/v2/hook/short",
    ],
)
def test_feishu_webhook_ssrf_allowlist_blocks_all_invalid_urls(bad_url: str) -> None:
    with pytest.raises(ValueError):
        validate_feishu_webhook_url(bad_url)

    with TestClient(app) as api_client:
        resp = api_client.post(
            "/api/notify/feishu",
            json={
                "webhook_url": bad_url or "invalid",
                "conflicts": [],
                "project_timelines": [],
            },
        )
    assert resp.status_code == 400
    # Must NEVER echo back the candidate URL in error detail
    if len(bad_url) > 10:
        assert bad_url not in resp.text


def test_feishu_notify_route_sends_card_and_never_logs_or_echoes_webhook_url(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_token = "secret_feishu_hook_token_987654321"
    valid_url = f"https://open.feishu.cn/open-apis/bot/v2/hook/{secret_token}"
    assert validate_feishu_webhook_url(valid_url) == valid_url
    assert validate_feishu_webhook_url(
        f"https://open.larksuite.com/open-apis/bot/v2/hook/{secret_token}"
    ).startswith("https://open.larksuite.com/")

    conflicts = [
        TimelineConflict(
            conflict_id="c-high-1",
            conflict_type="SCORE_AFTER_DEADLINE",
            severity=RiskLevel.HIGH,
            project_ids=["SYSU-TOURISM-2026F-RIKKYO"],
            title="立教大学：出分晚于截止且补交规则未知",
            detail="预计出分晚于网申截止日 48 天。",
            needs_verification=True,
            evidence_keys=["application_deadline"],
        ),
        TimelineConflict(
            conflict_id="c-med-2",
            conflict_type="TERM_OVERLAP",
            severity=RiskLevel.MEDIUM,
            project_ids=["P1", "P2"],
            title="学期重叠预警",
            detail="2027-03 至 2027-06 存在重叠。",
            needs_verification=False,
            evidence_keys=["exchange_period"],
        ),
    ]
    timelines = [
        ProjectTimelineSummary(
            project_id="SYSU-TOURISM-2026F-RIKKYO",
            university="立教大学",
            academic_term="2026秋",
            application_deadline="2026-02-08",
            language_deadline=None,
            allow_late_language=TriState.UNKNOWN,
            exchange_period=None,
            is_historical_batch=TriState.NO,
            risk_level=RiskLevel.HIGH,
            risk_summary="出分晚于网申截止",
        )
    ]

    card, alerts_cnt, proj_cnt = build_feishu_card_payload(
        title=None,
        profile_summary="岭南学院 · 金融学 · 2024级",
        conflicts=conflicts,
        project_timelines=timelines,
        only_high_risk=True,
    )
    assert card["msg_type"] == "interactive"
    assert alerts_cnt == 1
    assert proj_cnt == 1
    assert "立教大学" in card["card"]["elements"][0]["text"]["content"]
    assert "不代表学校官方审核结果" in card["card"]["elements"][2]["elements"][0]["content"]

    captured: dict[str, Any] = {}

    def _fake_post(url: str, card_payload: dict[str, Any]) -> httpx.Response:
        captured["url"] = url
        captured["payload"] = card_payload
        return httpx.Response(200, json={"code": 0, "msg": "success"})

    monkeypatch.setattr(notify_module, "_post_to_feishu", _fake_post)

    with caplog.at_level(logging.DEBUG):
        with TestClient(app) as api_client:
            resp = api_client.post(
                "/api/notify/feishu",
                json={
                    "webhook_url": valid_url,
                    "profile_summary": "岭南学院 · 金融学 · 2024级",
                    "conflicts": [c.model_dump(mode="json") for c in conflicts],
                    "project_timelines": [t.model_dump(mode="json") for t in timelines],
                    "only_high_risk": True,
                },
            )

    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["sent_alerts_count"] == 1
    assert body["sent_projects_count"] == 1
    assert secret_token not in resp.text
    assert secret_token not in caplog.text
    assert captured["url"] == valid_url

    # Also test redirect blocking & error path never leaking webhook URL to logs or response
    monkeypatch.setattr(
        notify_module,
        "_post_to_feishu",
        lambda _u, _p: httpx.Response(302, headers={"location": "http://127.0.0.1/"}),
    )
    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        with TestClient(app) as api_client:
            redir_resp = api_client.post(
                "/api/notify/feishu",
                json={"webhook_url": valid_url, "conflicts": [], "project_timelines": []},
            )
    assert redir_resp.status_code == 200
    assert redir_resp.json()["ok"] is False
    assert "重定向" in redir_resp.json()["message"]
    assert secret_token not in redir_resp.text
    assert secret_token not in caplog.text
