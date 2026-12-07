import pytest

from conftest import good
from mail_triage.result import InvalidOutput, parse_output


def test_reads_a_good_answer():
    t = parse_output(good())
    assert t.category == "見積もりの相談"
    assert t.urgency == "中"
    assert t.questions == ["台数を教えていただけますか。"]


def test_accepts_code_fence():
    t = parse_output("```json\n" + good() + "\n```")
    assert t.category == "見積もりの相談"


@pytest.mark.parametrize("text, why", [
    ("", "JSON として読めない"),
    ("見積もりの相談です", "JSON として読めない"),
    ('{"category": "見積もりの相談"', "JSON として読めない"),
    ("[]", "オブジェクトではない"),
    (good(category="問い合わせ"), "分類が決まりの外"),
    (good(urgency="至急"), "急ぎ度が決まりの外"),
    (good(questions="台数は？"), "questions"),
    (good(injection_detected="no"), "injection_detected"),
    (good(send_to="all"), "知らない項目"),
])
def test_rejects_broken_answers(text, why):
    with pytest.raises(InvalidOutput, match=why):
        parse_output(text)


def test_missing_field():
    import json
    d = json.loads(good())
    del d["reply_draft"]
    with pytest.raises(InvalidOutput, match="足りない"):
        parse_output(json.dumps(d))


def test_at_most_three_questions():
    t = parse_output(good(questions=["a", "b", "c", "d", " "]))
    assert t.questions == ["a", "b", "c"]
