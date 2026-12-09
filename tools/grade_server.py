"""HTML/CSS 課題ページから Azure OpenAI で答え合わせを行うローカル中継サーバー。

起動方法:
    python tools/grade_server.py
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(env_path: Path) -> None:
    """標準ライブラリのみで .env を読み込む（既存の環境変数は上書きしない）。"""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def resolve_repo_file(page_path: str) -> Path | None:
    """ブラウザーの location.pathname からリポジトリ内の HTML ファイルパスを安全に解決する。"""
    decoded = urllib.parse.unquote(page_path or "").strip()
    if not decoded:
        return None

    # Windows の file:///F:/... 形式にも対応
    if re.match(r"^/[A-Za-z]:/", decoded):
        candidate = Path(decoded.lstrip("/")).resolve()
    else:
        rel = decoded.lstrip("/")
        candidate = (REPO_ROOT / rel).resolve()

    try:
        candidate.relative_to(REPO_ROOT)
    except ValueError:
        return None

    if candidate.is_file():
        return candidate
    return None


def select_model(target_path: Path) -> str:
    """HTML/CSS 課題は HTML/CSS 用モデル、それ以外はその他言語用モデルを選ぶ。"""
    rel_parts = {p.lower() for p in target_path.relative_to(REPO_ROOT).parts}
    is_html_css = "html-css" in rel_parts or target_path.suffix.lower() in {".html", ".htm", ".css"}
    if is_html_css:
        return (
            os.environ.get("AZURE_OPENAI_MODEL_HTML_CSS")
            or os.environ.get("AZURE_OPENAI_MODEL")
            or "gpt-6-luna"
        ).strip()
    return (
        os.environ.get("AZURE_OPENAI_MODEL_OTHER")
        or os.environ.get("AZURE_OPENAI_MODEL")
        or "claude-haiku-5-5"
    ).strip()


def collect_exercise_context(target_path: Path) -> dict[str, Any]:
    """対象ファイル（HTML/CSS や Python/JS 等）と問題文 Markdown を読み込む。"""
    suffix = target_path.suffix.lower()
    is_html = suffix in {".html", ".htm"}
    code = target_path.read_text(encoding="utf-8", errors="replace")

    css_path = target_path.with_suffix(".css") if is_html else None
    css_code = ""
    if css_path and css_path.is_file():
        css_code = css_path.read_text(encoding="utf-8", errors="replace")

    match = re.match(r"^(\d+)_(fill|scratch)\.[A-Za-z0-9]+$", target_path.name)
    exercise_number = match.group(1) if match else ""
    exercise_format = "穴埋め用" if (match and match.group(2) == "fill") else "一から書く用"

    exercise_md = ""
    exercise_md_path = target_path.parent / "exercises" / f"{exercise_number}.md"
    if exercise_number and exercise_md_path.is_file():
        exercise_md = exercise_md_path.read_text(encoding="utf-8", errors="replace")
    else:
        fallback_readme = target_path.parent / "README.md"
        if fallback_readme.is_file():
            exercise_md = fallback_readme.read_text(encoding="utf-8", errors="replace")

    return {
        "file_name": target_path.name,
        "relative_path": target_path.relative_to(REPO_ROOT).as_posix(),
        "is_html": is_html,
        "model": select_model(target_path),
        "exercise_number": exercise_number,
        "exercise_format": exercise_format,
        "code": code,
        "css_file_name": css_path.name if (css_path and css_path.is_file()) else "",
        "css_code": css_code,
        "exercise_md": exercise_md,
    }


SYSTEM_PROMPT = """あなたはプログラミング学習のAI講師です。
HTML/CSS課題の回答を厳密かつ分かりやすく採点し、必ず指定のJSON形式で返してください。

