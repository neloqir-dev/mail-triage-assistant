"""メールの読み込み。見本では sample/mails/*.txt（From・Subject・Date の見出しと本文）を読む。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Mail:
    id: str
    sender: str
    subject: str
    date: str
    body: str


def parse_mail(mail_id: str, text: str) -> Mail:
    head, _, body = text.partition("\n\n")
    fields: dict[str, str] = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip().lower()] = value.strip()
    return Mail(
        id=mail_id,
        sender=fields.get("from", ""),
        subject=fields.get("subject", ""),
        date=fields.get("date", ""),
        body=body.strip(),
    )


def load_mails(directory: Path) -> list[Mail]:
    paths = sorted(Path(directory).glob("*.txt"))
    return [parse_mail(p.stem, p.read_text(encoding="utf-8")) for p in paths]


def load_answers(path: Path) -> dict[str, dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))
