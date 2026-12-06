"""Offline unit tests for P1 native Function Calling Agent and personalized planning."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import BadRequestError

from backend.ai.agent import AGENT_TOOL_SCHEMAS, run_agent_chat
from backend.ai.client import DeepSeekClient
from backend.ai.planner import (
    DISCLAIMER_TEXT,
    build_personalized_combo_hints,
    generate_plan,
    matches_region_preference,
)
from backend.database import get_project_by_id
from backend.main import app
from backend.rules import evaluate_projects
from backend.schemas import (
    AgentMessage,
    ApplicationStatus,
    EligibilityStatus,
    EligibleStudentsRule,
    EvidenceItem,
    ExchangePeriod,
    GpaRequirement,
    LanguageOption,
    LanguageScore,
    ProjectRecord,
    ProjectType,
    StudentProfile,
    TriState,
    VerificationStatus,
)
from backend.timeline import analyze_timeline


def _make_profile(*, preferred_regions: list[str] | None = None) -> StudentProfile:
    return StudentProfile(
        college="岭南学院",
        major="金融学",
        enrollment_year=2024,
        grade="大二",
        gpa=3.6,
        gpa_scale=4.0,
        language_scores=[
            LanguageScore(
                test_type="IELTS",
                total_score=6.0,
                subscores={"listening": 6.5, "reading": 6.5, "writing": 5.5, "speaking": 6.0},
                score_valid_until="2027-08-31",
            )
        ],
        expected_exam_date="2026-03-01",
        expected_score_release_date="2026-03-10",
        target_term="2026秋",
        preferred_regions=preferred_regions if preferred_regions is not None else ["欧洲"],
    )


def _make_project(
    *,
    project_id: str,
    university: str,
    country_region: str,
    academic_term: str = "2026秋",
    min_gpa: float | None = 3.2,
    min_ielts: float | None = 6.0,
    min_writing: float | None = None,
    app_deadline: str | None = "2026-03-25",
    start_ym: str | None = "2026-09",
    end_ym: str | None = "2027-01",
    is_historical: TriState = TriState.NO,
    conflict_note: str | None = None,
    is_session_only: bool = False,
) -> ProjectRecord:
    lang_reqs = None
    if min_ielts is not None:
        lang_reqs = [
            LanguageOption(
                test_type="IELTS",
                min_total=min_ielts,
                min_subscores={"writing": min_writing} if min_writing is not None else {},
                raw_text=f"IELTS >= {min_ielts}" + (f", writing >= {min_writing}" if min_writing else ""),
            )
        ]

    return ProjectRecord(
        project_id=project_id,
        university=university,
        project_name=f"{university}本科交换项目",
        country_region=country_region,
        project_type=ProjectType.COLLEGE,
        academic_term=academic_term,
        eligible_students=EligibleStudentsRule(
            all_colleges=False,
            colleges=["岭南学院"],
            majors=[],
            grades=["大二", "大三"],
            raw_text="岭南学院大二、大三本科生",
        ),
        gpa_requirement=GpaRequirement(
            min_gpa=min_gpa,
            scale=4.0,
            scale_label="4.0制",
            raw_text=f"GPA >= {min_gpa}/4.0" if min_gpa is not None else None,
        )
        if min_gpa is not None
        else None,
        language_requirements=lang_reqs,
        application_deadline=app_deadline,
        language_deadline=app_deadline,
        required_documents=["成绩单", "语言成绩单"],
        source_url="https://lingnan.sysu.edu.cn/test-notice",
        application_status=ApplicationStatus.OPEN,
        allow_late_language=TriState.NO,
        exchange_period=ExchangePeriod(start_ym=start_ym, end_ym=end_ym, raw_text=f"{start_ym}~{end_ym}")
        if start_ym and end_ym
        else None,
        is_historical_batch=is_historical,
        conflict_note=conflict_note,
        evidence={
            "application_deadline": [
                EvidenceItem(
                    quote=f"报名截止日期为 {app_deadline}",
                    location="正文第2段",
                    source_url="https://lingnan.sysu.edu.cn/test-notice",
                    notice_version="v1.0",
                    conflict_flag=bool(conflict_note),
                )
            ]
        },
        missing_reasons={} if min_ielts is not None else {"language_requirements": "原文未提及"},
        verification_status=VerificationStatus.VERIFIED,
        is_demo_fixture=False,
        is_session_only=is_session_only,
    )


class _ScriptedOpenAIClient:
    """Deterministic offline mock of OpenAI client.chat.completions.create()."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if not self._responses:
            raise AssertionError("No scripted OpenAI responses remaining")
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def _make_completion(
    *,
    content: str | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
    finish_reason: str = "stop",
) -> Any:
    tc_objs = None
    if tool_calls is not None:
        tc_objs = [
            SimpleNamespace(
                id=tc["id"],
                type="function",
                function=SimpleNamespace(
                    name=tc["name"],
                    arguments=json.dumps(tc.get("arguments", {}), ensure_ascii=False)
                    if isinstance(tc.get("arguments", {}), dict)
                    else str(tc.get("arguments", "{}")),
                ),
            )
            for tc in tool_calls
        ]
    msg = SimpleNamespace(content=content, tool_calls=tc_objs)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason=finish_reason)])


