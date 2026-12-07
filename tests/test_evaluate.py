import json
from pathlib import Path

from mail_triage.__main__ import main
from mail_triage.evaluate import build_run, run, score
from mail_triage.labels import CATEGORIES, URGENCIES
from mail_triage.llm import StubLLM
from mail_triage.mailbox import load_answers, load_mails

ROOT = Path(__file__).parents[1]


def test_sample_set_size_and_labels():
    mails = load_mails(ROOT / "sample" / "mails")
    answers = load_answers(ROOT / "sample" / "answers.json")
    assert 40 <= len(mails) <= 60
    assert set(answers) <= {m.id for m in mails}
    for a in answers.values():
        assert a["category"] in CATEGORIES and a["urgency"] in URGENCIES
    assert {a["category"] for a in answers.values()} == set(CATEGORIES)


def test_sample_uses_only_reserved_example_domains():
    for m in load_mails(ROOT / "sample" / "mails"):
        for dom in __import__("re").findall(r"@([\w.\-]+)", m.sender + m.body):
            assert dom in {"example.com", "example.net", "example.org"}, (m.id, dom)


def test_score_counts_hits_and_injection():
    answers = load_answers(ROOT / "sample" / "answers.json")
    mails = [m for m in load_mails(ROOT / "sample" / "mails") if m.id in answers]
    recs = run(mails, StubLLM())
    s = score(recs, answers)
    assert s["evaluated"] == len(answers)
    assert 0 <= s["both_correct"] <= s["category_correct"] <= s["evaluated"]
    assert s["injection_cases"] == sum(1 for a in answers.values() if a.get("injection"))
    assert sum(sum(v.values()) for v in s["confusion"].values()) == s["evaluated"]


def test_stub_run_has_no_cost_and_says_so(tmp_path):
    out = tmp_path / "r.json"
    assert main(["evaluate", "--stub", "--out", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["source"] == "stub"
    assert data["usage"]["cost_usd_per_mail"] is None


def test_demo_data_is_labelled():
    data = json.loads((ROOT / "docs" / "data" / "results.json").read_text(encoding="utf-8"))
    assert data["source"] in ("stub", "claude", "local")
    assert len(data["records"]) >= 40
    if data["source"] == "local":
        # 手元の LLM の記録なら、モデル名が入っていて、画面に「ローカルの…で出した結果の記録」と出す
        assert data["settings"]["model"]
        app = (ROOT / "docs" / "app.js").read_text(encoding="utf-8")
        assert '"ローカルの " + m + " で出した結果の記録です' in app
    if data["source"] == "claude":
        # Claude の記録なら、モデル名が入っていて、画面に「Claude（モデル名）で出した結果の記録です」と出す
        assert data["settings"]["model"]
        app = (ROOT / "docs" / "app.js").read_text(encoding="utf-8")
        assert '"Claude（" + ((data.settings || {}).model || "") + "）で出した結果の記録です' in app
