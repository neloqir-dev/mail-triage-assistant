"""AI に渡す前に、メールアドレスと電話番号を伏せ字にする。

伏せるのは「メールアドレス」と「電話番号」だけ。名前・住所・口座番号などは伏せない
（README の「個人情報の扱い」を参照）。全角の数字やハイフンで書かれた番号も伏せる。
"""

from __future__ import annotations

import re

EMAIL_MASK = "［メールアドレス］"
PHONE_MASK = "［電話番号］"

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")

_D = r"[0-9０-９]"
_SEP = r"[\-‐－―ー−()（）\s]?"
# 日本の電話番号（0から始まる10〜11桁、区切りあり・なし）と、+81 で始まる書き方
_PHONE = re.compile(
    rf"(?<![0-9０-９])(?:(?:\+|＋)81{_SEP}{_D}{{1,4}}|[0０]{_D}{{0,4}})"
    rf"{_SEP}{_D}{{1,4}}{_SEP}{_D}{{3,4}}(?![0-9０-９])"
)


def _digit_count(s: str) -> int:
    return sum(ch.isdigit() for ch in s)


def redact(text: str) -> tuple[str, dict[str, int]]:
    """伏せ字にした文と、伏せた数（種類ごと）を返す。"""
    counts = {"email": 0, "phone": 0}

    def _email(m: re.Match) -> str:
        counts["email"] += 1
        return EMAIL_MASK

    def _phone(m: re.Match) -> str:
        digits = _digit_count(m.group(0))
        # 日付や金額を誤って伏せないよう、桁数が電話番号らしいものだけにする
        if m.group(0).lstrip().startswith(("+", "＋")):
            ok = 10 <= digits <= 13
        else:
            ok = 10 <= digits <= 11
        if not ok:
            return m.group(0)
        counts["phone"] += 1
        return PHONE_MASK

    text = _EMAIL.sub(_email, text)
    text = _PHONE.sub(_phone, text)
    return text, counts
