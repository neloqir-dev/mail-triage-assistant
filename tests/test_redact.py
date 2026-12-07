import pytest

from mail_triage.redact import EMAIL_MASK, PHONE_MASK, redact


@pytest.mark.parametrize("text", [
    "連絡先は 090-0000-1122 です",
    "連絡先は 09000001122 です",
    "連絡先は ０９０－００００－１１２２ です",
    "店は 03-0000-1234 です",
    "店は 03(0000)1234 です",
    "フリーダイヤル 0120-000-000",
    "+81 90-0000-1122",
    "+81-3-0000-1234",
])
def test_phone_numbers_are_masked(text):
    out, counts = redact(text)
    assert PHONE_MASK in out
    assert counts["phone"] == 1
    assert not any(ch.isdigit() for ch in out.split(PHONE_MASK)[0][-2:])


@pytest.mark.parametrize("text", [
    "受信日時 2026-12-07 09:12",
    "見積もりより3,000円高い",
    "1月15日の午前",
    "〒123-4567",
    "12/26〜12/29",
    "8時〜18時",
])
def test_dates_and_amounts_are_not_masked(text):
    out, counts = redact(text)
    assert out == text
    assert counts == {"email": 0, "phone": 0}


def test_email_is_masked():
    out, counts = redact("返事は taro.yamada+shop@example.co.jp まで")
    assert out == f"返事は {EMAIL_MASK} まで"
    assert counts["email"] == 1


def test_every_sample_mail_has_no_raw_address_after_redaction():
    import re
    from pathlib import Path
    from mail_triage.mailbox import load_mails

    for m in load_mails(Path(__file__).parents[1] / "sample" / "mails"):
        out, _ = redact(m.sender + "\n" + m.body)
        assert "@" not in out, m.id
        assert not re.search(r"0\d{1,4}-\d{1,4}-\d{3,4}", out), m.id