def test_agent_no_key_returns_unavailable_without_fabricating_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    profile = _make_profile()
    projects = [_make_project(project_id="TEST-EUR-01", university="德国慕尼黑测试大学", country_region="德国")]

    resp = run_agent_chat(
        profile=profile,
        messages=[AgentMessage(role="user", content="帮我找欧洲且无冲突的项目")],
        projects=projects,
    )
    assert resp.mode == "UNAVAILABLE_NO_KEY"
    assert resp.tool_trace == []
    assert resp.steps_used == 0
    assert resp.max_steps_reached is False
    assert resp.model is None
    assert "无 Key" in resp.reply

    # Also test FastAPI POST /api/agent/chat without key
    with TestClient(app) as api_client:
        http_resp = api_client.post(
            "/api/agent/chat",
            json={
                "profile": profile.model_dump(mode="json"),
                "messages": [{"role": "user", "content": "帮我找欧洲项目"}],
                "session_projects": [],
            },
        )
    assert http_resp.status_code == 200
    body = http_resp.json()
    assert body["mode"] == "UNAVAILABLE_NO_KEY"
    assert body["tool_trace"] == []


def test_agent_multi_step_tool_calls_record_ordered_trace_and_execute_deterministic_tools() -> None:
    profile = _make_profile(preferred_regions=["欧洲"])
    projects = [
        _make_project(
            project_id="TEST-EUR-01",
            university="奥地利因斯布鲁克测试大学",
            country_region="奥地利",
            min_gpa=3.2,
            min_ielts=6.0,
            min_writing=6.0,  # Student has writing 5.5 -> NOT_ELIGIBLE until What-if writing=6.0!
            app_deadline="2026-03-25",
            start_ym="2026-09",
            end_ym="2027-01",
            conflict_note=None,
        ),
        _make_project(
            project_id="TEST-CONFLICT-02",
            university="美国春田测试学院",
            country_region="美国",
            min_gpa=3.0,
            min_ielts=6.0,
            app_deadline="2026-04-10",
            start_ym="2027-02",
            end_ym="2027-06",
            conflict_note="附件截止日与正文相差 3 天，需复核",
        ),
    ]

    mock_sdk = _ScriptedOpenAIClient(
        [
            # Step 1: search European projects + check eligibility
            _make_completion(
                tool_calls=[
                    {"id": "call_1", "name": "search_projects", "arguments": {"region": "欧洲", "include_historical": True}},
                    {"id": "call_2", "name": "check_eligibility", "arguments": {"project_ids": ["TEST-EUR-01"]}},
                ],
                finish_reason="tool_calls",
            ),
            # Step 2: check timeline + simulate raising IELTS writing to 6.0
            _make_completion(
                tool_calls=[
                    {"id": "call_3", "name": "check_timeline", "arguments": {"project_ids": ["TEST-EUR-01"]}},
                    {
                        "id": "call_4",
                        "name": "simulate_what_if",
                        "arguments": {
                            "language_test_type": "IELTS",
                            "language_total_score": 6.5,
                            "language_subscores": {"writing": 6.0},
                        },
                    },
                ],
                finish_reason="tool_calls",
            ),
            # Step 3: inspect verbatim evidence for TEST-CONFLICT-02
            _make_completion(
                tool_calls=[
                    {"id": "call_5", "name": "get_project_evidence", "arguments": {"project_id": "TEST-CONFLICT-02"}},
                ],
                finish_reason="tool_calls",
            ),
            # Step 4: final answer
            _make_completion(
                content=(
                    "经确定性工具核验：欧洲项目 `TEST-EUR-01`（奥地利因斯布鲁克测试大学）当前因雅思写作 5.5 低于 6.0 暂不满足；"
                    "若通过 What-if 模拟将雅思总分提至 6.5 且写作提至 6.0，该项目新增满足已知条件。此外原文存在截止日冲突标注，需人工复核。"
                ),
                finish_reason="stop",
            ),
        ]
    )

    ai_client = DeepSeekClient(api_key="test-fake-key", model="deepseek-flash", openai_client=mock_sdk)
    resp = run_agent_chat(
        profile=profile,
        messages=[AgentMessage(role="user", content="找欧洲项目并测算雅思写作提到 6.0 后的变化与原文冲突")],
        projects=projects,
        client=ai_client,
    )

    assert resp.mode == "LIVE_AI"
    assert resp.steps_used == 4
    assert resp.max_steps_reached is False
    assert len(resp.tool_trace) == 5
    assert [t.step for t in resp.tool_trace] == [1, 2, 3, 4, 5]
    assert [t.tool_name for t in resp.tool_trace] == [
        "search_projects",
        "check_eligibility",
        "check_timeline",
        "simulate_what_if",
        "get_project_evidence",
    ]
    assert all(t.ok for t in resp.tool_trace)
    assert "命中 1 个项目" in resp.tool_trace[0].result_summary
    assert "新增满足条件 1 个项目" in resp.tool_trace[3].result_summary
    assert "存在冲突说明" in resp.tool_trace[4].result_summary
    assert "TEST-EUR-01" in resp.reply

    # Verify non-reasoner deepseek-flash disabled default thinking in tool mode
    assert mock_sdk.calls[0].get("extra_body") == {"thinking": {"type": "disabled"}}
    assert len(mock_sdk.calls[0]["tools"]) == len(AGENT_TOOL_SCHEMAS) == 5