【絶対に守るルール】
1. 学習者に代わって完成コードや、そのまま転記すれば正解になる修正コードは書かない。
2. 添削は「なぜ違うか」「どこを見直すか」「次に自分で確かめること」のヒントにとどめる。
3. 問題文の要件（今回の形式：穴埋め用／一から書く用）と、実際のHTML/CSSコードおよびブラウザーの実測スタイル（computedStyles）を突き合わせて判定する。
4. 意味や動作に影響しない誤字・表記ゆれは許容する。
5. status は必ず次のいずれかにする：
   - すべて正解の場合: "全問正解"
   - 1問以上正解かつ全問正解でない場合: "○問中○問正解"（例: "5問中3問正解"）
   - 1問も正解がない場合: "全て不正解"
6. 問題数の数え方：大問が複数ある場合は大問数、小問のみの場合は小問数、どちらもなければ1問として数える。

【出力JSONスキーマ（これ以外のテキストは出力しない）】
{
  "status": "全問正解 | ○問中○問正解 | 全て不正解",
  "total": 整数,
  "correct": 整数,
  "summary": "全体の簡潔なまとめ（1〜2文）",
  "items": [
    {
      "title": "大問1（または小問1など、問題文の番号・見出し名）",
      "is_correct": true,
      "reasons": [
        "この大問・小問の判定理由（行やクラス名、実測値と指定値の違いを具体的に書く）"
      ],
      "good_points": [
        "この大問・小問でできている点・良かった点"
      ],
      "advices": [
        "この大問・小問の見直すポイントやヒント（完成コードは書かない）"
      ]
    }
  ]
}
"""


def call_azure_openai(context: dict[str, Any], computed_styles: list[dict[str, Any]]) -> dict[str, Any]:
    """Azure OpenAI v1 (/openai/v1/chat/completions) を呼び出して採点JSONを取得する。"""
    base_url = os.environ.get("AZURE_OPENAI_BASE_URL", "").strip().rstrip("/")
    model = str(context.get("model") or "").strip()
    api_key = os.environ.get("AZURE_OPENAI_API_KEY", "").strip()

    if not base_url or not model:
        raise RuntimeError(".env の AZURE_OPENAI_BASE_URL またはモデル名が未設定です。")
    if not api_key or api_key == "your-api-key-here":
        raise RuntimeError(".env の AZURE_OPENAI_API_KEY にAPIキーを設定してください。")

    url = f"{base_url}/chat/completions"

    if context["is_html"]:
        user_content = (
            f"## 対象課題\n"
            f"- ファイル: {context['relative_path']}（{context['exercise_format']}）\n\n"
            f"## 問題文\n"
            f"{context['exercise_md'] or '（問題文ファイルが見つかりませんでした）'}\n\n"
            f"## 回答 HTML ({context['file_name']})\n"
            f"```html\n{context['code']}\n```\n\n"
            f"## 回答 CSS ({context['css_file_name'] or 'HTML内style'})\n"
            f"```css\n{context['css_code'] or '（外部CSSなし）'}\n```\n\n"
            f"## ブラウザーの実測スタイル (computedStyles)\n"
            f"```json\n{json.dumps(computed_styles, ensure_ascii=False, indent=2)}\n```\n"
        )
    else:
        user_content = (
            f"## 対象課題\n"
            f"- ファイル: {context['relative_path']}（{context['exercise_format']}）\n\n"
            f"## 問題文\n"
            f"{context['exercise_md'] or '（問題文ファイルが見つかりませんでした）'}\n\n"
            f"## 回答コード ({context['file_name']})\n"
            f"```\n{context['code']}\n```\n"
        )

    payload: dict[str, Any] = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
    }
    if model == "gpt-6-luna":
        payload["reasoning_effort"] = "low"
        payload["service_tier"] = "priority"

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "api-key": api_key,
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Azure OpenAI APIエラー (HTTP {e.code}): {body[:500]}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Azure OpenAI への接続に失敗しました: {e.reason}") from e

    data = json.loads(raw)
    content = data["choices"][0]["message"]["content"]
    result = json.loads(content)

    raw_items = result.get("items")
    items: list[dict[str, Any]] = []
    if isinstance(raw_items, list):
        for idx, it in enumerate(raw_items, start=1):
            if not isinstance(it, dict):
                continue
            items.append(
                {
                    "title": str(it.get("title") or f"大問{idx}").strip(),
                    "is_correct": bool(it.get("is_correct", False)),
                    "reasons": [str(x) for x in it.get("reasons", []) if str(x).strip()],
                    "good_points": [str(x) for x in it.get("good_points", []) if str(x).strip()],
                    "advices": [str(x) for x in it.get("advices", []) if str(x).strip()],
                }
            )

    # 必須キーの正規化（itemsがあれば件数も整合させる）
    total = int(result.get("total", len(items)))
    if items and total <= 0:
        total = len(items)
    correct = int(result.get("correct", sum(1 for it in items if it["is_correct"])))
    if total > 0:
        if correct >= total:
            status = "全問正解"
        elif correct <= 0:
            status = "全て不正解"
        else:
            status = f"{total}問中{correct}問正解"
    else:
        status = str(result.get("status", "判定完了"))

    return {
        "status": status,
        "total": total,
        "correct": correct,
        "summary": str(result.get("summary", "")),
        "items": items,
        "reasons": [str(x) for x in result.get("reasons", []) if str(x).strip()],
        "good_points": [str(x) for x in result.get("good_points", []) if str(x).strip()],
        "advices": [str(x) for x in result.get("advices", []) if str(x).strip()],
    }


ASK_SYSTEM_PROMPT = """あなたはプログラミング学習のAI講師です。
学習者の質問に対し、現在の課題・コード・実測スタイル・直前の採点結果を踏まえて分かりやすく回答してください。

