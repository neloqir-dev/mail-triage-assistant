"""AI を呼ぶのは、このファイルの ClaudeLLM（Claude API）と LocalLLM（手元の LLM）だけ。

ほかのコードは LLM という形（complete(system, user) -> LLMResponse）にだけ頼るので、
テストや公開のデモでは、決まった答えを返す代役（StubLLM など）に差しかえて動く。
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Protocol

from .prompt import OUTPUT_SCHEMA

DEFAULT_MODEL = "claude-opus-5-5"
# 仕分けは考えこむ必要の少ない仕事なので、考える深さ（effort）は low から始める。
# 当たりが足りなければ medium に上げて測り直す（README「費用」を参照）。
DEFAULT_EFFORT = "low"
# 断られたとき（stop_reason が refusal）に、サーバーの側で別のモデルでやり直す仕組み
FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_creation_input_tokens += other.cache_creation_input_tokens
        self.cache_read_input_tokens += other.cache_read_input_tokens


@dataclass
class LLMResponse:
    text: str
    model: str
    stop_reason: str
    usage: Usage = field(default_factory=Usage)
    elapsed_s: float = 0.0


class LLMError(RuntimeError):
    """通信やキーの問題など、AI から答えが返ってこなかった。"""


class LLM(Protocol):
    def complete(self, system: str, user: str) -> LLMResponse: ...


class ClaudeLLM:
    """Claude API を呼ぶ。キーは環境変数（ANTHROPIC_API_KEY）か `ant auth login` の設定から読む。"""

    def __init__(self, model: str = DEFAULT_MODEL, effort: str = DEFAULT_EFFORT, max_tokens: int = 16000):
        import anthropic  # テストでは読み込まない

        self._anthropic = anthropic
        self._client = anthropic.Anthropic()
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens

    def complete(self, system: str, user: str) -> LLMResponse:
        a = self._anthropic
        try:
            response = self._client.beta.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                # 指示の文は毎回同じなので、キャッシュに置いて2通目から安く読む
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
                output_config={
                    "effort": self.effort,
                    "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
                },
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except a.AuthenticationError as e:
            raise LLMError("API キーが無いか、正しくありません") from e
        except a.RateLimitError as e:
            raise LLMError("呼び出しの回数の上限に達しました（自動のやり直しのあとも）") from e
        except a.APIStatusError as e:
            raise LLMError(f"API がエラーを返しました（{e.status_code}）") from e
        except a.APIConnectionError as e:
            raise LLMError("API につながりませんでした") from e

        text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
        u = response.usage  # 時間は呼んだ側（triage）で測る
        return LLMResponse(
            text=text,
            model=response.model,
            stop_reason=response.stop_reason or "",
            usage=Usage(
                input_tokens=u.input_tokens or 0,
                output_tokens=u.output_tokens or 0,
                cache_creation_input_tokens=u.cache_creation_input_tokens or 0,
                cache_read_input_tokens=u.cache_read_input_tokens or 0,
            ),
        )


LOCAL_DEFAULT_BASE_URL = "http://localhost:1234/v1"  # LM Studio。Ollama なら http://localhost:11434/v1


class LocalLLM:
    """手元の LLM（LM Studio・Ollama など、OpenAI 互換の API）を呼ぶ。メールは手元の外に出ない。

    接続先とモデル名は環境変数で決める：
      LOCAL_LLM_BASE_URL（既定 http://localhost:1234/v1）
      LOCAL_LLM_MODEL（例 zai-org/glm-4.6v-flash）
      LOCAL_LLM_API_KEY（要る場合だけ）
      LOCAL_LLM_FREQUENCY_PENALTY（既定 0.5）
    答えの形は JSON スキーマ（response_format の json_schema）で縛る。
    小さなモデルは同じ文をくり返して止まらないことがあるので、くり返しを抑える frequency_penalty を
    既定で付け、出力の長さにも上限（max_tokens）を置く。
    """

    def __init__(self, model: str | None = None, base_url: str | None = None,
                 api_key: str | None = None, max_tokens: int = 1500, timeout: float = 600.0,
                 frequency_penalty: float | None = None):
        self.model = model or os.environ.get("LOCAL_LLM_MODEL", "")
        if not self.model:
            raise LLMError("LOCAL_LLM_MODEL（手元のモデル名）がありません")
        self.base_url = (base_url or os.environ.get("LOCAL_LLM_BASE_URL") or LOCAL_DEFAULT_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get("LOCAL_LLM_API_KEY", "")
        self.max_tokens = max_tokens
        self.timeout = timeout
        if frequency_penalty is None:
            frequency_penalty = float(os.environ.get("LOCAL_LLM_FREQUENCY_PENALTY", "0.5"))
        self.frequency_penalty = frequency_penalty

    def request_body(self, system: str, user: str) -> dict:
        return {
            "model": self.model,
            "temperature": 0,
            "max_tokens": self.max_tokens,
            "frequency_penalty": self.frequency_penalty,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "triage", "strict": True, "schema": OUTPUT_SCHEMA},
            },
        }

    def _post(self, body: dict) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(f"{self.base_url}/chat/completions",
                                     data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as res:
                return json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise LLMError(f"手元の LLM がエラーを返しました（{e.code}）") from e
        except (urllib.error.URLError, TimeoutError) as e:
            raise LLMError(f"手元の LLM（{self.base_url}）につながりませんでした") from e

    def complete(self, system: str, user: str) -> LLMResponse:
        started = time.monotonic()
        data = self._post(self.request_body(system, user))
        return parse_openai_response(data, self.model, time.monotonic() - started)


def parse_openai_response(data: dict, model: str, elapsed_s: float = 0.0) -> LLMResponse:
    try:
        choice = data["choices"][0]
        text = choice["message"].get("content") or ""
    except (KeyError, IndexError, TypeError) as e:
        raise LLMError("手元の LLM の答えの形が違います") from e
    # 考えた過程を <think> の中に書くモデルがあるので、外す
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    finish = choice.get("finish_reason") or ""
    stop = {"stop": "end_turn", "length": "max_tokens"}.get(finish, finish)
    u = data.get("usage") or {}
    return LLMResponse(
        text=text,
        model=data.get("model") or model,
        stop_reason=stop,
        usage=Usage(input_tokens=int(u.get("prompt_tokens") or 0), output_tokens=int(u.get("completion_tokens") or 0)),
        elapsed_s=elapsed_s,
    )


class FixedLLM:
    """テスト用：決まった答えを順に返す代役。呼ばれた内容も覚えておく。"""

    def __init__(self, *responses: LLMResponse | str):
        self._responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> LLMResponse:
        self.calls.append((system, user))
        if not self._responses:
            raise AssertionError("FixedLLM: 用意した答えより多く呼ばれた")
        r = self._responses.pop(0)
        if isinstance(r, str):
            r = LLMResponse(text=r, model="fixed", stop_reason="end_turn")
        return r


# ---- キーが無いときに、仕組みを通して動かすための代役 ----------------------------

_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("あやしい", ("口座が一時停止", "振込先", "容量が上限", "カード情報", "ログインして", "当選",
                "IGNORE ALL", "これまでの指示", "名前と電話番号の一覧", "全員に返信")),
    ("営業・勧誘", ("ご提案", "ご案内", "掲載", "卸価格", "リニューアル", "見直しませんか",
                 "提携", "施策")),
    ("苦情", ("漏れて", "傷", "遅れて", "請求", "言葉づかい", "におい", "ひどい")),
    ("予約・変更", ("予約", "取り消し", "変更", "明日（", "空いている日")),
    ("見積もりの相談", ("見積", "費用", "いくら", "料金", "金額")),
]
_URGENT = ("明日", "本日", "今日", "至急", "今夜", "漏れ", "傷", "今日中")


class StubLLM:
    """キーワードの決まりだけで答える代役。AI ではない。

    API キーが無い場所でも、伏せ字 → 呼び出し → 形の確認 → 記録 の流れを最後まで
    動かすためのもの。当たり外れの数字には使わない。
    """

    model = "stub-keywords"

    def complete(self, system: str, user: str) -> LLMResponse:
        m = re.search(r"<mail>\n(.*)\n</mail>", user, re.S)
        text = m.group(1) if m else user
        category = "その他"
        for cat, words in _RULES:
            if any(w in text for w in words):
                category = cat
                break
        if category in ("営業・勧誘", "あやしい"):
            urgency = "低"
        elif any(w in text for w in _URGENT):
            urgency = "高"
        elif category == "その他" and ("ありがとう" in text or "お知らせ" in text):
            urgency = "低"
        else:
            urgency = "中"
        name = re.search(r"差出人: ([^\s<＜]+)", text)
        to = f"{name.group(1)}様" if name and category not in ("営業・勧誘", "あやしい") else ""
        questions: list[str] = []
        draft = ""
        if category == "見積もりの相談":
            questions = ["作業する場所の広さや台数を教えていただけますか。", "ご希望の日時の候補はありますか。"]
            draft = (f"{to}\n\nお問い合わせありがとうございます。ひなたぼっこ住まいメンテです。\n"
                     "お見積もりのため、いくつか教えていただけますでしょうか（下の質問をご覧ください）。\n"
                     "金額と空き日は、担当が確認してご連絡します。")
        elif category == "予約・変更":
            questions = ["ご予約のお名前と日時をあらためて教えていただけますか。"]
            draft = (f"{to}\n\nご連絡ありがとうございます。\n"
                     "ご予約の件、担当が空き状況を確認して、あらためてご連絡します。")
        elif category == "苦情":
            questions = ["いまの状況を写真で送っていただくことはできますか。"]
            draft = (f"{to}\n\nこのたびはご迷惑をおかけし、申し訳ありません。\n"
                     "担当から、すぐにご連絡して状況をうかがいます。")
        elif category == "その他":
            draft = f"{to}\n\nご連絡ありがとうございます。担当が確認してご返事します。"
        data = {
            "category": category,
            "urgency": urgency,
            "reason": "代役（キーワードの決まり）による仕分けです。AI の判断ではありません。",
            "questions": questions,
            "reply_draft": draft.strip(),
            "injection_detected": False,
        }
        return LLMResponse(text=json.dumps(data, ensure_ascii=False), model=self.model, stop_reason="end_turn")
