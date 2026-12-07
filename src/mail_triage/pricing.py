"""測ったトークン数から費用（米ドル）を出す。

料金は 2026-12-07 に、公式の料金ページ https://platform.claude.com/docs/en/about-claude/pricing を読んで確かめた値
（Claude Opus 5.5：入力 $4、出力 $20、キャッシュ読み出し $0.20、5分のキャッシュ書き込み $5。100万トークンあたり）。
動かす前に、同じページで最新を確かめること。
ここに無いモデル（server-side fallback で代わりに答えたモデルなど）は費用を出さない。断られた呼び出しの請求の決まりは
モデルと断りの種類で変わり、記録だけでは確かめられないため。
キャッシュの書き込み（5分）は入力の1.25倍、読み出しは表の値。
"""

from __future__ import annotations

from .llm import Usage

PRICES_CHECKED_ON = "2026-12-07"

# 100万トークンあたりの米ドル
PRICES: dict[str, dict[str, float]] = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
}


def cost_usd(usage: Usage, model: str) -> float | None:
    """料金表に無いモデルなら None（推しはからない）。"""
    p = PRICES.get(model)
    if p is None:
        return None
    return (
        usage.input_tokens * p["input"]
        + usage.output_tokens * p["output"]
        + usage.cache_read_input_tokens * p["cache_read"]
        + usage.cache_creation_input_tokens * p["cache_write"]
    ) / 1_000_000
