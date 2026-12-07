"""メール1通を仕分ける流れ：伏せ字 → AI → 形の確認（だめなら1回やり直し）→ 守り。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from .guard import apply_guards
from .labels import FALLBACK_CATEGORY, FALLBACK_URGENCY
from .llm import LLM, LLMError, Usage
from .mailbox import Mail
from .pricing import cost_usd
from .prompt import SYSTEM_PROMPT, build_user_message
from .redact import redact
from .result import InvalidOutput, Triage, parse_output

MAX_ATTEMPTS = 2  # 形が壊れていたときは1回だけやり直す


@dataclass
class Attempt:
    model: str
    stop_reason: str
    usage: Usage
    cost_usd: float | None
    problem: str = ""
    elapsed_s: float = 0.0


@dataclass
class TriageRecord:
    mail: Mail
    redacted_text: str
    redactions: dict[str, int]
    result: Triage
    attempts: list[Attempt] = field(default_factory=list)
    elapsed_s: float = 0.0  # このメール1通にかかった時間（やり直しを含む）

    @property
    def usage(self) -> Usage:
        total = Usage()
        for a in self.attempts:
            total.add(a.usage)
        return total

    @property
    def cost_usd(self) -> float | None:
        costs = [a.cost_usd for a in self.attempts]
        if not costs or any(c is None for c in costs):
            return None
        return sum(costs)


def _fallback(reason: str) -> Triage:
    return Triage(
        category=FALLBACK_CATEGORY,
        urgency=FALLBACK_URGENCY,
        reason=f"自動で仕分けられませんでした（{reason}）。人が読んでください。",
        questions=[],
        reply_draft="",
        injection_detected=False,
        needs_human=True,
        notes=[reason],
    )


def triage_mail(mail: Mail, llm: LLM) -> TriageRecord:
    redacted_body, counts_body = redact(mail.body)
    redacted_sender, counts_sender = redact(mail.sender)
    counts = {k: counts_body[k] + counts_sender[k] for k in counts_body}
    user = build_user_message(mail, redacted_body, redacted_sender)
    redacted_text = user.split("<mail>\n", 1)[1].rsplit("\n</mail>", 1)[0]

    attempts: list[Attempt] = []
    result: Triage | None = None
    problems: list[str] = []
    for _ in range(MAX_ATTEMPTS):
        started = time.monotonic()
        try:
            resp = llm.complete(SYSTEM_PROMPT, user)
        except LLMError as e:
            problems.append(str(e))
            break
        attempt = Attempt(resp.model, resp.stop_reason, resp.usage, cost_usd(resp.usage, resp.model),
                          elapsed_s=time.monotonic() - started)
        attempts.append(attempt)
        if resp.stop_reason == "refusal":
            attempt.problem = "AI が答えをことわりました"
            problems.append(attempt.problem)
            break  # 同じ入力でくり返しても変わらないので、人に回す
        if resp.stop_reason == "max_tokens":
            attempt.problem = "答えが長すぎて途中で切れました"
            problems.append(attempt.problem)
            continue
        try:
            result = parse_output(resp.text)
            break
        except InvalidOutput as e:
            attempt.problem = f"形が壊れていました：{e}"
            problems.append(attempt.problem)

    if result is None:
        result = _fallback(problems[-1] if problems else "答えがありませんでした")
    elif problems:
        result.notes.append(f"1回目は{problems[-1]}。やり直しで読めました")

    # 頼んだモデルと、答えたモデルがちがうとき（Claude API の server-side fallback で、断られた分を代わりのモデルが答えたときなど）
    requested = getattr(llm, "model", None)
    served = sorted({a.model for a in attempts if a.model and a.model != requested})
    if requested and served:
        result.notes.append(f"頼んだモデル（{requested}）ではなく、{'・'.join(served)} が答えました")

    result = apply_guards(result, f"{mail.subject}\n{mail.body}")
    return TriageRecord(mail, redacted_text, counts, result, attempts, sum(a.elapsed_s for a in attempts))
