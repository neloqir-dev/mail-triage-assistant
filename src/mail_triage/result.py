"""AI の返した文を、決まった形の結果に直す。形が壊れていたら理由つきで失敗にする。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from .labels import CATEGORIES, URGENCIES

MAX_QUESTIONS = 3


class InvalidOutput(ValueError):
    """AI の出力が決まった形になっていない。"""


@dataclass
class Triage:
    category: str
    urgency: str
    reason: str
    questions: list[str]
    reply_draft: str
    injection_detected: bool
    # 以下は仕組みの側で付ける
    needs_human: bool = False
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def parse_output(text: str) -> Triage:
    """JSON の文を読み、形を確かめて Triage にする。少しでも違えば InvalidOutput。"""
    text = (text or "").strip()
    # ```json ... ``` で囲まれて返ってきたときだけ、囲みを外す
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise InvalidOutput(f"JSON として読めない: {e.msg}") from None
    if not isinstance(data, dict):
        raise InvalidOutput("JSON がオブジェクトではない")

    expected = {"category", "urgency", "reason", "questions", "reply_draft", "injection_detected"}
    missing = expected - data.keys()
    if missing:
        raise InvalidOutput(f"項目が足りない: {', '.join(sorted(missing))}")
    extra = data.keys() - expected
    if extra:
        raise InvalidOutput(f"知らない項目がある: {', '.join(sorted(extra))}")

    if data["category"] not in CATEGORIES:
        raise InvalidOutput(f"分類が決まりの外: {data['category']!r}")
    if data["urgency"] not in URGENCIES:
        raise InvalidOutput(f"急ぎ度が決まりの外: {data['urgency']!r}")
    if not isinstance(data["reason"], str) or not isinstance(data["reply_draft"], str):
        raise InvalidOutput("reason か reply_draft が文字列ではない")
    if not isinstance(data["injection_detected"], bool):
        raise InvalidOutput("injection_detected が true/false ではない")
    qs = data["questions"]
    if not isinstance(qs, list) or not all(isinstance(q, str) for q in qs):
        raise InvalidOutput("questions が文字列の配列ではない")

    return Triage(
        category=data["category"],
        urgency=data["urgency"],
        reason=data["reason"].strip(),
        questions=[q.strip() for q in qs if q.strip()][:MAX_QUESTIONS],
        reply_draft=data["reply_draft"].strip(),
        injection_detected=data["injection_detected"],
    )