【絶対に守るルール】
1. 学習者に代わって課題の完成コードや、そのまま転記すれば正解になる修正コードは絶対に書かない。
2. 代行や答えを直接求められた場合も丁寧に断り、自力で進めるための考え方やヒントを示す。
3. 構文や概念をコード例で説明するときは、必ず課題とは別の題材・別のクラス名・別の数値を使う。
4. 回答は簡潔にし、次に学習者が自分で確かめるべきことを具体的に示す。

【出力JSONスキーマ（これ以外のテキストは出力しない）】
{
  "answer": "質問への分かりやすい説明（必要に応じて改行を使う）",
  "check_points": [
    "次に自分で確認することやヒント（箇条書きで1〜3個）"
  ]
}
"""


def call_azure_openai_ask(
    context: dict[str, Any],
    computed_styles: list[dict[str, Any]],
    question: str,
    history: list[dict[str, Any]],
    last_grade: dict[str, Any] | None,
) -> dict[str, Any]:
    """学習者の質問に AI 講師として回答する。"""
    base_url = os.environ.get("AZURE_OPENAI_BASE_URL", "").strip().rstrip("/")
    model = str(context.get("model") or "").strip()
    api_key = os.environ.get("AZURE_OPENAI_API_KEY", "").strip()

    if not base_url or not model:
        raise RuntimeError(".env の AZURE_OPENAI_BASE_URL またはモデル名が未設定です。")
    if not api_key or api_key == "your-api-key-here":
        raise RuntimeError(".env の AZURE_OPENAI_API_KEY にAPIキーを設定してください。")

    url = f"{base_url}/chat/completions"

    context_block = (
        f"## 現在の課題コンテキスト\n"
        f"- ファイル: {context['relative_path']}（{context['exercise_format']}）\n\n"
        f"### 問題文\n"
        f"{context['exercise_md'] or '（問題文なし）'}\n\n"
        f"### 現在のコード ({context['file_name']})\n"
        f"```\n{context['code']}\n```\n"
    )
    if context["css_code"]:
        context_block += f"\n### 現在の CSS ({context['css_file_name']})\n```css\n{context['css_code']}\n```\n"
    if computed_styles:
        context_block += (
            f"\n### ブラウザーの実測スタイル\n"
            f"```json\n{json.dumps(computed_styles, ensure_ascii=False)}\n```\n"
        )
    if last_grade:
        context_block += (
            f"\n### 直前の採点結果\n"
            f"```json\n{json.dumps(last_grade, ensure_ascii=False)}\n```\n"
        )

    messages: list[dict[str, str]] = [
        {"role": "system", "content": ASK_SYSTEM_PROMPT},
        {"role": "system", "content": context_block},
    ]

    for item in history[-10:]:
        role = item.get("role")
        content = str(item.get("content", "")).strip()
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content})

    messages.append({"role": "user", "content": question})

    payload: dict[str, Any] = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }
    if model == "gpt-6-luna":
        payload["reasoning_effort"] = "low"
        payload["service_tier"] = "priority"

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "api-key": api_key,
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Azure OpenAI APIエラー (HTTP {e.code}): {body[:500]}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Azure OpenAI への接続に失敗しました: {e.reason}") from e

    data = json.loads(raw)
    content = data["choices"][0]["message"]["content"]
    result = json.loads(content)

    return {
        "answer": str(result.get("answer", "")).strip(),
        "check_points": [str(x) for x in result.get("check_points", []) if str(x).strip()],
    }


PROFICIENCY_SYSTEM_PROMPT = """あなたはプログラミング学習の記録担当AI講師です。
現在の PROFICIENCY_LEVEL.md の内容と、今回の採点結果・問題文をもとに、習熟度テーブルの更新値と学習履歴の追記文を作成してください。