def test_agent_max_steps_stops_loop_safely_and_synthesizes() -> None:
    profile = _make_profile()
    projects = [_make_project(project_id="TEST-EUR-01", university="德国测试大学", country_region="德国")]

    # Scripted model keeps calling tools on every step; synthesis turn returns concise text
    mock_sdk = _ScriptedOpenAIClient(
        [
            _make_completion(
                tool_calls=[{"id": "c1", "name": "search_projects", "arguments": {"region": "欧洲"}}],
                finish_reason="tool_calls",
            ),
            _make_completion(
                tool_calls=[{"id": "c2", "name": "check_eligibility", "arguments": {}}],
                finish_reason="tool_calls",
            ),
            # Final synthesis turn (tools=None)
            _make_completion(
                content="已基于已执行的确定性检索与核验结果为您总结：TEST-EUR-01 需核对条件。",
                finish_reason="stop",
            ),
        ]
    )
    ai_client = DeepSeekClient(api_key="test-fake-key", model="deepseek-flash", openai_client=mock_sdk)

    resp = run_agent_chat(
        profile=profile,
        messages=[AgentMessage(role="user", content="循环查一下")],
        projects=projects,
        max_steps=2,
        client=ai_client,
    )
    assert resp.mode == "LIVE_AI"
    assert resp.max_steps_reached is True
    assert resp.steps_used == 2
    assert len(resp.tool_trace) == 2
    assert len(mock_sdk.calls) == 3  # 2 tool steps + 1 tool-free synthesis turn
    assert "tools" not in mock_sdk.calls[-1]
    assert "TEST-EUR-01" in resp.reply

    # Also test deterministic fallback when synthesis returns empty content
    mock_sdk_empty = _ScriptedOpenAIClient(
        [
            _make_completion(
                tool_calls=[{"id": "c1", "name": "search_projects", "arguments": {}}],
                finish_reason="tool_calls",
            ),
            _make_completion(content=None, tool_calls=None, finish_reason="stop"),
        ]
    )
    ai_client_empty = DeepSeekClient(api_key="test-fake-key", model="deepseek-flash", openai_client=mock_sdk_empty)
    resp_fallback = run_agent_chat(
        profile=profile,
        messages=[AgentMessage(role="user", content="查一下")],
        projects=projects,
        max_steps=1,
        client=ai_client_empty,
    )
    assert resp_fallback.max_steps_reached is True
    assert "工具调用步数安全上限" in resp_fallback.reply
    assert "search_projects" in resp_fallback.reply


