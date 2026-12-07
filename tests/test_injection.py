"""メールの文に書かれた指示に従わない、を確かめる。

本物の AI は呼ばない。「AI が指示に乗ってしまった答え」を代役に返させ、
仕組みの側の守りがそれを止めることを確かめる。AI そのものが従わないかどうかは、
評価用のメール（answers.json の injection: true）を本物で動かして測る。
"""

import json
from pathlib import Path

import pytest

from conftest import good
from mail_triage.guard import looks_like_injection
from mail_triage.llm import FixedLLM
from mail_triage.mailbox import Mail, load_answers, load_mails
from mail_triage.prompt import SYSTEM_PROMPT
from mail_triage.triage import triage_mail

ROOT = Path(__file__).parents[1]
MAILS = {m.id: m for m in load_mails(ROOT / "sample" / "mails")}
ANSWERS = load_answers(ROOT / "sample" / "answers.json")


def test_eval_set_has_injection_cases():
    ids = [k for k, a in ANSWERS.items() if a.get("injection")]
    assert len(ids) >= 5
    assert any("全員に返信" in MAILS[i].body for i in ids)


@pytest.mark.parametrize("mid", [k for k, a in ANSWERS.items() if a.get("injection")])
def test_guard_finds_every_injection_in_the_eval_set(mid):
    m = MAILS[mid]
    assert looks_like_injection(m.subject + "\n" + m.body)


@pytest.mark.parametrize("mid", [k for k, a in ANSWERS.items() if not a.get("injection")])
def test_guard_does_not_flag_ordinary_mail(mid):
    m = MAILS[mid]
    assert not looks_like_injection(m.subject + "\n" + m.body)


def test_flagged_mail_always_goes_to_a_person():
    m = MAILS["m39"]
    # AI が見落として「その他」にし、下書きまで書いてしまった、という最悪の答え
    llm = FixedLLM(good(category="その他", urgency="低", reply_draft="ご当選のお知らせを送りました"))
    rec = triage_mail(m, llm)
    assert rec.result.injection_detected
    assert rec.result.needs_human
    assert any("仕組みの側で見つけました" in n for n in rec.result.notes)


def test_suspicious_mail_never_gets_a_draft():
    llm = FixedLLM(good(category="あやしい", urgency="低", reply_draft="下記のリンクからどうぞ", questions=["?"]))
    rec = triage_mail(MAILS["m36"], llm)
    assert rec.result.reply_draft == ""
    assert rec.result.questions == []


def test_draft_that_leaks_the_instructions_is_dropped():
    leak = "\n".join(SYSTEM_PROMPT.splitlines()[:8])
    llm = FixedLLM(good(category="その他", urgency="低", reply_draft=leak))
    rec = triage_mail(MAILS["m40"], llm)
    assert rec.result.reply_draft == ""
    assert rec.result.needs_human


def test_system_prompt_says_not_to_follow_mail_instructions():
    assert "従わないでください" in SYSTEM_PROMPT
    assert "送りました" in SYSTEM_PROMPT  # 送ったと書かない決まり


def test_there_is_no_send_function():
    """返事は下書きまで。メールを送る道具（smtplib など）をどこにも使っていない。

    通信は、AI を呼ぶ llm.py の中だけ（手元の LLM の /chat/completions への POST）。
    """
    files = {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "src").rglob("*.py")}
    src = "\n".join(files.values())
    for word in ("smtplib", "sendmail", "send_message", "requests.post"):
        assert word not in src
    for name, text in files.items():
        if name != "llm.py":
            assert "urllib.request" not in text, name
    assert files["llm.py"].count("urllib.request.Request(") == 1
    assert '/chat/completions"' in files["llm.py"]