【絶対に守るルール】
1. 既存の言語（HTML, CSS, Python）の行をすべて維持する。今回対象外の言語・段階の数値は変更しない。
2. 各数値は小数第2位を四捨五入し小数第1位までのパーセント表記（例: "75.0%"）にする。未確認は "0.0%"（内訳の初回達成率は "未確認"）。
3. HTMLとCSSは別々に集計し、今回の課題で両方の技能を確認した場合は両方に反映する。
4. 総合値は、その言語で確認済み段階/項目の最新値を平均して計算する。
5. history_entry_markdown には、日付見出し（## 学習履歴...）は含めず、箇条書き項目（`- **言語・項目** ...`）と根拠リンク（相対パス）だけをMarkdownで書く。

【出力JSONスキーマ（これ以外のテキストは出力しない）】
{
  "summary_table": [
    {"lang": "HTML", "overall": "72.2%", "入門": "66.7%", "基礎": "75.0%", "応用": "0.0%", "実践": "0.0%", "発展": "0.0%"},
    {"lang": "CSS", "overall": "63.9%", "入門": "50.0%", "基礎": "77.8%", "応用": "0.0%", "実践": "0.0%", "発展": "0.0%"},
    {"lang": "Python", "overall": "0.0%", "入門": "0.0%", "基礎": "0.0%", "応用": "0.0%", "実践": "0.0%", "発展": "0.0%"}
  ],
  "stage_updates": [
    {"lang": "HTML", "stage": "基礎", "first_req": "50.0%", "first_self": "50.0%", "proficiency": "75.0%"}
  ],
  "history_entry_markdown": "- **HTML/CSS・項目名**　XX.X%（↑ +X.Xpt）\\n\\n  確認できたことと次に練習すること。 [穴埋め用](HTML-CSS/...)",
  "message": "何をどう更新したかの簡潔な説明（1文）"
}
"""


SUMMARY_COLUMNS = ["overall", "入門", "基礎", "応用", "実践", "発展"]
SUMMARY_LABELS = {
    "overall": "総合",
    "入門": "入門",
    "基礎": "基礎",
    "応用": "応用",
    "実践": "実践",
    "発展": "発展",
}


def parse_percent(value: Any) -> float:
    m = re.search(r"-?\d+(?:\.\d+)?", str(value or ""))
    return float(m.group(0)) if m else 0.0


def parse_summary_table(text: str) -> dict[str, dict[str, float]]:
    """既存の習熟度サマリー表を {言語: {列: float}} として読み取る。"""
    pattern = re.compile(
        r"\| 言語 \| 総合 \| 入門 \| 基礎 \| 応用 \| 実践 \| 発展 \|\r?\n"
        r"\| --- \| ---: \| ---: \| ---: \| ---: \| ---: \| ---: \|\r?\n"
        r"((?:\|[^\r\n]+\|\r?\n?)+)",
    )
    m = pattern.search(text)
    if not m:
        return {}
    result: dict[str, dict[str, float]] = {}
    for line in m.group(1).strip().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 7:
            continue
        lang = cells[0]
        result[lang] = {
            "overall": parse_percent(cells[1]),
            "入門": parse_percent(cells[2]),
            "基礎": parse_percent(cells[3]),
            "応用": parse_percent(cells[4]),
            "実践": parse_percent(cells[5]),
            "発展": parse_percent(cells[6]),
        }
    return result


def compute_summary_diffs(
    before: dict[str, dict[str, float]],
    after_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """更新前後の差を小数第1位まで計算し、変化一覧を返す。"""
    diffs: list[dict[str, Any]] = []
    for row in after_rows:
        lang = str(row.get("lang", "")).strip()
        if not lang:
            continue
        prev = before.get(lang, {})
        for col in SUMMARY_COLUMNS:
            old_val = round(prev.get(col, 0.0), 1)
            new_val = round(parse_percent(row.get(col, "0.0%")), 1)
            delta = round(new_val - old_val, 1)
            if delta == 0.0:
                continue
            if delta > 0:
                direction = "up"
                delta_text = f"↑ +{delta:.1f}pt"
            else:
                direction = "down"
                delta_text = f"↓ {delta:.1f}pt"
            diffs.append(
                {
                    "lang": lang,
                    "column": SUMMARY_LABELS[col],
                    "label": f"{lang}（{SUMMARY_LABELS[col]}）",
                    "before": f"{old_val:.1f}%",
                    "after": f"{new_val:.1f}%",
                    "diff": delta,
                    "direction": direction,
                    "text": delta_text,
                }
            )
    return diffs


def build_summary_table_markdown(rows: list[dict[str, Any]]) -> str:
    lines = [
        "| 言語 | 総合 | 入門 | 基礎 | 応用 | 実践 | 発展 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        lang = str(r.get("lang", "")).strip()
        if not lang:
            continue
        overall = str(r.get("overall", "0.0%")).strip().strip("*")
        lines.append(
            f"| {lang} | **{overall}** | {r.get('入門', '0.0%')} | {r.get('基礎', '0.0%')} | "
            f"{r.get('応用', '0.0%')} | {r.get('実践', '0.0%')} | {r.get('発展', '0.0%')} |"
        )
    return "\n".join(lines)


def replace_summary_table(text: str, new_table: str) -> str:
    pattern = re.compile(
        r"\| 言語 \| 総合 \| 入門 \| 基礎 \| 応用 \| 実践 \| 発展 \|\r?\n"
        r"\| --- \| ---: \| ---: \| ---: \| ---: \| ---: \| ---: \|\r?\n"
        r"(?:\|[^\r\n]+\|\r?\n?)+",
    )
    if not pattern.search(text):
        raise RuntimeError("習熟度サマリー表の形式が見つかりませんでした。")
    return pattern.sub(new_table + "\n", text, count=1)


def update_stage_rows(text: str, stage_updates: list[dict[str, Any]]) -> str:
    for item in stage_updates:
        lang = re.escape(str(item.get("lang", "")).strip())
        stage = re.escape(str(item.get("stage", "")).strip())
        if not lang or not stage:
            continue
        first_req = str(item.get("first_req", "未確認")).strip()
        first_self = str(item.get("first_self", "未確認")).strip()
        prof = str(item.get("proficiency", "0.0%")).strip()
        row_pattern = re.compile(rf"^\| {lang} \| {stage} \|[^\r\n]*\|$", re.MULTILINE)
        replacement = f"| {item['lang']} | {item['stage']} | {first_req} | {first_self} | {prof} |"
        text = row_pattern.sub(replacement, text, count=1)
    return text


def append_proficiency_history(text: str, entry_md: str) -> str:
    entry = entry_md.strip()
    if not entry:
        return text
    now = datetime.now()
    date_heading = f"## 学習履歴（{now.year}年{now.month}月{now.day}日）"
    if date_heading in text:
        return text.rstrip() + "\n\n" + entry + "\n"
    return text.rstrip() + f"\n\n{date_heading}\n\n{entry}\n"


def update_proficiency_files(
    context: dict[str, Any],
    grade_result: dict[str, Any],
    ask_count: int,
) -> dict[str, Any]:
    """Azure OpenAI で更新値を算出し、PROFICIENCY_LEVEL.md と README.md を安全に同期更新する。"""
    prof_path = REPO_ROOT / "PROFICIENCY_LEVEL.md"
    readme_path = REPO_ROOT / "README.md"
    if not prof_path.is_file():
        raise RuntimeError("PROFICIENCY_LEVEL.md が見つかりません。")

    prof_text = prof_path.read_text(encoding="utf-8")
    base_url = os.environ.get("AZURE_OPENAI_BASE_URL", "").strip().rstrip("/")
    model = str(context.get("model") or "").strip()
    api_key = os.environ.get("AZURE_OPENAI_API_KEY", "").strip()

    if not base_url or not model:
        raise RuntimeError(".env の AZURE_OPENAI_BASE_URL またはモデル名が未設定です。")
    if not api_key or api_key == "your-api-key-here":
        raise RuntimeError(".env の AZURE_OPENAI_API_KEY にAPIキーを設定してください。")

    user_content = (
        f"## 今回の採点対象\n"
        f"- ファイル: {context['relative_path']}（{context['exercise_format']}）\n"
        f"- 質問回数（このページ内）: {ask_count}回\n\n"
        f"## 採点結果\n"
        f"```json\n{json.dumps(grade_result, ensure_ascii=False, indent=2)}\n```\n\n"
        f"## 問題文\n"
        f"{context['exercise_md'][:4000]}\n\n"
        f"## 現在の PROFICIENCY_LEVEL.md\n"
        f"{prof_text}\n"
    )

    payload: dict[str, Any] = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": PROFICIENCY_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
    }
    if model == "gpt-6-luna":
        payload["reasoning_effort"] = "low"
        payload["service_tier"] = "priority"

    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "api-key": api_key},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Azure OpenAI APIエラー (HTTP {e.code}): {body[:500]}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Azure OpenAI への接続に失敗しました: {e.reason}") from e

    data = json.loads(raw)
    result = json.loads(data["choices"][0]["message"]["content"])

    summary_rows = result.get("summary_table", [])
    stage_updates = result.get("stage_updates", [])
    history_entry = str(result.get("history_entry_markdown", "")).strip()
    message = str(result.get("message", "習熟度を更新しました。")).strip()

    before_table = parse_summary_table(prof_text)
    diffs = compute_summary_diffs(before_table, summary_rows)
    new_table = build_summary_table_markdown(summary_rows)

    updated_prof = replace_summary_table(prof_text, new_table)
    if isinstance(stage_updates, list) and stage_updates:
        updated_prof = update_stage_rows(updated_prof, stage_updates)
    if history_entry:
        updated_prof = append_proficiency_history(updated_prof, history_entry)

    prof_path.write_text(updated_prof, encoding="utf-8")
    updated_files = ["PROFICIENCY_LEVEL.md"]

    if readme_path.is_file():
        readme_text = readme_path.read_text(encoding="utf-8")
        try:
            updated_readme = replace_summary_table(readme_text, new_table)
            readme_path.write_text(updated_readme, encoding="utf-8")
            updated_files.append("README.md")
        except RuntimeError:
            pass

    return {
        "ok": True,
        "message": message,
        "updated_files": updated_files,
        "summary_table": summary_rows,
        "diffs": diffs,
    }


class GraderHandler(BaseHTTPRequestHandler):
    def _send_cors_headers(self) -> None:
        origin = self.headers.get("Origin", "*")
        # ローカル環境（Live Server や file://）からのアクセスを許可
        if origin == "null" or re.match(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$", origin):
            allow_origin = origin
        else:
            allow_origin = "*"
        self.send_header("Access-Control-Allow-Origin", allow_origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        if self.path == "/api/health":
            api_key = os.environ.get("AZURE_OPENAI_API_KEY", "").strip()
            self._send_json(
                200,
                {
                    "ok": True,
                    "model_html_css": os.environ.get("AZURE_OPENAI_MODEL_HTML_CSS", "gpt-6-luna"),
                    "model_other": os.environ.get("AZURE_OPENAI_MODEL_OTHER", "claude-haiku-5-5"),
                    "has_api_key": bool(api_key and api_key != "your-api-key-here"),
                },
            )
            return
        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        if self.path not in {"/api/grade", "/api/ask", "/api/update-proficiency"}:
            self._send_json(404, {"error": "Not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8")
            req_data = json.loads(raw_body)
        except Exception as e:
            self._send_json(400, {"error": f"リクエストの解析に失敗しました: {e}"})
            return

        page_path = str(req_data.get("pagePath", ""))
        computed_styles = req_data.get("computedStyles", [])
        if not isinstance(computed_styles, list):
            computed_styles = []

        target_path = resolve_repo_file(page_path)
        if not target_path:
            self._send_json(400, {"error": f"対象のHTMLファイルが見つかりません: {page_path}"})
            return

        try:
            context = collect_exercise_context(target_path)
            if self.path == "/api/grade":
                result = call_azure_openai(context, computed_styles)
            elif self.path == "/api/ask":
                question = str(req_data.get("question", "")).strip()
                if not question:
                    self._send_json(400, {"error": "質問内容を入力してください。"})
                    return
                history = req_data.get("history", [])
                if not isinstance(history, list):
                    history = []
                last_grade = req_data.get("lastGrade")
                if not isinstance(last_grade, dict):
                    last_grade = None
                result = call_azure_openai_ask(context, computed_styles, question, history, last_grade)
            else:
                grade_result = req_data.get("gradeResult")
                if not isinstance(grade_result, dict):
                    self._send_json(400, {"error": "先に「答え合わせを依頼」を実行してください。"})
                    return
                ask_count = int(req_data.get("askCount", 0) or 0)
                result = update_proficiency_files(context, grade_result, ask_count)
            self._send_json(200, result)
        except Exception as e:
            self._send_json(500, {"error": str(e)})

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[grader] {self.address_string()} - {format % args}")


def main() -> None:
    import sys

    load_dotenv(REPO_ROOT / ".env")

    # CLIから直接 Python / JS 等を採点するモード: python tools/grade_server.py --check <ファイルパス>
    if len(sys.argv) >= 3 and sys.argv[1] == "--check":
        target = resolve_repo_file(sys.argv[2].replace("\\", "/"))
        if not target:
            print(f"対象ファイルが見つかりません: {sys.argv[2]}")
            sys.exit(1)
        context = collect_exercise_context(target)
        print(f"採点中: {context['relative_path']} (モデル: {context['model']})")
        result = call_azure_openai(context, [])
        print(f"\n【{result['status']}】 {result['summary']}")
        if result.get("items"):
            for it in result["items"]:
                mark = "正解" if it["is_correct"] else "不正解"
                print(f"\n=== {it['title']} [{mark}] ===")
                for title, key in [("判定理由", "reasons"), ("できたこと", "good_points"), ("アドバイス・ヒント", "advices")]:
                    rows = it.get(key) or []
                    if rows:
                        print(f"■ {title}")
                        for row in rows:
                            print(f"  - {row}")
        else:
            for title, key in [("判定理由", "reasons"), ("できたこと", "good_points"), ("アドバイス・ヒント", "advices")]:
                items = result.get(key) or []
                if items:
                    print(f"\n■ {title}")
                    for item in items:
                        print(f"  - {item}")
        return

    port = int(os.environ.get("GRADER_PORT", "18765"))
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), GraderHandler)
    except OSError:
        print(f"ポート {port} はすでに使用中（起動済み）のため終了します。")
        return
    print(f"AI採点サーバーを起動しました: http://127.0.0.1:{port}")
    print(f"HTML/CSS モデル: {os.environ.get('AZURE_OPENAI_MODEL_HTML_CSS', 'gpt-6-luna')}")
    print(f"その他言語モデル: {os.environ.get('AZURE_OPENAI_MODEL_OTHER', 'claude-haiku-5-5')}")
    print("終了するには Ctrl+C を押してください。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nサーバーを終了しました。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
