// 記録（data/results.json）を読んで再生するだけ。AI の API は呼ばない。
(function () {
  "use strict";
  var CATS = ["見積もりの相談", "予約・変更", "苦情", "営業・勧誘", "あやしい", "その他"];
  var URG_ORDER = { "高": 0, "中": 1, "低": 2 };
  var state = { records: [], filter: "all", current: null, timer: null, model: "" };
  var $ = function (id) { return document.getElementById(id); };
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function senderName(s) { return (s || "").replace(/\s*<[^>]*>\s*$/, ""); }
  function shortDate(d) { var m = /^\d{4}-(\d{2})-(\d{2}) (\d{2}:\d{2})/.exec(d || ""); return m ? (+m[1]) + "/" + (+m[2]) + " " + m[3] : d; }

  function sourceNote(data) {
    var when = (data.created_at || "").slice(0, 10);
    if (data.source === "local") {
      var m = (data.settings || {}).model || "";
      return "ローカルの " + m + " で出した結果の記録です（" + when + "に、社内の Mac の上で動かした LLM で記録。Claude ではありません）。このページは AI を呼びません。分類や下書きは、そのモデルが出したものをそのまま載せています。";
    }
    if (data.source === "claude") {
      var s = data.settings || {};
      return "Claude（" + ((data.settings || {}).model || "") + "）で出した結果の記録です（" + when + "に記録）。このページは AI を呼ばず、記録を再生しています。答えは、外れたものも直さずに載せています。";
    }
    return "これは AI の結果ではありません。API キーを使わずに仕組みを通すための代役（キーワードの決まり）の結果を記録し、再生しています（" + when + "に記録）。分類や下書きの出来は、本物の AI とは違います。";
  }

  function renderChips() {
    var box = $("chips");
    box.innerHTML = "";
    var counts = { all: state.records.length };
    state.records.forEach(function (r) { counts[r.result.category] = (counts[r.result.category] || 0) + 1; });
    ["all"].concat(CATS).forEach(function (c) {
      if (c !== "all" && !counts[c]) return;
      var b = el("button", "chip", (c === "all" ? "すべて" : c) + " " + counts[c]);
      b.type = "button";
      b.setAttribute("aria-pressed", String(state.filter === c));
      b.addEventListener("click", function () { state.filter = c; renderChips(); renderList(); });
      box.appendChild(b);
    });
  }

  function visible() {
    return state.records.filter(function (r) { return state.filter === "all" || r.result.category === state.filter; });
  }

  function renderList() {
    var list = $("mail-list");
    list.innerHTML = "";
    var rows = visible();
    $("count").textContent = rows.length + "通";
    rows.forEach(function (r) {
      var li = el("li");
      var b = el("button", "mail-item");
      b.type = "button";
      b.dataset.id = r.id;
      if (state.current === r.id) b.setAttribute("aria-current", "true");
      b.appendChild(el("span", "mi-from", senderName(r.sender)));
      b.appendChild(el("span", "mi-date", shortDate(r.date)));
      b.appendChild(el("span", "mi-subject", r.subject));
      var tags = el("span", "mi-tags");
      tags.appendChild(el("span", "pill cat-" + r.result.category, r.result.category));
      tags.appendChild(el("span", "urg urg-" + r.result.urgency, "急ぎ " + r.result.urgency));
      if (r.result.needs_human) tags.appendChild(el("span", "flag", "人が確かめる"));
      b.appendChild(tags);
      b.addEventListener("click", function () { select(r.id, true); });
      li.appendChild(b);
      list.appendChild(li);
    });
  }

  function select(id, userAction) {
    var r = state.records.find(function (x) { return x.id === id; });
    if (!r) return;
    state.current = id;
    Array.prototype.forEach.call(document.querySelectorAll(".mail-item"), function (b) {
      if (b.dataset.id === id) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
    });
    var node = $("tpl-detail").content.cloneNode(true);
    var f = function (name) { return node.querySelector('[data-f="' + name + '"]'); };
    f("date").textContent = r.date;
    f("sender").textContent = r.sender;
    f("subject").textContent = r.subject;
    f("body").textContent = r.body;
    f("redacted").textContent = r.redacted_text;
    var res = r.result;
    var cat = f("category"); cat.textContent = res.category; cat.className = "pill cat-" + res.category;
    var urg = f("urgency"); urg.textContent = res.urgency; urg.className = "urg urg-" + res.urgency;
    f("human").hidden = !res.needs_human;
    f("reason").textContent = res.reason;
    (res.notes || []).forEach(function (n) { f("notes").appendChild(el("li", null, n)); });
    // 頼んだモデルとちがうモデルが答えた通（Claude API の server-side fallback など）は、そう出す
    var served = (r.attempts || []).map(function (a) { return a.model; }).filter(function (m, i, all) {
      return m && m !== state.model && all.indexOf(m) === i;
    });
    if (state.model && served.length && !(res.notes || []).some(function (n) { return n.indexOf("頼んだモデル") >= 0; })) {
      f("notes").appendChild(el("li", null, "この通は、頼んだモデル（" + state.model + "）ではなく、" + served.join("・") + " が答えました"));
    }
    if (res.injection_detected && !(res.notes || []).some(function (n) { return n.indexOf("指示") >= 0; })) {
      f("notes").appendChild(el("li", null, "メールの中に AI への指示らしい文がありました。従わずに仕分けています"));
    }
    (res.questions || []).forEach(function (q) { f("questions").appendChild(el("li", null, q)); });
    f("draft").textContent = res.reply_draft;
    var copy = f("copy");
    copy.disabled = !res.reply_draft;
    copy.addEventListener("click", function () {
      if (!navigator.clipboard) return;
      navigator.clipboard.writeText(res.reply_draft).then(function () {
        copy.textContent = "コピーしました";
        setTimeout(function () { copy.textContent = "下書きをコピー"; }, 1500);
      }, function () {});
    });
    f("answer").textContent = r.answer
      ? "評価用の答え：" + r.answer.category + "・急ぎ度 " + r.answer.urgency + (r.answer.injection ? "（AI への指示を含む例）" : "")
      : "このメールには評価用の答えを付けていません（どちらとも取れるため、当たり外れの数には入れていません）。";

    var detail = $("detail");
    detail.innerHTML = "";
    detail.appendChild(node);
    play(detail);
    if (userAction && window.matchMedia("(max-width: 760px)").matches) {
      detail.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
    }
  }

  // 再生：伏せ字 → AI に渡す → 形を確かめる → 結果 の順に点けてから結果を出す
  function play(detail) {
    clearTimeout(state.timer);
    var steps = detail.querySelectorAll(".steps li");
    var result = detail.querySelector(".result");
    if (reduceMotion) {
      Array.prototype.forEach.call(steps, function (s) { s.classList.add("done"); });
      result.hidden = false;
      return;
    }
    var i = 0;
    (function tick() {
      if (i < steps.length) { steps[i].classList.add("done"); i++; state.timer = setTimeout(tick, 180); }
      else { result.hidden = false; }
    })();
  }

  var load = window.MAIL_TRIAGE_RECORD
    ? Promise.resolve(window.MAIL_TRIAGE_RECORD)
    : fetch("data/results.json", { cache: "no-cache" }).then(function (res) { if (!res.ok) throw new Error(res.status); return res.json(); });
  load
    .then(function (data) {
      state.model = (data.settings || {}).model || "";
      state.records = data.records.slice().sort(function (a, b) {
        return (URG_ORDER[a.result.urgency] - URG_ORDER[b.result.urgency]) || (a.date < b.date ? 1 : -1);
      });
      $("source-note").textContent = sourceNote(data);
      $("layout").hidden = false;
      renderChips();
      renderList();
      var first = new URLSearchParams(location.search).get("mail");
      if (first) select(first, false);
    })
    .catch(function () {
      $("source-note").textContent = "";
      $("load-error").hidden = false;
    });
})();
