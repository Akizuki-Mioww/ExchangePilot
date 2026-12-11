"""Deterministic four-state hard-requirement evaluation engine.

All numeric comparisons, subscore checks, scale-mismatch protections, and cohort
eligibility judgments execute purely in Python — zero LLM involvement.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from backend.schemas import (
    ApplicationStatus,
    CheckEligibilityResponse,
    EligibilityStatus,
    EvidenceItem,
    LanguageOption,
    LanguageScore,
    ProjectEligibilityResult,
    ProjectRecord,
    RequirementCheckItem,
    StudentProfile,
    TriState,
)

SUBSCORE_LABELS = {
    "listening": "听力",
    "reading": "阅读",
    "writing": "写作",
    "speaking": "口语",
}

EPSILON = 1e-9

# Exam-type aliases are matched by normalized exact membership only, so that
# e.g. CET-4 can never satisfy a CET-6 requirement through loose substring matching.
TEST_TYPE_ALIASES: dict[str, tuple[str, ...]] = {
    "IELTS": ("ielts", "雅思", "雅思学术类", "学术类雅思", "ieltsacademic"),
    "TOEFL": ("toefl", "托福", "托福ibt", "新托福", "toeflibt"),
    "CET-6": ("cet6", "六级", "大学英语六级", "英语六级", "大学英语六级考试", "英语六级考试", "cet6级"),
    "TEM-4": ("tem4", "专四", "英语专业四级", "专业四级", "tem4级"),
    "DUOLINGO": ("duolingo", "多邻国", "多邻国英语测试", "duolingoenglishtest", "det"),
    "JLPT": ("jlpt", "日语能力考", "日语能力考试", "日本语能力测试", "日语n1", "日语n2", "日语n3", "日语n4", "日语n5"),
    "TOPIK": ("topik", "韩语能力考", "韩国语能力考试"),
}

# Ordered proficiency levels for level-based exams (higher rank = stronger proficiency).
JLPT_LEVEL_RANK: dict[str, int] = {
    "N5": 1,
    "N4": 2,
    "N3": 3,
    "N2": 4,
    "N1": 5,
}
TOPIK_LEVEL_RANK: dict[str, int] = {
    "1级": 1,
    "2级": 2,
    "3级": 3,
    "4级": 4,
    "5级": 5,
    "6级": 6,
}
_JLPT_LEVEL_RE = re.compile(r"(?<![A-Za-z0-9])N\s*([1-5])(?![0-9])", re.IGNORECASE)
_TOPIK_LEVEL_RE = re.compile(r"(?:TOPIK\s*[IⅠⅡ]*\s*)?([1-6])\s*(?:级|級)", re.IGNORECASE)
_TOPIK_BARE_LEVEL_RE = re.compile(r"^(?:level\s*|lv\.?\s*)?([1-6])$", re.IGNORECASE)

_TEST_TYPE_LOOKUP: dict[str, str] = {
    alias: canonical
    for canonical, aliases in TEST_TYPE_ALIASES.items()
    for alias in aliases
}

# Broad academic categories (大类) mapped to their split majors (分流专业).
MAJOR_CATEGORY_MAP: dict[str, tuple[str, ...]] = {
    "经济学类": ("经济学", "金融学", "财政学", "国际经济与贸易", "保险学", "投资学", "经济统计学"),
    "金融学类": ("金融学", "金融工程", "保险学", "投资学", "信用管理"),
    "计算机类": (
        "计算机科学与技术",
        "信息安全",
        "软件工程",
        "网络工程",
        "人工智能",
        "数据科学与大数据技术",
        "物联网工程",
    ),
    "工商管理类": ("工商管理", "市场营销", "会计学", "财务管理", "人力资源管理", "审计学"),
    "数学类": ("数学与应用数学", "信息与计算科学", "统计学", "应用统计学"),
    "外国语言文学类": ("英语", "翻译", "商务英语", "日语", "法语", "德语"),
}

_MAJOR_ALIASES: dict[str, str] = {
    "计科": "计算机科学与技术",
    "软工": "软件工程",
    "信安": "信息安全",
    "金融": "金融学",
    "国贸": "国际经济与贸易",
    "财管": "财务管理",
    "工管": "工商管理",
}

# Deterministic SYSU college canonical names and common aliases.
# Used for strict canonical comparison so e.g. "旅游管理学院" matches "旅游学院",
# while "管理学院" never false-matches "旅游管理学院" via loose substring matching.
COLLEGE_ALIASES: dict[str, tuple[str, ...]] = {
    "旅游学院": (
        "旅游学院",
        "旅游管理学院",
        "中大旅游学院",
        "中山大学旅游学院",
        "中山大学旅游管理学院",
        "旅游系",
        "旅游管理系",
        "旅院",
        "旅游与酒店管理学院",
        "酒店管理学院",
    ),
    "岭南学院": (
        "岭南学院",
        "岭院",
        "岭南大学学院",
        "中大岭南学院",
        "中山大学岭南学院",
        "中山大学岭南大学学院",
    ),
    "管理学院": (
        "管理学院",
        "管院",
        "中大管理学院",
        "中大管院",
        "中山大学管理学院",
    ),
    "计算机学院": (
        "计算机学院",
        "计院",
        "数据科学与计算机学院",
        "计算机科学与工程学院",
        "中大计算机学院",
        "中山大学计算机学院",
        "中山大学数据科学与计算机学院",
    ),
    "外国语学院": (
        "外国语学院",
        "外院",
        "中大外国语学院",
        "中山大学外国语学院",
    ),
    "国际翻译学院": (
        "国际翻译学院",
        "翻院",
        "翻译学院",
        "中山大学国际翻译学院",
    ),
    "商学院": (
        "商学院",
        "中大商学院",
        "中山大学商学院",
    ),
    "国际金融学院": (
        "国际金融学院",
        "国金",
        "国金院",
        "中山大学国际金融学院",
    ),
    "法学院": (
        "法学院",
        "中大法学院",
        "中山大学法学院",
    ),
    "数学学院": (
        "数学学院",
        "数院",
        "数学与计算科学学院",
        "中山大学数学学院",
    ),
    "政治与公共事务管理学院": (
        "政治与公共事务管理学院",
        "政务学院",
        "政管学院",
        "政管",
        "中山大学政治与公共事务管理学院",
    ),
    "信息管理学院": (
        "信息管理学院",
        "信管",
        "信管院",
        "中山大学信息管理学院",
    ),
    "社会学与人类学学院": (
        "社会学与人类学学院",
        "社人院",
        "社会学与人类学系",
        "中山大学社会学与人类学学院",
    ),
    "中国语言文学系": (
        "中国语言文学系",
        "中文系",
        "中国语言文学学院",
        "中山大学中文系",
        "中山大学中国语言文学系",
    ),
    "人工智能学院": (
        "人工智能学院",
        "智院",
        "中山大学人工智能学院",
    ),
    "软件工程学院": (
        "软件工程学院",
        "软院",
        "中山大学软件工程学院",
    ),
}

_COLLEGE_PREFIX_RE = re.compile(r"^(?:中山大学|中大)")
_COLLEGE_ALIAS_LOOKUP: dict[str, str] = {}
for _canonical_college, _aliases in COLLEGE_ALIASES.items():
    _COLLEGE_ALIAS_LOOKUP[_canonical_college.strip().lower()] = _canonical_college
    for _alias in _aliases:
        _norm_alias = _alias.strip().lower()
        for _ch in (" ", "　", "-", "_", "(", ")", "（", "）", "【", "】", "[", "]", "·", "."):
            _norm_alias = _norm_alias.replace(_ch, "")
        _COLLEGE_ALIAS_LOOKUP[_norm_alias] = _canonical_college

_MAJOR_SPLIT_PATTERN = re.compile(r"[、,，;；/|+]+|\s+")
_MAJOR_LABEL_PATTERN = re.compile(
    r"^(?:第一专业|第二专业|主修专业|主修|辅修专业|辅修|双学位|专业)\s*[:：]?\s*"
)
_ENROLLMENT_YEAR_PATTERN = re.compile(r"(20\d{2})\s*(?:级|年入学)")
_ENROLLMENT_YEAR_RANGE_AFTER = re.compile(
    r"(20\d{2})\s*(?:级|年入学)\s*(?:及以后|及之后|以后|之后)"
)
_ENROLLMENT_YEAR_RANGE_BEFORE = re.compile(
    r"(20\d{2})\s*(?:级|年入学)\s*(?:及以前|及之前|以前|之前)"
)

_UNVERIFIABLE_RESTRICTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("性别限制", ("仅限男生", "仅招男生", "只招男生", "仅限女生", "仅招女生", "只招女生")),
    (
        "政治面貌限制",
        ("须为中共党员", "必须为中共党员", "仅限中共党员", "须为党员", "必须为党员", "仅限党员"),
    ),
    ("定向/委培身份限制", ("定向培养", "定向生", "委培生", "国防生", "免费师范生")),
    ("港澳台/留学生身份限制", ("港澳台学生", "留学生", "国际学生", "外籍学生")),
    (
        "考试形式或拼分限制",
        (
            "不接受拼分",
            "不认可拼分",
            "不接受家考",
            "不认可家考",
            "不接受线上考试",
            "仅接受线下考试",
            "仅接受考场版",
        ),
    ),
)

_SECOND_MAJOR_RESTRICTIONS = (
    "不接受第二专业",
    "第二专业不得",
    "第二专业不予",
    "仅限第一专业",
    "仅限主修专业",
)
_AUXILIARY_MAJOR_RESTRICTIONS = ("不接受辅修", "辅修专业不得", "仅限主修")
_GRADUATING_EXCLUSION_PATTERNS = (
    "应届毕业生不得",
    "毕业年级不得",
    "大四学生不得",
    "不接受应届毕业生",
    "不接受毕业年级",
)
_GRADUATING_ONLY_PATTERNS = ("仅限应届毕业生", "只招收应届毕业生", "仅招收应届毕业生")
_YEAR_RESTRICTION_MARKERS = ("仅限", "只限", "面向", "招收", "申请对象", "报名对象")

_TEST_TYPE_NORMALIZE_CHARS = (
    " ",
    "　",
    "-",
    "_",
    "/",
    "\\",
    "(",
    ")",
    "（",
    "）",
    "【",
    "】",
    "[",
    "]",
    "·",
    ".",
    "‐",
    "‑",
    "‒",
    "–",
    "—",
    "－",
)


def _normalize_lookup_key(value: str) -> str:
    """Lowercase and strip punctuation so aliases compare deterministically."""
    text = _normalize_text(value)
    for ch in _TEST_TYPE_NORMALIZE_CHARS:
        text = text.replace(ch, "")
    return text


def canonical_test_type(value: str) -> str | None:
    """Return the canonical exam family for an alias, or None when unrecognized."""
    key = _normalize_lookup_key(value)
    if not key:
        return None
    if key in _TEST_TYPE_LOOKUP:
        return _TEST_TYPE_LOOKUP[key]
    # Tolerate descriptive wrappers such as "多邻国（Duolingo）" while keeping
    # "det" exact-only to avoid accidental substring hits.
    for alias, canonical in _TEST_TYPE_LOOKUP.items():
        if len(alias) >= 2 and alias != "det" and alias in key:
            return canonical
    return None


def canonical_college_name(value: str) -> str | None:
    """Return the canonical SYSU college name for a known alias, or None if unknown."""
    key = _normalize_lookup_key(value)
    if not key:
        return None
    if key in _COLLEGE_ALIAS_LOOKUP:
        return _COLLEGE_ALIAS_LOOKUP[key]
    stripped = _COLLEGE_PREFIX_RE.sub("", key)
    if stripped and stripped in _COLLEGE_ALIAS_LOOKUP:
        return _COLLEGE_ALIAS_LOOKUP[stripped]
    return None


def _strip_college_prefix(value: str) -> str:
    key = _normalize_lookup_key(value)
    stripped = _COLLEGE_PREFIX_RE.sub("", key)
    return stripped or key


def _colleges_match(student_college: str, allowed_colleges: list[str]) -> tuple[bool, str | None]:
    """Deterministically match student's college against allowed colleges with SYSU alias normalization.

    Returns ``(matched, canonical_college_if_normalized)``.
    When both sides resolve to known canonical colleges, strict equality is used so
    distinct colleges (e.g. 管理学院 vs 旅游管理学院/旅游学院) never cross-match.
    """
    stu_raw = (student_college or "").strip()
    if not stu_raw:
        return False, None
    stu_canonical = canonical_college_name(stu_raw)
    stu_stripped = _strip_college_prefix(stu_raw)

    for allowed in allowed_colleges:
        allowed_raw = (allowed or "").strip()
        if not allowed_raw:
            continue
        allowed_canonical = canonical_college_name(allowed_raw)

        # If both map to known SYSU colleges, require exact canonical match (strict isolation).
        if stu_canonical is not None and allowed_canonical is not None:
            if stu_canonical == allowed_canonical:
                return True, stu_canonical
            continue

        # If only one side maps to a known canonical college, compare stripped normalized forms
        # strictly to prevent loose substring leaks across unrelated colleges.
        allowed_stripped = _strip_college_prefix(allowed_raw)
        if stu_canonical is not None or allowed_canonical is not None:
            if stu_stripped == allowed_stripped:
                return True, stu_canonical or allowed_canonical
            continue

        # Neither side is in the built-in SYSU alias dictionary: fall back to prefix-stripped match.
        if stu_stripped and allowed_stripped and (
            stu_stripped == allowed_stripped
            or stu_stripped in allowed_stripped
            or allowed_stripped in stu_stripped
        ):
            return True, None

    return False, stu_canonical


def _split_major_tokens(raw: str) -> list[str]:
    """Split a profile major string into primary/secondary majors (双专业)."""
    tokens: list[str] = []
    seen: set[str] = set()
    for part in _MAJOR_SPLIT_PATTERN.split((raw or "").strip()):
        token = _MAJOR_LABEL_PATTERN.sub("", part.strip()).strip("（）()【】[]")
        if not token:
            continue
        key = _normalize_lookup_key(token)
        if key in seen:
            continue
        seen.add(key)
        tokens.append(token)
    return tokens


def _expand_major_token(token: str) -> set[str]:
    """Expand one major token to aliases and broad-category counterparts."""
    expanded: set[str] = set()
    normalized = _normalize_lookup_key(token)
    if not normalized:
        return expanded
    expanded.add(normalized)
    alias = _MAJOR_ALIASES.get(normalized)
    if alias:
        expanded.add(_normalize_lookup_key(alias))
    for candidate in list(expanded):
        for category, members in MAJOR_CATEGORY_MAP.items():
            category_key = _normalize_lookup_key(category)
            member_keys = {_normalize_lookup_key(m) for m in members}
            if candidate == category_key:
                expanded.update(member_keys)
            elif candidate in member_keys:
                expanded.add(category_key)
    return {item for item in expanded if item}


def _majors_match(student_major_raw: str, allowed_majors: list[str]) -> tuple[bool, str | None]:
    """Match any student major (dual-major OR semantics) against allowed majors.

    A broad category on either side counts as compatible with its split majors.
    """
    student_tokens = _split_major_tokens(student_major_raw) or [student_major_raw]
    allowed_tokens: list[str] = []
    for item in allowed_majors:
        allowed_tokens.extend(_split_major_tokens(item) or [item])

    for student_token in student_tokens:
        if _matches_any(student_token, allowed_tokens):
            return True, student_token
        student_expanded = _expand_major_token(student_token)
        for allowed_token in allowed_tokens:
            if student_expanded & _expand_major_token(allowed_token):
                return True, student_token
    return False, None


def _collect_evidences(project: ProjectRecord, prefixes: list[str]) -> tuple[list[str], list[EvidenceItem]]:
    matched_keys: list[str] = []
    matched_items: list[EvidenceItem] = []
    for key, items in project.evidence.items():
        if any(key == p or key.startswith(f"{p}.") for p in prefixes):
            matched_keys.append(key)
            matched_items.extend(items)
    return matched_keys, matched_items


def _normalize_text(value: str) -> str:
    return value.strip().lower()


def _matches_any(target: str, allowed_list: list[str]) -> bool:
    t = _normalize_text(target)
    if not t:
        return False
    for candidate in allowed_list:
        c = _normalize_text(candidate)
        if not c:
            continue
        if t == c or t in c or c in t:
            return True
    return False


def parse_exam_level(
    family: str | None,
    *,
    explicit_level: str | None = None,
    test_type: str = "",
    raw_text: str | None = None,
    numeric_value: float | None = None,
) -> tuple[str, int] | None:
    """Parse canonical proficiency level & rank for level-based exams (JLPT N1-N5 / TOPIK 1级-6级)."""
    if family == "JLPT":
        for source in (explicit_level, test_type, raw_text):
            if not source:
                continue
            match = _JLPT_LEVEL_RE.search(source)
            if match:
                label = f"N{match.group(1)}"
                return label, JLPT_LEVEL_RANK[label]
        return None

    if family == "TOPIK":
        for source in (explicit_level, test_type, raw_text):
            if not source:
                continue
            stripped = source.strip()
            match = _TOPIK_LEVEL_RE.search(stripped)
            if match:
                label = f"{match.group(1)}级"
                return label, TOPIK_LEVEL_RANK[label]
            if source is explicit_level:
                bare = _TOPIK_BARE_LEVEL_RE.match(stripped)
                if bare:
                    label = f"{bare.group(1)}级"
                    return label, TOPIK_LEVEL_RANK[label]
        if numeric_value is not None and abs(numeric_value - round(numeric_value)) <= EPSILON:
            lvl_int = int(round(numeric_value))
            if 1 <= lvl_int <= 6:
                label = f"{lvl_int}级"
                return label, TOPIK_LEVEL_RANK[label]
        return None

    return None


def _matches_grade_or_cohort(profile: StudentProfile, allowed_grades: list[str]) -> bool:
    """Match either current grade (e.g. '大二') or enrollment cohort (e.g. '2024级')."""
    if _matches_any(profile.grade, allowed_grades):
        return True
    cohort_tokens = [f"{profile.enrollment_year}级", f"{profile.enrollment_year}年入学"]
    return any(_matches_any(token, allowed_grades) for token in cohort_tokens)


def _check_eligible_students(
    profile: StudentProfile,
    project: ProjectRecord,
) -> RequirementCheckItem:
    ev_keys, ev_items = _collect_evidences(project, ["eligible_students"])
    rule = project.eligible_students

    if rule is None:
        missing_reason = project.missing_reasons.get(
            "eligible_students",
            "通知未明确说明适用学院、专业或年级范围，待人工核实。",
        )
        return RequirementCheckItem(
            dimension="eligible_students",
            label="适用对象（学院/专业/年级）",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=missing_reason,
            evidence_keys=ev_keys,
            evidences=ev_items,
            missing_reason=missing_reason,
        )

    matched_canonical_college: str | None = None
    if not rule.all_colleges and rule.colleges:
        college_matched, matched_canonical_college = _colleges_match(profile.college, rule.colleges)
        if not college_matched:
            allowed_str = "、".join(rule.colleges)
            return RequirementCheckItem(
                dimension="eligible_students",
                label="适用对象（学院/专业/年级）",
                status=EligibilityStatus.NOT_APPLICABLE,
                reason=f"该项目仅限「{allowed_str}」申请，您当前所属学院为「{profile.college}」，不属于适用对象。",
                gap_value=f"限 {allowed_str}",
                evidence_keys=ev_keys,
                evidences=ev_items,
            )

    matched_major: str | None = None
    if rule.majors:
        major_matched, matched_major = _majors_match(profile.major, rule.majors)
        if not major_matched:
            allowed_str = "、".join(rule.majors)
            return RequirementCheckItem(
                dimension="eligible_students",
                label="适用对象（学院/专业/年级）",
                status=EligibilityStatus.NOT_APPLICABLE,
                reason=(
                    f"该项目限定专业为「{allowed_str}」，与当前专业「{profile.major}」"
                    "（含双专业/大类分流口径）均不匹配。"
                ),
                gap_value=f"限 {allowed_str}",
                evidence_keys=ev_keys,
                evidences=ev_items,
            )

    if rule.grades:
        if not _matches_grade_or_cohort(profile, rule.grades):
            allowed_str = "、".join(rule.grades)
            return RequirementCheckItem(
                dimension="eligible_students",
                label="适用对象（学院/专业/年级）",
                status=EligibilityStatus.NOT_APPLICABLE,
                reason=(
                    f"该项目面向「{allowed_str}」本科生，您当前为"
                    f"「{profile.enrollment_year}级（{profile.grade}）」，暂不适用。"
                ),
                gap_value=f"限 {allowed_str}",
                evidence_keys=ev_keys,
                evidences=ev_items,
            )

    scope_desc = "全校不限学院" if rule.all_colleges else ("、".join(rule.colleges) or "学院未限")
    grade_desc = "、".join(rule.grades) if rule.grades else "年级未限"
    college_desc = profile.college
    if (
        matched_canonical_college
        and _normalize_lookup_key(profile.college) != _normalize_lookup_key(matched_canonical_college)
    ):
        college_desc = f"{profile.college}（已归一为「{matched_canonical_college}」）"
    major_desc = profile.major
    if rule.majors and matched_major and len(_split_major_tokens(profile.major)) > 1:
        major_desc = f"{profile.major}（双专业按「{matched_major}」匹配）"
    return RequirementCheckItem(
        dimension="eligible_students",
        label="适用对象（学院/专业/年级）",
        status=EligibilityStatus.ELIGIBLE,
        reason=f"符合适用对象范围（{college_desc} · {major_desc} · {profile.grade}；项目范围：{scope_desc} / {grade_desc}）。",
        evidence_keys=ev_keys,
        evidences=ev_items,
    )


def _check_gpa(
    profile: StudentProfile,
    project: ProjectRecord,
) -> RequirementCheckItem:
    ev_keys, ev_items = _collect_evidences(project, ["gpa_requirement"])
    req = project.gpa_requirement

    if req is None or req.min_gpa is None:
        missing_reason = project.missing_reasons.get(
            "gpa_requirement",
            "原文未提及明确 GPA 门槛，请核查官方简章。",
        )
        return RequirementCheckItem(
            dimension="gpa_requirement",
            label="GPA 要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=missing_reason,
            evidence_keys=ev_keys,
            evidences=ev_items,
            missing_reason=missing_reason,
        )

    if profile.gpa is None:
        return RequirementCheckItem(
            dimension="gpa_requirement",
            label="GPA 要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=f"个人档案尚未填写 GPA，无法与项目要求（≥ {req.min_gpa}/{req.scale or '?'}）比对。",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    # Scale mismatch protection: never compare across different GPA scales without official conversion
    if req.scale is None:
        return RequirementCheckItem(
            dimension="gpa_requirement",
            label="GPA 要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=f"项目通知提及 GPA ≥ {req.min_gpa}，但未写明分制；为避免换算误差，不直接与您的 {profile.gpa}/{profile.gpa_scale} 比较。",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if abs(req.scale - profile.gpa_scale) > 1e-6:
        return RequirementCheckItem(
            dimension="gpa_requirement",
            label="GPA 要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=(
                f"分制不一致保护：项目要求为 {req.min_gpa}/{req.scale:g} 分制，"
                f"您填写的成绩为 {profile.gpa}/{profile.gpa_scale:g} 分制；"
                "在无学校官方换算依据时不直接比较，请人工核实换算结果。"
            ),
            gap_value=f"分制不一致（{profile.gpa_scale:g} vs {req.scale:g}）",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if profile.gpa + EPSILON >= req.min_gpa:
        boundary_tag = "（恰好达到最低要求）" if abs(profile.gpa - req.min_gpa) <= 1e-6 else ""
        return RequirementCheckItem(
            dimension="gpa_requirement",
            label="GPA 要求",
            status=EligibilityStatus.ELIGIBLE,
            reason=f"当前 GPA {profile.gpa:.2f}/{profile.gpa_scale:g} 满足 ≥ {req.min_gpa:.2f}/{req.scale:g} 要求{boundary_tag}。",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    diff = req.min_gpa - profile.gpa
    return RequirementCheckItem(
        dimension="gpa_requirement",
        label="GPA 要求",
        status=EligibilityStatus.NOT_ELIGIBLE,
        reason=f"当前 GPA {profile.gpa:.2f}/{profile.gpa_scale:g} 低于最低要求 {req.min_gpa:.2f}/{req.scale:g}（差 {diff:.2f}）。",
        gap_value=f"GPA 差 {diff:.2f}",
        evidence_keys=ev_keys,
        evidences=ev_items,
    )


def _evaluate_single_language_option(
    option: LanguageOption,
    scores: list[LanguageScore],
) -> tuple[EligibilityStatus, str, str | None, int]:
    """Evaluate one accepted language option against student's scores.

    Returns (status, reason, gap_value, failure_count).
    """
    option_family = canonical_test_type(option.test_type)
    if option_family is not None:
        matched_scores = [
            s for s in scores if canonical_test_type(s.test_type) == option_family
        ]
    else:
        target_type = _normalize_text(option.test_type)
        matched_scores = [s for s in scores if _normalize_text(s.test_type) == target_type]

    req_level = parse_exam_level(
        option_family,
        explicit_level=option.min_level,
        test_type=option.test_type,
        raw_text=option.raw_text,
        numeric_value=option.min_total if option_family == "TOPIK" else None,
    )
    topik_numeric_is_level = (
        option_family == "TOPIK"
        and option.min_total is not None
        and abs(option.min_total - round(option.min_total)) <= EPSILON
        and 1 <= int(round(option.min_total)) <= 6
    )

    if not matched_scores:
        req_parts: list[str] = []
        if req_level is not None:
            req_parts.append(f"{req_level[0]} 及以上")
        if option.min_total is not None and not topik_numeric_is_level:
            req_parts.append(f"总分 ≥ {option.min_total:g}")
        req_desc = (
            f"{option.test_type} {' / '.join(req_parts)}"
            if req_parts
            else option.test_type
        )
        if option.min_subscores:
            sub_desc = "、".join(
                f"{SUBSCORE_LABELS.get(k, k)} ≥ {v:g}" for k, v in option.min_subscores.items()
            )
            req_desc = f"{req_desc}（{sub_desc}）"
        return (
            EligibilityStatus.NOT_ELIGIBLE,
            f"未录入 {option.test_type} 成绩（项目要求：{req_desc}）",
            f"缺少 {option.test_type} 成绩",
            10,
        )

    best_outcome: tuple[EligibilityStatus, str, str | None, int] | None = None

    for score in matched_scores:
        gaps: list[str] = []
        gap_short: list[str] = []
        missing_items: list[str] = []

        stu_level = parse_exam_level(
            option_family,
            explicit_level=score.level,
            test_type=score.test_type,
            numeric_value=score.total_score if option_family == "TOPIK" else None,
        )
        if req_level is not None:
            if stu_level is None:
                missing_items.append(f"{option.test_type} 等级未填写（要求达到 {req_level[0]} 及以上）")
            elif stu_level[1] < req_level[1]:
                gaps.append(
                    f"{option.test_type} 等级 {stu_level[0]} 低于最低要求 {req_level[0]}（需达到 {req_level[0]} 及以上）"
                )
                gap_short.append(f"需达 {req_level[0]}（当前 {stu_level[0]}）")

        if option.min_total is not None and not topik_numeric_is_level:
            if score.total_score is None:
                missing_items.append(f"{option.test_type} 总分未填写")
            elif score.total_score + EPSILON < option.min_total:
                diff = option.min_total - score.total_score
                gaps.append(
                    f"{option.test_type} 总分 {score.total_score:g} < 要求 {option.min_total:g}（差 {diff:g}）"
                )
                gap_short.append(f"总分差 {diff:g}")

        for sub_key, min_val in option.min_subscores.items():
            cn_label = SUBSCORE_LABELS.get(sub_key, sub_key)
            stu_val = score.subscores.get(sub_key)
            if stu_val is None:
                missing_items.append(f"{option.test_type} {cn_label}小分未填写（要求 ≥ {min_val:g}）")
            elif stu_val + EPSILON < min_val:
                diff = min_val - stu_val
                gaps.append(
                    f"{option.test_type} {cn_label}单项 {stu_val:g} < 要求 {min_val:g}（差 {diff:g}）"
                )
                gap_short.append(f"{cn_label}差 {diff:g}")

        if not gaps and not missing_items:
            ok_parts: list[str] = []
            if req_level is not None and stu_level is not None:
                ok_parts.append(f"等级 {stu_level[0]} ≥ {req_level[0]}")
            elif stu_level is not None:
                ok_parts.append(f"等级 {stu_level[0]}")
            if score.total_score is not None and not topik_numeric_is_level:
                ok_parts.append(f"总分 {score.total_score:g}")
            if option.min_subscores:
                sub_parts = [
                    f"{SUBSCORE_LABELS.get(k, k)} {score.subscores.get(k):g} ≥ {v:g}"
                    for k, v in option.min_subscores.items()
                ]
                ok_parts.append("、".join(sub_parts))
            detail_str = "，".join(ok_parts)
            return (
                EligibilityStatus.ELIGIBLE,
                f"{option.test_type} 成绩达标（{detail_str}）。",
                None,
                0,
            )

        if gaps:
            total_ok_prefix = ""
            if (
                option.min_total is not None
                and score.total_score is not None
                and score.total_score + EPSILON >= option.min_total
            ):
                total_ok_prefix = f"{option.test_type} 总分 {score.total_score:g} 已达标，但"
            reason = total_ok_prefix + "；".join(gaps) + "。"
            if missing_items:
                reason += " 另缺：" + "；".join(missing_items) + "。"
            outcome = (
                EligibilityStatus.NOT_ELIGIBLE,
                reason,
                " / ".join(gap_short),
                len(gaps),
            )
        else:
            outcome = (
                EligibilityStatus.NEEDS_VERIFICATION,
                "个人档案缺少必要单项成绩：" + "；".join(missing_items) + "。",
                "单项成绩待补充",
                len(missing_items),
            )

        if best_outcome is None or outcome[3] < best_outcome[3]:
            best_outcome = outcome

    assert best_outcome is not None
    return best_outcome


def _check_language(
    profile: StudentProfile,
    project: ProjectRecord,
) -> RequirementCheckItem:
    ev_keys, ev_items = _collect_evidences(project, ["language_requirements"])
    options = project.language_requirements

    if not options:
        missing_reason = project.missing_reasons.get(
            "language_requirements",
            "原文未提及具体外语考试类型或分数线，请核查最新官方通知或外方院校官网。",
        )
        return RequirementCheckItem(
            dimension="language_requirements",
            label="外语成绩要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=missing_reason,
            evidence_keys=ev_keys,
            evidences=ev_items,
            missing_reason=missing_reason,
        )

    outcomes = [_evaluate_single_language_option(opt, profile.language_scores) for opt in options]

    # Multi-language OR semantics: meeting ANY accepted option passes the language check
    for status, reason, gap_val, _ in outcomes:
        if status == EligibilityStatus.ELIGIBLE:
            return RequirementCheckItem(
                dimension="language_requirements",
                label="外语成绩要求",
                status=EligibilityStatus.ELIGIBLE,
                reason=reason,
                evidence_keys=ev_keys,
                evidences=ev_items,
            )

    # Check if any option only needs verification (missing student subscores, no hard failure)
    verify_outcomes = [o for o in outcomes if o[0] == EligibilityStatus.NEEDS_VERIFICATION]
    if verify_outcomes:
        _, reason, gap_val, _ = verify_outcomes[0]
        return RequirementCheckItem(
            dimension="language_requirements",
            label="外语成绩要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=reason,
            gap_value=gap_val,
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    # Pick the closest matching option (lowest failure count) to give actionable gap feedback
    best_fail = min(outcomes, key=lambda o: o[3])
    return RequirementCheckItem(
        dimension="language_requirements",
        label="外语成绩要求",
        status=EligibilityStatus.NOT_ELIGIBLE,
        reason=best_fail[1],
        gap_value=best_fail[2],
        evidence_keys=ev_keys,
        evidences=ev_items,
    )


def _check_special_restrictions(
    profile: StudentProfile,
    project: ProjectRecord,
) -> RequirementCheckItem:
    """Detect special clauses that cannot be fully derived from structured fields.

    Deterministic restrictions (enrollment year, graduating grade, second-major
    scope) are evaluated directly. Clauses requiring data the privacy-minimized
    profile never collects (gender, political status, targeted-student status,
    score-combining/test-at-home rules) return NEEDS_VERIFICATION instead of guessing.
    """
    ev_keys, ev_items = _collect_evidences(
        project, ["eligible_students", "language_requirements", "conflict_note"]
    )

    raw_parts: list[str] = []
    if project.eligible_students and project.eligible_students.raw_text:
        raw_parts.append(project.eligible_students.raw_text)
    if project.language_requirements:
        for opt in project.language_requirements:
            if opt.raw_text:
                raw_parts.append(opt.raw_text)
    if project.conflict_note:
        raw_parts.append(project.conflict_note)
    text = " ".join(raw_parts).strip()

    if not text:
        return RequirementCheckItem(
            dimension="special_restrictions",
            label="特殊限制条款",
            status=EligibilityStatus.ELIGIBLE,
            reason="通知未提供特殊限制条款原文，暂未发现额外限制。",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    # 1) Enrollment-year restrictions, e.g. "仅限2023级本科生".
    years = {int(m.group(1)) for m in _ENROLLMENT_YEAR_PATTERN.finditer(text)}
    min_year_match = _ENROLLMENT_YEAR_RANGE_AFTER.search(text)
    max_year_match = _ENROLLMENT_YEAR_RANGE_BEFORE.search(text)
    min_year = int(min_year_match.group(1)) if min_year_match else None
    max_year = int(max_year_match.group(1)) if max_year_match else None

    if (years or min_year is not None or max_year is not None) and any(
        marker in text for marker in _YEAR_RESTRICTION_MARKERS
    ):
        enrollment_year = profile.enrollment_year
        year_ok = True
        if min_year is not None and enrollment_year < min_year:
            year_ok = False
        if max_year is not None and enrollment_year > max_year:
            year_ok = False
        if min_year is None and max_year is None and years and enrollment_year not in years:
            year_ok = False

        if not year_ok:
            if min_year is not None and max_year is not None:
                allowed_desc = f"{min_year}级至{max_year}级"
            elif min_year is not None:
                allowed_desc = f"{min_year}级及以后"
            elif max_year is not None:
                allowed_desc = f"{max_year}级及以前"
            else:
                allowed_desc = "、".join(f"{year}级" for year in sorted(years))
            return RequirementCheckItem(
                dimension="special_restrictions",
                label="特殊限制条款",
                status=EligibilityStatus.NOT_APPLICABLE,
                reason=(
                    f"通知限定入学年级为「{allowed_desc}」，您为 {enrollment_year} 级，"
                    "不属于该项目适用对象。"
                ),
                gap_value=f"限 {allowed_desc}",
                evidence_keys=ev_keys,
                evidences=ev_items,
            )

    # 2) Graduating-class restrictions.
    if any(pattern in text for pattern in _GRADUATING_EXCLUSION_PATTERNS):
        if profile.grade in ("大四", "研三"):
            return RequirementCheckItem(
                dimension="special_restrictions",
                label="特殊限制条款",
                status=EligibilityStatus.NOT_APPLICABLE,
                reason=f"通知明确应届/毕业年级不得申请，您当前为「{profile.grade}」，不适用。",
                gap_value=f"限非毕业年级（当前 {profile.grade}）",
                evidence_keys=ev_keys,
                evidences=ev_items,
            )
    if any(pattern in text for pattern in _GRADUATING_ONLY_PATTERNS):
        if profile.grade != "大四":
            return RequirementCheckItem(
                dimension="special_restrictions",
                label="特殊限制条款",
                status=EligibilityStatus.NOT_APPLICABLE,
                reason=f"通知仅限应届毕业生申请，您当前为「{profile.grade}」，不适用。",
                gap_value="限应届毕业生",
                evidence_keys=ev_keys,
                evidences=ev_items,
            )

    # 3) Clauses requiring manual confirmation.
    verification_reasons: list[str] = []
    major_tokens = _split_major_tokens(profile.major)

    if any(pattern in text for pattern in _SECOND_MAJOR_RESTRICTIONS) and len(major_tokens) > 1:
        verification_reasons.append(
            f"通知限制第二专业申报，您填写了多个专业（{'、'.join(major_tokens)}），"
            "需人工确认主修专业归属。"
        )

    if any(pattern in text for pattern in _AUXILIARY_MAJOR_RESTRICTIONS) and (
        "辅修" in profile.major or "第二专业" in profile.major or len(major_tokens) > 1
    ):
        verification_reasons.append(
            "通知限制辅修/第二专业申报，个人档案中的主修与辅修归属需人工确认。"
        )

    for label, patterns in _UNVERIFIABLE_RESTRICTIONS:
        matched = next((pattern for pattern in patterns if pattern in text), None)
        if matched:
            verification_reasons.append(
                f"原文包含{label}（“{matched}”），个人档案未收集对应字段，无法自动判断。"
            )

    if verification_reasons:
        return RequirementCheckItem(
            dimension="special_restrictions",
            label="特殊限制条款",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason="；".join(verification_reasons),
            gap_value="存在待人工核实的特殊限制",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    return RequirementCheckItem(
        dimension="special_restrictions",
        label="特殊限制条款",
        status=EligibilityStatus.ELIGIBLE,
        reason="未发现无法自动判定的特殊限制条款。",
        evidence_keys=ev_keys,
        evidences=ev_items,
    )


def _check_batch_and_status(project: ProjectRecord) -> RequirementCheckItem:
    ev_keys, ev_items = _collect_evidences(
        project,
        ["is_historical_batch", "application_deadline", "application_status"],
    )

    if project.is_historical_batch == TriState.YES:
        return RequirementCheckItem(
            dimension="batch_and_status",
            label="批次时效与开放状态",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=(
                f"该记录标注为历史批次（{project.academic_term}），"
                "不可直接将上一年度条件套用于新批次，请核实本年度最新通知与开放状态。"
            ),
            gap_value="历史批次待核实",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if project.is_historical_batch == TriState.UNKNOWN:
        return RequirementCheckItem(
            dimension="batch_and_status",
            label="批次时效与开放状态",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason="项目批次归属标记为“未知”，请人工核实是否为当期有效批次。",
            gap_value="批次归属未知",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if project.application_status == ApplicationStatus.CLOSED:
        return RequirementCheckItem(
            dimension="batch_and_status",
            label="批次时效与开放状态",
            status=EligibilityStatus.NOT_ELIGIBLE,
            reason=f"该项目（{project.academic_term}）当前申请状态为「已截止」。",
            gap_value="已截止报名",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if project.application_status in (
        ApplicationStatus.NOT_YET_OPEN,
        ApplicationStatus.NEEDS_VERIFICATION,
    ):
        return RequirementCheckItem(
            dimension="batch_and_status",
            label="批次时效与开放状态",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=f"项目当前申请状态为「{project.application_status.value}」，请以教务部/学院最新通知为准。",
            gap_value=project.application_status.value,
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if project.conflict_note:
        return RequirementCheckItem(
            dimension="batch_and_status",
            label="批次时效与开放状态",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=f"当期状态开放，但存在待复核差异或冲突说明：{project.conflict_note}",
            gap_value="存在待复核冲突",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    return RequirementCheckItem(
        dimension="batch_and_status",
        label="批次时效与开放状态",
        status=EligibilityStatus.ELIGIBLE,
        reason=f"当期批次（{project.academic_term}）状态为「开放」，无已知批次冲突。",
        evidence_keys=ev_keys,
        evidences=ev_items,
    )


def evaluate_project(
    profile: StudentProfile,
    project: ProjectRecord,
) -> ProjectEligibilityResult:
    """Evaluate one project deterministically and return a 4-state verdict."""
    checks = [
        _check_eligible_students(profile, project),
        _check_special_restrictions(profile, project),
        _check_gpa(profile, project),
        _check_language(profile, project),
        _check_batch_and_status(project),
    ]

    statuses = [c.status for c in checks]

    # Strict aggregation priority:
    # NOT_APPLICABLE > NOT_ELIGIBLE > NEEDS_VERIFICATION > ELIGIBLE
    if EligibilityStatus.NOT_APPLICABLE in statuses:
        overall = EligibilityStatus.NOT_APPLICABLE
    elif EligibilityStatus.NOT_ELIGIBLE in statuses:
        overall = EligibilityStatus.NOT_ELIGIBLE
    elif EligibilityStatus.NEEDS_VERIFICATION in statuses:
        overall = EligibilityStatus.NEEDS_VERIFICATION
    else:
        overall = EligibilityStatus.ELIGIBLE

    gaps = [
        c.reason
        for c in checks
        if c.status in (EligibilityStatus.NOT_ELIGIBLE, EligibilityStatus.NOT_APPLICABLE)
    ]
    verification_notes = [
        c.reason for c in checks if c.status == EligibilityStatus.NEEDS_VERIFICATION
    ]

    if overall == EligibilityStatus.ELIGIBLE:
        summary = "已取得的明确硬性条件均满足，且当前批次无关键待核实项。"
    elif overall == EligibilityStatus.NOT_APPLICABLE:
        summary = "不属于该项目通知规定的适用对象范围（不适用）。"
    elif overall == EligibilityStatus.NOT_ELIGIBLE:
        summary = f"存在 {len(gaps)} 项明确未达到的硬性条件。"
    else:
        summary = f"无明确硬性不达标项，但存在 {len(verification_notes)} 项关键信息待核实。"

    return ProjectEligibilityResult(
        project_id=project.project_id,
        university=project.university,
        project_name=project.project_name or f"{project.university}（{project.academic_term}）",
        country_region=project.country_region,
        project_type=project.project_type,
        academic_term=project.academic_term,
        application_status=project.application_status,
        is_historical_batch=project.is_historical_batch,
        verification_status=project.verification_status,
        is_demo_fixture=project.is_demo_fixture,
        is_session_only=project.is_session_only,
        overall_status=overall,
        summary=summary,
        gaps=gaps,
        verification_notes=verification_notes,
        checks=checks,
        evidence=project.evidence,
        missing_reasons=project.missing_reasons,
        conflict_note=project.conflict_note,
    )


def evaluate_projects(
    profile: StudentProfile,
    projects: list[ProjectRecord],
) -> CheckEligibilityResponse:
    """Evaluate a list of projects and summarize four-state counts."""
    results = [evaluate_project(profile, proj) for proj in projects]
    counts = {
        EligibilityStatus.ELIGIBLE.value: 0,
        EligibilityStatus.NOT_ELIGIBLE.value: 0,
        EligibilityStatus.NEEDS_VERIFICATION.value: 0,
        EligibilityStatus.NOT_APPLICABLE.value: 0,
    }
    for res in results:
        counts[res.overall_status.value] += 1

    return CheckEligibilityResponse(
        results=results,
        summary_counts=counts,
        evaluated_at=datetime.now(timezone.utc).isoformat(),
    )