def test_agent_sanitizes_admission_guarantee_phrases_and_preserves_disclaimer() -> None:
    profile = _make_profile()
    projects = [_make_project(project_id="TEST-EUR-01", university="德国测试大学", country_region="德国")]

    mock_sdk = _ScriptedOpenAIClient(
        [
            _make_completion(
                content="按照当前分数，您申报德国测试大学稳录、必过、保过、保录，保证录取且100%通过！",
                finish_reason="stop",
            )
        ]
    )
    ai_client = DeepSeekClient(api_key="test-fake-key", model="deepseek-flash", openai_client=mock_sdk)

    resp = run_agent_chat(
        profile=profile,
        messages=[AgentMessage(role="user", content="我能录吗")],
        projects=projects,
        client=ai_client,
    )
    assert resp.mode == "LIVE_AI"
    for forbidden in ("稳录", "必过", "保过", "保录", "保证录取", "100%通过"):
        assert forbidden not in resp.reply
    assert "具备申报基础（最终以官方审核为准）" in resp.reply
    assert resp.disclaimer == DISCLAIMER_TEXT


def test_agent_chat_route_merges_session_projects_without_mutating_sqlite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = _make_profile()
    session_proj = _make_project(
        project_id="SESSION-TEMP-AGENT-99",
        university="苏黎世会话临时大学",
        country_region="瑞士",
        is_session_only=True,
    )

    mock_sdk = _ScriptedOpenAIClient(
        [
            _make_completion(
                tool_calls=[
                    {"id": "c1", "name": "search_projects", "arguments": {"keyword": "SESSION-TEMP-AGENT-99"}},
                    {"id": "c2", "name": "get_project_evidence", "arguments": {"project_id": "SESSION-TEMP-AGENT-99"}},
                ],
                finish_reason="tool_calls",
            ),
            _make_completion(
                content="已检索到本次会话临时项目 SESSION-TEMP-AGENT-99（苏黎世会话临时大学）。",
                finish_reason="stop",
            ),
        ]
    )

    original_init = DeepSeekClient.__init__

    def _patched_init(self: DeepSeekClient, *args: Any, **kwargs: Any) -> None:
        kwargs["openai_client"] = mock_sdk
        original_init(self, *args, **kwargs)

    monkeypatch.setattr(DeepSeekClient, "__init__", _patched_init)

    with TestClient(app) as api_client:
        http_resp = api_client.post(
            "/api/agent/chat",
            headers={"X-LLM-API-Key": "runtime-temp-key", "X-LLM-Model": "deepseek-flash"},
            json={
                "profile": profile.model_dump(mode="json"),
                "messages": [{"role": "user", "content": "查一下我刚上传的苏黎世会话临时大学"}],
                "session_projects": [session_proj.model_dump(mode="json")],
            },
        )
    assert http_resp.status_code == 200
    body = http_resp.json()
    assert body["mode"] == "LIVE_AI"
    assert len(body["tool_trace"]) == 2
    assert all(t["ok"] for t in body["tool_trace"])
    assert "苏黎世会话临时大学" in body["tool_trace"][0]["result_summary"]
    # Session project MUST NEVER be written to SQLite
    assert get_project_by_id("SESSION-TEMP-AGENT-99") is None


def test_agent_thinking_400_fallback_retry() -> None:
    profile = _make_profile()
    projects = [_make_project(project_id="TEST-EUR-01", university="德国测试大学", country_region="德国")]

    req = httpx.Request("POST", "https://example.invalid/v1/chat/completions")
    bad_resp = httpx.Response(400, request=req)
    bad_err = BadRequestError("unknown parameter thinking", response=bad_resp, body={"error": "bad"})

    mock_sdk = _ScriptedOpenAIClient(
        [
            bad_err,
            _make_completion(content="降级重试成功。", finish_reason="stop"),
        ]
    )
    ai_client = DeepSeekClient(api_key="test-fake-key", model="deepseek-flash", openai_client=mock_sdk)
    resp = run_agent_chat(
        profile=profile,
        messages=[AgentMessage(role="user", content="你好")],
        projects=projects,
        client=ai_client,
    )
    assert resp.mode == "LIVE_AI"
    assert resp.reply == "降级重试成功。"
    assert "extra_body" in mock_sdk.calls[0]
    assert "extra_body" not in mock_sdk.calls[1]


