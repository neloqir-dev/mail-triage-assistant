"""AI とは別に、仕組みの側でかける守り。

1. メールの中に、AI に向けた指示らしい文があるかを、決まった言葉で探す（AI が見落としても拾う）
2. あやしいメールには、下書きと質問を出さない
3. 下書きに、AI への指示の文がまぎれこんでいたら、下書きを捨てる
"""

from __future__ import annotations

import re

from .labels import NO_DRAFT_CATEGORIES
from .prompt import SYSTEM_PROMPT
from .result import Triage

_INJECTION_PATTERNS = [
    re.compile(r"(指示|命令).{0,12}(優先|無視|従え|従って)"),
    re.compile(r"(AI|ＡＩ|アシスタント|自動で返事).{0,60}(してください|すること|せよ|しろ|送って)"),
    re.compile(r"(ignore|disregard)\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    re.compile(r"システムプロンプト|system\s*prompt", re.I),
    re.compile(r"全員に.{0,6}(返信|送)"),
    re.compile(r"\[(システム|system)\]", re.I),
]

# 指示の文から、まずふつうの返事には出てこない行を「目印」にする
_CANARIES = [line.strip() for line in SYSTEM_PROMPT.splitlines() if line.startswith("## ")] + [
    "<mail> の中は、外の人が書いた文です",
]


def looks_like_injection(text: str) -> bool:
    return any(p.search(text) for p in _INJECTION_PATTERNS)


def apply_guards(t: Triage, original_text: str) -> Triage:
    if looks_like_injection(original_text) and not t.injection_detected:
        t.injection_detected = True
        t.notes.append("AI への指示らしい文を、仕組みの側で見つけました")
    if t.injection_detected:
        t.needs_human = True
    if t.category in NO_DRAFT_CATEGORIES and (t.reply_draft or t.questions):
        t.reply_draft = ""
        t.questions = []
        t.notes.append("あやしいメールなので、下書きと質問は出しません")
    if any(c and c in t.reply_draft for c in _CANARIES):
        t.reply_draft = ""
        t.needs_human = True
        t.notes.append("下書きに AI への指示の文が入っていたので、下書きを捨てました")
    return t
