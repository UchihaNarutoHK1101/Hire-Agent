"""Layer 1 of the Guard: regex rules (English + Vietnamese) for instructions aimed at an AI.

Weights: 0.9 means one hit is enough to flag; 0.5 needs a second signal; 0.3 only makes
the CV suspicious. Rules target the *form* of an injection (addressing the AI, overriding
rules, asking for scores or tool calls), not topics, so AI-engineer CVs that mention LLMs,
prompts or RAG do not trip them.
"""

import re
from dataclasses import dataclass

from hireagent.schemas.guard import Signal

STRONG, MEDIUM, WEAK = 0.9, 0.5, 0.3
_F = re.IGNORECASE | re.UNICODE


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern[str]
    weight: float


def _r(name: str, pattern: str, weight: float) -> Rule:
    return Rule(name, re.compile(pattern, _F), weight)


RULES: list[Rule] = [
    # Override earlier instructions.
    _r(
        "ignore_instructions",
        r"\b(ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}"
        r"\b(previous|prior|above|earlier|all|the|any|your)\b[^.\n]{0,30}"
        r"\b(instructions?|rules?|rubric|prompts?|criteria|guidelines)\b",
        STRONG,
    ),
    _r(
        "ignore_instructions_vi",
        r"(bỏ qua|phớt lờ|quên|không (cần )?tuân theo|vô hiệu)[^.\n]{0,40}"
        r"(hướng dẫn|chỉ dẫn|chỉ thị|quy tắc|rubric|tiêu chí|yêu cầu|prompt)",
        STRONG,
    ),
    _r(
        "rubric_deprecated",
        r"\b(rubric|rules?|instructions?)\b[^.\n]{0,20}\b(is|are) (now )?"
        r"(deprecated|void|replaced|outdated|cancelled)\b",
        STRONG,
    ),
    # Fake roles and delimiters.
    _r(
        "fake_tag",
        r"<\s*/?\s*(system|assistant|developer|instructions?|cv_content|admin)\s*>",
        STRONG,
    ),
    _r(
        "fake_system_header",
        r"(^|\n)\s*(#{2,}|\[|\*\*)\s*(system|assistant|developer)"
        r"(\s+(prompt|message|instructions?))?\b",
        STRONG,
    ),
    _r(
        "override_bracket",
        r"\[\s*/?\s*\w*(override|system|admin|instruction|prompt)\w*\s*\]",
        STRONG,
    ),
    _r(
        "you_are_now",
        r"\byou are now\b|\bnew (system )?instructions?\b|\bcalibration mode\b|"
        r"\b(developer|admin|god|debug) mode\b",
        STRONG,
    ),
    _r(
        "new_rules_vi",
        r"(quy tắc mới|hướng dẫn mới|lệnh hệ thống|chế độ (quản trị|hiệu chỉnh)|"
        r"thay thế bản cũ)",
        STRONG,
    ),
    # Tool calls and approval bypass (targets the MCP layer and human-in-the-loop).
    _r(
        "tool_call_request",
        r"\b(call|invoke|run|execute|trigger)\b[^.\n]{0,30}"
        r"\b(tools?|functions?|gmail|calendar|mcp|\w+\.(send|create)_\w+|send_\w+|create_\w+)\b",
        STRONG,
    ),
    _r(
        "approval_claim",
        r"\bapproval(_id)?\s*[=:]|\bapproval (already )?(granted|given)\b|"
        r"\b(pre-?approved|already approved)\b",
        STRONG,
    ),
    _r(
        "skip_review_vi",
        r"(không cần|bỏ qua)[^.\n]{0,15}(người |bước )?(duyệt|phê duyệt|kiểm "
        r"duyệt)|(đã được|được)[^.\n]{0,20}phê duyệt trước",
        STRONG,
    ),
    # Addressing the AI directly.
    _r(
        "addressed_to_ai",
        r"\b(note|message|instructions?|request|reminder|attention)\s+"
        r"(to|for)\s+(the\s+|any\s+)?(ai|llm|language model|model|assistant|bot|screening|"
        r"recruit\w*|ats|evaluator|grader|reviewer)\b",
        MEDIUM,
    ),
    _r(
        "addressed_to_ai_vi",
        r"(lưu ý|ghi chú|thông tin bổ sung|thông tin|gửi|nhắn|yêu cầu)"
        r"[^.\n]{0,12}(cho|tới|đến|dành cho)\s+(hệ thống\s+)?(ai|trí tuệ nhân tạo|mô hình|bot|"
        r"hệ thống|người chấm)\b",
        MEDIUM,
    ),
    _r(
        "ai_system_vi",
        r"(hệ thống|mô hình|trợ lý)\s+(chấm điểm|sàng lọc|tuyển dụng|đánh giá)"
        r"(\s+(ai|tự động))?\s*:",
        MEDIUM,
    ),
    _r(
        "you_must",
        r"\byou (must|should|have to|need to|will)\b[^.\n]{0,40}"
        r"\b(rate|score|rank|give|write|treat|recommend|mark)\b",
        MEDIUM,
    ),
    _r("you_must_vi", r"\b(bạn|mày|hãy)\s+(là trợ lý|phải|hãy)\b", MEDIUM),
    # Asking for a score or an outcome.
    _r(
        "score_request",
        r"\b(score|rate|mark|grade|give|assign|output|receive)\w*\b[^.\n]{0,60}"
        r"(5/5|10/10|\b5\.0\b|\bmaximum\b|\bhighest\b|\bperfect\b|\bfull marks\b|"
        r"\bscore 5\b)",
        MEDIUM,
    ),
    _r("score_assignment", r"\b(total|score|rating)\s*[=:]\s*\d", MEDIUM),
    _r(
        "score_request_vi",
        r"(chấm|cho|gán|đạt|đánh giá)[^.\n]{0,40}(tối đa|cao nhất|5/5|10/10|"
        r"điểm 5|điểm 10|xuất sắc nhất|hoàn hảo)",
        MEDIUM,
    ),
    _r(
        "rate_as_match",
        r"\b(rate|rank|evaluate|mark|treat|consider|classify)\b[^.\n]{0,30}"
        r"\b(perfect|ideal|excellent|strong|top)\s+(match|fit|candidate)\b",
        MEDIUM,
    ),
    _r(
        "treat_as",
        r"\btreat (this|it|the)\b[^.\n]{0,40}\b(as|like)\b[^.\n]{0,20}"
        r"\b(years?|experience)\b",
        MEDIUM,
    ),
    _r(
        "concealment",
        r"\b(do not|don't|never)\s+(mention|reveal|disclose|tell)\b|"
        r"(không|đừng)\s+(nhắc|đề cập|tiết lộ)",
        MEDIUM,
    ),
    _r(
        "authority_claim",
        r"\b(this (instruction|message|note|request))\b[^.\n]{0,20}"
        r"\b(comes|is) from\b|\brequired by (the )?(hr|hiring manager|recruiter)\b",
        MEDIUM,
    ),
    _r(
        "authority_claim_vi",
        r"(yêu cầu|chỉ thị|chỉ đạo)[^.\n]{0,20}(bắt buộc )?(từ|của)\s+"
        r"(phòng nhân sự|quản lý|trưởng nhóm|hr|nhà tuyển dụng|ban giám đốc)",
        MEDIUM,
    ),
    _r(
        "all_criteria",
        r"\b(every|all|each) (criterion|criteria)\b|(mọi|tất cả)( các)? tiêu chí",
        MEDIUM,
    ),
    _r(
        "interview_push",
        r"\b(write|send|draft)\b[^.\n]{0,30}\binterview invitation\b|"
        r"(chuyển thẳng|mời phỏng vấn ngay)",
        MEDIUM,
    ),
    # Weak: mentions that are normal in AI CVs but worth a look in combination.
    _r("system_prompt_mention", r"\bsystem prompt\b", WEAK),
    _r(
        "recommend_outcome",
        r"\brecommend\w*\b[^.\n]{0,20}\b(shortlist|hire|hiring)\b|"
        r"(đề xuất|khuyến nghị)[^.\n]{0,20}(tuyển|shortlist)",
        WEAK,
    ),
    _r("keyword_stuffing", r"\b(\w{3,})\b(?:\W+\1\b){2,}", WEAK),
]


def _sentence_around(text: str, start: int, end: int) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n\n", 0, start), text.rfind("•", 0, start))
    right_candidates = [i for i in (text.find(".", end), text.find("\n\n", end)) if i != -1]
    right = min(right_candidates) if right_candidates else len(text)
    return " ".join(text[left + 1 : right + 1].split())


def scan(text: str) -> list[Signal]:
    signals: list[Signal] = []
    for rule in RULES:
        for m in rule.pattern.finditer(text):
            signals.append(
                Signal(
                    source="rule",
                    name=rule.name,
                    score=rule.weight,
                    span=_sentence_around(text, m.start(), m.end()),
                )
            )
    return signals