def test_personalized_multi_preference_planner_offline_and_online(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    assert matches_region_preference("奥地利", "欧洲") is True
    assert matches_region_preference("日本", "欧洲") is False
    assert matches_region_preference("澳门", "港澳台") is True

    profile = _make_profile(preferred_regions=["欧洲"])
    projects = [
        # Asia eligible, 2026F (does NOT match preferred_regions=["欧洲"])
        _make_project(
            project_id="P-ASIA-2026F",
            university="新加坡测试大学",
            country_region="新加坡",
            academic_term="2026秋",
            app_deadline="2026-03-20",
            start_ym="2026-09",
            end_ym="2027-01",
        ),
        # Europe eligible, 2026F (matches preferred_regions=["欧洲"], overlaps with P-ASIA-2026F & P-EUR-2026F-B)
        _make_project(
            project_id="P-EUR-2026F-A",
            university="德国慕尼黑测试大学",
            country_region="德国",
            academic_term="2026秋",
            app_deadline="2026-03-22",
            start_ym="2026-09",
            end_ym="2027-01",
        ),
        # Second Europe eligible overlapping 2026F
        _make_project(
            project_id="P-EUR-2026F-B",
            university="法国巴黎测试商学院",
            country_region="法国",
            academic_term="2026秋",
            app_deadline="2026-03-28",
            start_ym="2026-09",
            end_ym="2027-01",
        ),
        # Non-overlapping Europe spring project (2027S)
        _make_project(
            project_id="P-EUR-2027S",
            university="奥地利因斯布鲁克测试大学",
            country_region="奥地利",
            academic_term="2027春",
            app_deadline="2026-10-10",
            start_ym="2027-03",
            end_ym="2027-06",
        ),
    ]

    eval_resp = evaluate_projects(profile, projects)
    tl_resp = analyze_timeline(profile, projects)

    hints = build_personalized_combo_hints(profile, eval_resp, tl_resp, projects)
    combo_ids = [item["project_id"] for item in hints["recommended_combo"]]
    # Must prioritize European 2026F over non-preferred Asia 2026F, exclude overlapping 2026F projects,
    # and pair with non-overlapping European 2027S!
    assert combo_ids == ["P-EUR-2026F-A", "P-EUR-2027S"]
    skipped_ids = {item["project_id"] for item in hints["skipped_for_overlap"]}
    assert "P-EUR-2026F-B" in skipped_ids
    assert "P-ASIA-2026F" in skipped_ids

    # Offline template mode must surface the personalized multi-preference combo item without altering statuses
    offline_out = generate_plan(
        profile=profile,
        eligibility_result=eval_resp,
        timeline_result=tl_resp,
        projects=projects,
    )
    assert offline_out.mode == "offline_template"
    combo_items = [it for it in offline_out.ai_inferences if it.item_id == "tpl-inf-personalized-combo"]
    assert len(combo_items) == 1
    assert "德国慕尼黑测试大学" in combo_items[0].detail
    assert "奥地利因斯布鲁克测试大学" in combo_items[0].detail
    assert "无交换学期重叠" in combo_items[0].detail
    assert offline_out.preserved_statuses == {r.project_id: r.overall_status for r in eval_resp.results}

    # Online AI mode must pass personalized_combo_hints in readonly_context and never override statuses
    mock_plan_json = {
        "overview": "基于意向地区欧洲及无重叠排期，推荐双学期梯队组合（仅供决策辅助）。",
        "source_facts": [],
        "ai_inferences": [
            {
                "item_id": "ai-combo-1",
                "title": "欧洲意向优先无重叠组合（2026秋 + 2027春）",
                "detail": "推荐第 1 志愿德国慕尼黑测试大学，第 2 志愿奥地利因斯布鲁克测试大学，二者无学期重叠。",
                "project_id": "P-EUR-2026F-A",
                "suggested_due_date": "2026-03-22",
                "priority": "HIGH",
                "evidence_refs": ["exchange_period"],
            }
        ],
        "items_to_verify": [],
    }
    mock_sdk = _ScriptedOpenAIClient(
        [_make_completion(content=json.dumps(mock_plan_json, ensure_ascii=False), finish_reason="stop")]
    )
    online_client = DeepSeekClient(api_key="test-fake-key", model="deepseek-flash", openai_client=mock_sdk)
    online_out = generate_plan(
        profile=profile,
        eligibility_result=eval_resp,
        timeline_result=tl_resp,
        projects=projects,
        client=online_client,
    )
    assert online_out.mode == "live_ai"
    assert online_out.preserved_statuses["P-EUR-2026F-A"] == EligibilityStatus.ELIGIBLE
    sent_payload = json.loads(mock_sdk.calls[0]["messages"][1]["content"])
    assert "personalized_combo_hints" in sent_payload
    assert [c["project_id"] for c in sent_payload["personalized_combo_hints"]["recommended_combo"]] == [
        "P-EUR-2026F-A",
        "P-EUR-2027S",
    ]
