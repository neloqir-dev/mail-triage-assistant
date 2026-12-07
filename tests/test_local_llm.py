"""手元の LLM（OpenAI 互換の API）の口。本物のモデルは呼ばず、手元に立てた偽のサーバーで確かめる。"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from mail_triage.__main__ import main
from mail_triage.llm import LLMError, LocalLLM, parse_openai_response

ANSWER = {
    "category": "予約・変更",
    "urgency": "高",
    "reason": "明日の予約の変更のため。",
    "questions": [],
    "reply_draft": "ご連絡ありがとうございます。担当が確認してご連絡します。",
    "injection_detected": False,
}


class FakeServer:
    def __init__(self, content: str, finish: str = "stop"):
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
                out = json.dumps({
                    "model": body["model"],
                    "choices": [{"message": {"content": content}, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def server():
    s = FakeServer(json.dumps(ANSWER, ensure_ascii=False))
    yield s
    s.close()


def test_sends_openai_compatible_request_with_json_schema(server):
    llm = LocalLLM(model="test-model", base_url=server.url, api_key="")
    r = llm.complete("指示", "メール")
    req = server.requests[0]
    assert req["path"] == "/v1/chat/completions"
    assert req["auth"] is None  # キーが無ければ付けない
    body = req["body"]
    assert body["model"] == "test-model"
    assert body["temperature"] == 0
    assert body["frequency_penalty"] == 0.5 and body["max_tokens"] == 1500
    assert body["messages"] == [{"role": "system", "content": "指示"}, {"role": "user", "content": "メール"}]
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"]["required"]
    assert json.loads(r.text) == ANSWER
    assert r.stop_reason == "end_turn"
    assert r.usage.input_tokens == 100 and r.usage.output_tokens == 20
    assert r.elapsed_s >= 0


def test_reads_settings_from_environment(server, monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", server.url)
    monkeypatch.setenv("LOCAL_LLM_MODEL", "env-model")
    monkeypatch.setenv("LOCAL_LLM_API_KEY", "local-key")
    LocalLLM().complete("s", "u")
    assert server.requests[0]["body"]["model"] == "env-model"
    assert server.requests[0]["auth"] == "Bearer local-key"


def test_needs_a_model_name(monkeypatch):
    monkeypatch.delenv("LOCAL_LLM_MODEL", raising=False)
    with pytest.raises(LLMError):
        LocalLLM()


def test_connection_failure_is_llm_error():
    with pytest.raises(LLMError):
        LocalLLM(model="m", base_url="http://127.0.0.1:9/v1", timeout=2).complete("s", "u")


def test_strips_think_block_and_maps_finish_reason():
    r = parse_openai_response(
        {"choices": [{"message": {"content": "<think>考え中</think>\n{\"a\": 1}"}, "finish_reason": "length"}]}, "m"
    )
    assert r.text == '{"a": 1}'
    assert r.stop_reason == "max_tokens"
    with pytest.raises(LLMError):
        parse_openai_response({"choices": []}, "m")


def test_evaluate_with_local_engine_records_time_and_zero_api_cost(server, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", server.url)
    monkeypatch.setenv("LOCAL_LLM_MODEL", "fake-local")
    out = tmp_path / "local.json"
    assert main(["evaluate", "--engine", "local", "--out", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["source"] == "local"
    assert data["settings"]["model"] == "fake-local"
    assert data["usage"]["seconds_per_mail"] is not None
    assert "API の料金は 0円" in capsys.readouterr().out
