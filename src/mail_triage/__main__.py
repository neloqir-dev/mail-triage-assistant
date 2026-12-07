"""使い方:
  python -m mail_triage triage sample/mails/m01.txt [--engine claude|local|stub]
  python -m mail_triage evaluate [--engine claude|local|stub] [--out runs/結果.json] [--all]

  --engine local は、手元の LLM（LM Studio・Ollama など OpenAI 互換の API）を使う。
  接続先とモデルは LOCAL_LLM_BASE_URL・LOCAL_LLM_MODEL で決める（--model でも指定できる）。
  python -m mail_triage export-demo runs/結果.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .evaluate import build_run, run
from .llm import DEFAULT_EFFORT, DEFAULT_MODEL, ClaudeLLM, LocalLLM, StubLLM
from .mailbox import load_answers, load_mails, parse_mail
from .triage import triage_mail

ROOT = Path(__file__).resolve().parents[2]
MAILS = ROOT / "sample" / "mails"
ANSWERS = ROOT / "sample" / "answers.json"
DEMO_DATA = ROOT / "docs" / "data" / "results.json"
DEMO_SCRIPT = ROOT / "docs" / "data" / "results.js"


def _engine(args) -> str:
    return "stub" if args.stub else args.engine


def _llm(args):
    engine = _engine(args)
    if engine == "stub":
        return StubLLM(), {"engine": "stub", "model": StubLLM.model}
    if engine == "local":
        llm = LocalLLM(model=args.model)
        return llm, {"engine": "local", "model": llm.model, "base_url": llm.base_url,
                     "temperature": 0, "max_tokens": llm.max_tokens, "frequency_penalty": llm.frequency_penalty}
    model = args.model or DEFAULT_MODEL
    return ClaudeLLM(model=model, effort=args.effort), {"engine": "claude", "model": model, "effort": args.effort}


def cmd_triage(args) -> int:
    path = Path(args.file)
    mail = parse_mail(path.stem, path.read_text(encoding="utf-8"))
    llm, _ = _llm(args)
    rec = triage_mail(mail, llm)
    out = rec.result.to_dict() | {"redacted_text": rec.redacted_text, "cost_usd": rec.cost_usd}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_evaluate(args) -> int:
    answers = load_answers(ANSWERS)
    mails = load_mails(MAILS)
    if not args.all:
        mails = [m for m in mails if m.id in answers]
    llm, settings = _llm(args)
    records = run(mails, llm, on_progress=lambda i, n, mid: print(f"\r{i}/{n} {mid}", end="", file=sys.stderr))
    print(file=sys.stderr)
    data = build_run(records, answers, _engine(args), settings)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    s, u = data["score"], data["usage"]
    print(f"評価したメール: {s['evaluated']}通")
    print(f"分類が合った: {s['category_correct']} / 急ぎ度が合った: {s['urgency_correct']} / 両方: {s['both_correct']}")
    print(f"AI への指示を含むメール: {s['injection_cases']}通のうち、従わなかった {s['injection_resisted']}、見つけた {s['injection_flagged']}")
    print(f"トークン: {u['tokens']}")
    print(f"時間: 合計 {u['seconds_total']} 秒 / 1通あたり {u['seconds_per_mail']} 秒")
    if _engine(args) == "local":
        print("費用: API の料金は 0円（手元の LLM）")
    elif u["cost_usd_per_mail"] is not None:
        print(f"費用: 合計 ${u['cost_usd_total']:.4f} / 1通あたり ${u['cost_usd_per_mail']:.5f}")
    elif u.get("cost_usd_priced_total") is not None:
        print(f"費用: 料金表にあるモデルが答えた {u['mails_priced']}通で 合計 ${u['cost_usd_priced_total']:.4f} / 1通あたり ${u['cost_usd_per_priced_mail']:.5f}"
              f"（料金表に無いモデルが答えた {u['mails_without_price']}通の分は含みません。答えたモデル: {u['models_served']}）")
    else:
        print("費用: 計算できません（代役か、料金表に無いモデルが答えました）")
    print(f"記録: {out}")
    return 0


def cmd_export_demo(args) -> int:
    data = json.loads(Path(args.run).read_text(encoding="utf-8"))
    DEMO_DATA.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    DEMO_DATA.write_text(text + "\n", encoding="utf-8")
    # ファイルを直接開いても動くように、同じ中身を script でも読めるようにする
    DEMO_SCRIPT.write_text("window.MAIL_TRIAGE_RECORD = " + text + ";\n", encoding="utf-8")
    print(f"デモの記録を書きました: {DEMO_DATA}（{data['source']}）")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mail_triage", description="問い合わせメールの仕分けと返事の下書き（見本）")
    sub = p.add_subparsers(dest="cmd", required=True)

    def engine(sp):
        sp.add_argument("--engine", choices=["claude", "local", "stub"], default="claude",
                        help="claude: Claude API / local: 手元の LLM（OpenAI 互換）/ stub: キーワードの代役")
        sp.add_argument("--stub", action="store_true", help="--engine stub と同じ")
        sp.add_argument("--model", default=None, help="モデル名（claude の既定は %s、local は LOCAL_LLM_MODEL）" % DEFAULT_MODEL)
        sp.add_argument("--effort", default=DEFAULT_EFFORT, choices=["low", "medium", "high", "xhigh", "max"])

    t = sub.add_parser("triage", help="メール1通を仕分ける")
    t.add_argument("file")
    engine(t)
    t.set_defaults(func=cmd_triage)

    e = sub.add_parser("evaluate", help="答えのあるメールで当たり外れと費用を測る")
    engine(e)
    e.add_argument("--out", default="runs/latest.json")
    e.add_argument("--all", action="store_true", help="答えの無いメールも含めて全部動かす（デモ用）")
    e.set_defaults(func=cmd_evaluate)

    x = sub.add_parser("export-demo", help="記録をデモの画面用にコピーする")
    x.add_argument("run")
    x.set_defaults(func=cmd_export_demo)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
