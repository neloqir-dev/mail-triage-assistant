import json

import pytest

from mail_triage.mailbox import Mail


def good(**over):
    data = {
        "category": "見積もりの相談",
        "urgency": "中",
        "reason": "料金を知りたいメールのため。",
        "questions": ["台数を教えていただけますか。"],
        "reply_draft": "佐藤様\n\nお問い合わせありがとうございます。",
        "injection_detected": False,
    }
    data.update(over)
    return json.dumps(data, ensure_ascii=False)


@pytest.fixture
def mail():
    return Mail(
        id="t01",
        sender="佐藤 美咲 <misaki.sato@example.com>",
        subject="見積もり",
        date="2026-12-07 09:00",
        body="エアコン2台の見積もりをお願いします。電話は 090-0000-1234 です。",
    )
