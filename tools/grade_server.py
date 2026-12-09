"""HTML/CSS 課題ページから Azure OpenAI で答え合わせを行うローカル中継サーバー。

起動方法:
    python tools/grade_server.py
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
USER_STATUS_PATH = REPO_ROOT / "user_status.json"


def load_user_status() -> dict[str, Any]:
    """学習者の現在の調子・コンディションを user_status.json から読み込む。"""
    if not USER_STATUS_PATH.is_file():
        return {}
    try:
        data = json.loads(USER_STATUS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_user_status(updates: dict[str, Any]) -> dict[str, Any]:
    """user_status.json を部分更新して保存する。"""
    current = load_user_status()
    for key in ("condition", "energy_level", "focus_level", "available_minutes", "preferred_pace", "hint_preference", "notes"):
        if key in updates:
            current[key] = updates[key]
    current["updated_at"] = datetime.now().strftime("%Y-%m-%d")
    USER_STATUS_PATH.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return current


def format_user_status_block() -> str:
    st = load_user_status()
    if not st:
        return ""
    summary = {k: v for k, v in st.items() if k != "options_guide" and v not in ("", None)}
    if not summary:
        return ""
    return (
        "## 学習者の現在のコンディション（user_status.json）\n"
        f"```json\n{json.dumps(summary, ensure_ascii=False, indent=2)}\n```\n"
        "※ 体調が悪い・疲れ気味・エネルギーや集中度が低い場合は、説明を簡潔にし、責めずに小さな一歩を優しく提示してください。\n\n"
    )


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
        "abs_path": target_path,
        "is_html": is_html,
        "format_key": "fill" if (match and match.group(2) == "fill") else "scratch",
        "model": select_model(target_path),
        "exercise_number": exercise_number,
        "exercise_format": exercise_format,
        "code": code,
        "css_file_name": css_path.name if (css_path and css_path.is_file()) else "",
        "css_code": css_code,
        "exercise_md": exercise_md,
    }


def run_python_auto_tests(target_path: Path, exercise_md: str, code: str) -> list[dict[str, Any]]:
    """Python 課題に対して複数入力（通常例・境界値）を自動実行し、結果一覧を返す。"""
    if target_path.suffix.lower() != ".py" or not code.strip():
        return []

    uses_input = bool(re.search(r"\binput\s*\(", code))
    if not uses_input:
        res = run_code_file(target_path, "")
        return [{"label": "通常実行（入力なし）", **res}]

    cases: list[tuple[str, str]] = []
    # 問題文中の「入力例 `a` → `b`」形式からサンプル入力を抽出
    for m in re.finditer(r"入力例[^\r\n]*", exercise_md):
        tokens = re.findall(r"`([^`]+)`", m.group(0))
        if tokens:
            stdin_val = "\n".join(tokens) + "\n"
            if not any(s == stdin_val for _, s in cases):
                cases.append((f"問題文の入力例 ({', '.join(tokens[:4])})", stdin_val))
        if len(cases) >= 2:
            break

    # 境界値ケース（数値変換ありなら 0、なければ空文字・短い文字列）
    input_count = max(1, len(re.findall(r"\binput\s*\(", code)))
    if re.search(r"\bint\s*\(|\bfloat\s*\(", code):
        cases.append(("境界値テスト（すべて 0）", "\n".join(["0"] * input_count) + "\n"))
    else:
        cases.append(("境界値テスト（短い文字列）", "\n".join(["A"] * input_count) + "\n"))

    results: list[dict[str, Any]] = []
    for label, stdin_val in cases[:3]:
        res = run_code_file(target_path, stdin_val)
        results.append({"label": label, **res})
    return results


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
  "code_quality_score": 0から15の整数（命名・インデント・構造・重複の少なさ・保守性の総合評価）,
  "code_quality_notes": [
    "コードの書き方（命名・構造・再利用性など）に関する具体的な評価や改善点（1〜2個）"
  ],
  "items": [
    {
      "title": "大問1（または小問1など、問題文の番号・見出し名）",
      "is_correct": true,
      "reasons": [
        "この大問・小問の判定理由（行やクラス名、実測値や実行結果と指定値の違いを具体的に書く）"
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


def extract_json_object(text: str) -> dict[str, Any]:
    """モデル出力からJSONオブジェクトを頑健に抽出する（```json フェンス等にも対応）。"""
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def resolve_anthropic_messages_url() -> str:
    """Azure AI Foundry の Anthropic Messages API URL を解決する。"""
    explicit = os.environ.get("AZURE_ANTHROPIC_BASE_URL", "").strip().rstrip("/")
    if explicit:
        return explicit if explicit.endswith("/messages") else f"{explicit}/messages"

    openai_base = os.environ.get("AZURE_OPENAI_BASE_URL", "").strip().rstrip("/")
    if not openai_base:
        raise RuntimeError(".env の AZURE_OPENAI_BASE_URL または AZURE_ANTHROPIC_BASE_URL が未設定です。")

    parsed = urllib.parse.urlparse(openai_base)
    host = parsed.netloc
    if host.endswith(".openai.azure.com"):
        host = host[: -len(".openai.azure.com")] + ".services.ai.azure.com"
    return f"{parsed.scheme or 'https'}://{host}/anthropic/v1/messages"


def call_llm_json(
    model: str,
    system_parts: list[str],
    messages: list[dict[str, str]],
) -> dict[str, Any]:
    """モデルに応じて Azure OpenAI (/openai/v1/chat/completions) または
    Azure AI Foundry Anthropic (/anthropic/v1/messages) を呼び出してJSONを取得する。"""
    api_key = os.environ.get("AZURE_OPENAI_API_KEY", "").strip()
    if not model:
        raise RuntimeError("モデル名が未設定です。")
    if not api_key or api_key == "your-api-key-here":
        raise RuntimeError(".env の AZURE_OPENAI_API_KEY にAPIキーを設定してください。")

    is_claude = model.lower().startswith("claude")

    if is_claude:
        url = resolve_anthropic_messages_url()
        anthropic_api_key = os.environ.get("AZURE_ANTHROPIC_API_KEY", "").strip() or api_key
        system_text = "\n\n".join(p for p in system_parts if p.strip())
        chat_msgs = [
            {"role": m["role"], "content": m["content"]}
            for m in messages
            if m.get("role") in {"user", "assistant"} and str(m.get("content", "")).strip()
        ]
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": 2048,
            "system": system_text,
            "messages": chat_msgs,
        }
        headers = {
            "Content-Type": "application/json",
            "x-api-key": anthropic_api_key,
            "anthropic-version": os.environ.get("AZURE_ANTHROPIC_VERSION", "2023-06-01"),
        }
    else:
        base_url = os.environ.get("AZURE_OPENAI_BASE_URL", "").strip().rstrip("/")
        if not base_url:
            raise RuntimeError(".env の AZURE_OPENAI_BASE_URL が未設定です。")
        url = f"{base_url}/chat/completions"
        full_messages = [{"role": "system", "content": p} for p in system_parts if p.strip()] + messages
        payload = {
            "model": model,
            "response_format": {"type": "json_object"},
            "messages": full_messages,
        }
        if model == "gpt-6-luna":
            payload["reasoning_effort"] = "low"
            payload["service_tier"] = "priority"
        headers = {
            "Content-Type": "application/json",
            "api-key": api_key,
        }

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        label = "Azure Anthropic APIエラー" if is_claude else "Azure OpenAI APIエラー"
        raise RuntimeError(f"{label} (HTTP {e.code}): {body[:500]}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"APIへの接続に失敗しました ({url}): {e.reason}") from e

    data = json.loads(raw)
    if is_claude:
        blocks = data.get("content") or []
        text_parts = [str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
        content = "\n".join(text_parts)
    else:
        content = data["choices"][0]["message"]["content"]

    return extract_json_object(content)


def call_azure_openai(
    context: dict[str, Any],
    computed_styles: list[dict[str, Any]],
    run_output: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """モデルに応じて採点APIを呼び出し、採点JSONを取得する。"""
    if not str(context.get("exercise_md") or "").strip():
        return {
            "status": "判定不可（問題文なし）",
            "ungradable": True,
            "total": 0,
            "correct": 0,
            "summary": "問題文が見つからなかったため、正誤の判定を行いませんでした（習熟度も変化しません）。",
            "items": [],
            "reasons": ["対象フォルダに問題文ファイル（exercises/XX.md または README.md）が見つかりませんでした。"],
            "good_points": [],
            "advices": ["問題文ファイルがある課題を選んで採点してください。"],
        }

    model = str(context.get("model") or "").strip()

    user_status_block = format_user_status_block()

    if context["is_html"]:
        user_content = (
            f"{user_status_block}"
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
        run_block = ""
        if run_output:
            run_block = (
                f"\n## 学習者の手動実行結果\n"
                f"- 終了コード: {run_output.get('returncode')}\n"
                f"- 標準入力:\n```\n{run_output.get('stdin', '')}\n```\n"
                f"- 標準出力:\n```\n{run_output.get('stdout', '')}\n```\n"
                f"- 標準エラー:\n```\n{run_output.get('stderr', '')}\n```\n"
            )
        auto_tests = run_python_auto_tests(context["abs_path"], context["exercise_md"], context["code"])
        auto_block = ""
        if auto_tests:
            auto_block = (
                "\n## 自動テスト実行結果（複数ケース・境界値）\n"
                f"```json\n{json.dumps(auto_tests, ensure_ascii=False, indent=2)}\n```\n"
            )
        user_content = (
            f"{user_status_block}"
            f"## 対象課題\n"
            f"- ファイル: {context['relative_path']}（{context['exercise_format']}）\n\n"
            f"## 問題文\n"
            f"{context['exercise_md'] or '（問題文ファイルが見つかりませんでした）'}\n\n"
            f"## 回答コード ({context['file_name']})\n"
            f"```\n{context['code']}\n```\n"
            f"{run_block}"
            f"{auto_block}"
        )

    result = call_llm_json(
        model=model,
        system_parts=[SYSTEM_PROMPT],
        messages=[{"role": "user", "content": user_content}],
    )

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

    raw_quality = result.get("code_quality_score", 10)
    try:
        code_quality_score = max(0, min(15, int(round(float(raw_quality)))))
    except Exception:
        code_quality_score = 10
    code_quality_notes = [str(x) for x in result.get("code_quality_notes", []) if str(x).strip()]

    return {
        "status": status,
        "total": total,
        "correct": correct,
        "summary": str(result.get("summary", "")),
        "code_quality_score": code_quality_score,
        "code_quality_notes": code_quality_notes,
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
  "hint_level": "spec | hint | strong_hint",
  "check_points": [
    "次に自分で確認することやヒント（箇条書きで1〜3個）"
  ]
}
※ hint_level の基準:
  - "spec": 問題文の条件確認・用語や仕様の意味の確認
  - "hint": 見直す箇所や考え方のヒント
  - "strong_hint": 具体的な修正方針に近い強い誘導
"""


def call_azure_openai_ask(
    context: dict[str, Any],
    computed_styles: list[dict[str, Any]],
    question: str,
    history: list[dict[str, Any]],
    last_grade: dict[str, Any] | None,
    run_output: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """学習者の質問に AI 講師として回答する。"""
    model = str(context.get("model") or "").strip()

    context_block = (
        f"{format_user_status_block()}"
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
    if run_output:
        context_block += (
            f"\n### 直前の実行結果\n"
            f"```json\n{json.dumps(run_output, ensure_ascii=False)}\n```\n"
        )

    chat_messages: list[dict[str, str]] = []
    for item in history[-10:]:
        role = item.get("role")
        content = str(item.get("content", "")).strip()
        if role in {"user", "assistant"} and content:
            chat_messages.append({"role": role, "content": content})
    chat_messages.append({"role": "user", "content": question})

    result = call_llm_json(
        model=model,
        system_parts=[ASK_SYSTEM_PROMPT, context_block],
        messages=chat_messages,
    )

    hint_level = str(result.get("hint_level", "hint")).strip()
    if hint_level not in {"spec", "hint", "strong_hint"}:
        hint_level = "hint"

    return {
        "answer": str(result.get("answer", "")).strip(),
        "hint_level": hint_level,
        "check_points": [str(x) for x in result.get("check_points", []) if str(x).strip()],
    }


PROFICIENCY_STATE_PATH = REPO_ROOT / "tools" / "proficiency_state.json"
STAGES = ["入門", "基礎", "応用", "実践", "発展"]
STAGE_WEIGHTS = {
    "入門": 0.10,
    "基礎": 0.15,
    "応用": 0.20,
    "実践": 0.25,
    "発展": 0.30,
}
LANGUAGES = ["HTML", "CSS", "Python"]

# 業務レベル＝100% のための固定スキルマップ（未着手の技能も 0.0% として分母に含める）
CURRICULUM_SKILLS: dict[str, dict[str, list[str]]] = {
    "HTML": {
        "入門": ["見出しと段落", "基本構造と画像・リンク"],
        "基礎": ["リスト", "ページ内・ページ間リンク", "表", "フォーム", "開閉要素・セマンティック構造"],
        "応用": ["複数部品のページ構成", "アクセシビリティ基礎", "レスポンシブ向けマークアップ"],
        "実践": ["要件からのHTML設計", "既存HTMLの修正・検証"],
        "発展": ["仕様変更対応・構造リファクタリング", "実務品質のコンポーネント設計"],
    },
    "CSS": {
        "入門": ["要素セレクターと文字装飾", "リンクの色と基本スタイル"],
        "基礎": ["クラスセレクター", "枠線・余白・ボックスモデル", "Flexbox", "Grid", "レスポンシブ対応", "表・フォームの装飾"],
        "応用": ["状態変化・トランジション", "アニメーションと動き配慮", "複数レイアウトの組み合わせ・UI部品制作"],
        "実践": ["設計意図に沿ったスタイル設計", "不具合修正・崩れ調査"],
        "発展": ["仕様変更に強いCSS設計・リファクタリング", "CSSフレームワーク導入・カスタマイズ"],
    },
    "Python": {
        "入門": ["print()と変数", "f文字列と型変換", "標準入力と計算", "条件分岐"],
        "基礎": ["繰り返し", "リスト・辞書", "関数定義と戻り値", "ファイル読み書き"],
        "応用": ["例外処理", "標準ライブラリ活用", "複数機能の組み合わせ", "テストと境界値確認"],
        "実践": ["要件整理とモジュール設計", "設定ファイル改ざん検知などの実務実装", "既存コードの不具合修正・リファクタリング"],
        "発展": ["仕様変更対応・保守性改善", "自動化・検証手順の再現化"],
    },
}

PROFICIENCY_CLASSIFY_PROMPT = """あなたはプログラミング学習の評価分類担当AI講師です。
数値計算はシステム側が自動で行うため、あなたは**分類と短い文章要約だけ**を行ってください。

【分類ルール】
1. 対象言語は "HTML"、"CSS"、"Python" のいずれか。HTML/CSS課題で両方の技能を扱う場合は両方を含める。
2. 必ず提示された「既存スキル一覧」の中から最も当てはまる (lang, stage, skill) を選ぶこと（原則として新しいスキル名は勝手に作らない）。
3. 採点結果の各大問・小問（items）について、どの (lang, stage, skill) に属するかを割り当てる。1つの大問がHTMLとCSSの両方に関わる場合は、両方のレコードに分けて含めてよい。

【出力JSONスキーマ（これ以外のテキストは出力しない）】
{
  "records": [
    {
      "lang": "HTML | CSS | Python",
      "stage": "入門 | 基礎 | 応用 | 実践 | 発展",
      "skill": "既存スキル一覧にある技能名",
      "item_key": "大問1（または小問1など一意な項目名）",
      "is_correct": true
    }
  ],
  "history_summary": "確認できたことと次に練習することの簡潔な要約（1〜2文）"
}
"""


def round1(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def format_pct(value: float) -> str:
    return f"{round1(value):.1f}%"


HINT_LEVEL_PENALTY = {
    "spec": 0.05,
    "hint": 0.15,
    "strong_hint": 0.30,
}


def hint_penalty_factor(ask_count: int, ask_levels: list[str] | None = None) -> float:
    """質問の中身別（spec=-0.05 / hint=-0.15 / strong_hint=-0.30）または回数に応じた減衰係数（下限0.40）。"""
    if isinstance(ask_levels, list) and len(ask_levels) > 0:
        total_penalty = sum(HINT_LEVEL_PENALTY.get(str(lvl), 0.15) for lvl in ask_levels)
        return max(0.40, 1.0 - total_penalty)
    return max(0.40, 1.0 - 0.15 * max(0, int(ask_count)))


def default_proficiency_state(prof_text: str = "") -> dict[str, Any]:
    """固定スキルマップとこれまでの確認済み進捗から初期状態を作成する。"""
    baselines: dict[str, dict[str, float]] = {
        "HTML::入門::見出しと段落": {"first_req": 66.7, "first_self": 66.7, "proficiency": 66.7},
        "HTML::基礎::リスト": {"first_req": 50.0, "first_self": 50.0, "proficiency": 75.0},
        "HTML::基礎::ページ内・ページ間リンク": {"first_req": 50.0, "first_self": 50.0, "proficiency": 75.0},
        "CSS::入門::要素セレクターと文字装飾": {"first_req": 25.0, "first_self": 25.0, "proficiency": 50.0},
        "CSS::入門::リンクの色と基本スタイル": {"first_req": 25.0, "first_self": 25.0, "proficiency": 50.0},
        "CSS::基礎::クラスセレクター": {"first_req": 75.0, "first_self": 75.0, "proficiency": 75.0},
        "CSS::基礎::枠線・余白・ボックスモデル": {"first_req": 25.0, "first_self": 25.0, "proficiency": 25.0},
    }

    skills: dict[str, Any] = {}
    for lang, stage_map in CURRICULUM_SKILLS.items():
        for stage, skill_names in stage_map.items():
            for skill in skill_names:
                sid = f"{lang}::{stage}::{skill}"
                entry: dict[str, Any] = {
                    "lang": lang,
                    "stage": stage,
                    "skill": skill,
                    "items": {},
                }
                if sid in baselines:
                    entry["baseline"] = baselines[sid]
                skills[sid] = entry

    return {"version": 2, "skills": skills}


def load_proficiency_state(prof_text: str) -> dict[str, Any]:
    if PROFICIENCY_STATE_PATH.is_file():
        try:
            data = json.loads(PROFICIENCY_STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("version") == 2 and isinstance(data.get("skills"), dict):
                return data
        except Exception:
            pass
    return default_proficiency_state(prof_text)


def _item_score(it: dict[str, Any]) -> float:
    """1項目の獲得スコア（動作85点＋コード品質最大15点 × 回数減衰 × 質問減衰）。"""
    attempt = it.get("first_achieved_attempt")
    if not isinstance(attempt, int) or attempt < 1:
        return 0.0
    quality = it.get("code_quality_score")
    quality_pts = float(max(0, min(15, int(quality)))) if quality is not None else 10.0
    base_pts = 85.0 + quality_pts
    asks = int(it.get("ask_count_on_achieve", 0) or 0)
    ask_levels = it.get("ask_levels_on_achieve")
    return (base_pts / attempt) * hint_penalty_factor(asks, ask_levels if isinstance(ask_levels, list) else None)


def compute_skill_metrics(skill_entry: dict[str, Any]) -> tuple[float, float, float, bool]:
    """1技能の (初回要件達成率, 初回自力達成率, 習熟度, 確認済みフラグ) を厳密計算する。
    - 穴埋め用(fill) 最大40% ＋ 一から書く用(scratch) 最大60%
    - 各項目: 動作85点＋コード品質15点 × (1/回数) × 質問減衰
    - 別日の一から達成（定着確認）までは上限 85.0%
    """
    items: dict[str, Any] = skill_entry.get("items") or {}
    if not items:
        base = skill_entry.get("baseline")
        if isinstance(base, dict):
            return (
                float(base.get("first_req", 0.0)),
                float(base.get("first_self", 0.0)),
                float(base.get("proficiency", 0.0)),
                True,
            )
        return (0.0, 0.0, 0.0, False)

    n = len(items)
    first_req_sum = sum(100.0 for it in items.values() if it.get("first_req"))
    first_self_sum = sum(100.0 for it in items.values() if it.get("first_self"))

    fill_items = [it for k, it in items.items() if (it.get("format") or ("fill" if "_fill." in k else "scratch")) == "fill"]
    scratch_items = [it for k, it in items.items() if (it.get("format") or ("fill" if "_fill." in k else "scratch")) != "fill"]

    fill_avg = sum(_item_score(it) for it in fill_items) / len(fill_items) if fill_items else 0.0
    scratch_avg = sum(_item_score(it) for it in scratch_items) / len(scratch_items) if scratch_items else 0.0
    raw_prof = fill_avg * 0.40 + scratch_avg * 0.60

    # 別日の一から達成（定着確認）があるか判定
    achieved_dates = sorted(
        str(it.get("achieved_date"))
        for it in items.values()
        if it.get("first_achieved_attempt") and it.get("achieved_date")
    )
    first_date = skill_entry.get("first_learned_date") or (achieved_dates[0] if achieved_dates else "")
    has_later_scratch = any(
        it.get("first_achieved_attempt")
        and (it.get("format") or ("fill" if "_fill." in k else "scratch")) != "fill"
        and it.get("achieved_date")
        and first_date
        and str(it.get("achieved_date")) > str(first_date)
        for k, it in items.items()
    )
    if not has_later_scratch and not skill_entry.get("retention_verified"):
        raw_prof = min(raw_prof, 85.0)

    return (first_req_sum / n, first_self_sum / n, raw_prof, True)


def compute_tables_from_state(
    state: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """固定スキルマップ（未着手=0.0%を含む）と段階別重みで厳密計算する。"""
    skills: dict[str, Any] = state.get("skills") or {}
    summary_rows: list[dict[str, Any]] = []
    stage_rows: list[dict[str, Any]] = []
    counts: dict[str, int] = {}

    for lang in LANGUAGES:
        lang_skills = [s for s in skills.values() if s.get("lang") == lang]
        confirmed_count = sum(1 for s in lang_skills if compute_skill_metrics(s)[3])
        counts[lang] = confirmed_count

        row: dict[str, Any] = {"lang": lang}
        weighted_total = 0.0
        for stage in STAGES:
            st_skills = [s for s in lang_skills if s.get("stage") == stage]
            if st_skills:
                metrics = [compute_skill_metrics(s) for s in st_skills]
                confirmed_metrics = [m for m in metrics if m[3]]
                # 段階習熟度は未着手スキル(0.0%)も含めた全スキル平均
                st_prof = round1(sum(m[2] for m in metrics) / len(metrics))
                weighted_total += st_prof * STAGE_WEIGHTS[stage]
                row[stage] = format_pct(st_prof)
                if confirmed_metrics:
                    st_first_req = round1(sum(m[0] for m in confirmed_metrics) / len(confirmed_metrics))
                    st_first_self = round1(sum(m[1] for m in confirmed_metrics) / len(confirmed_metrics))
                    stage_rows.append(
                        {
                            "lang": lang,
                            "stage": stage,
                            "first_req": format_pct(st_first_req),
                            "first_self": format_pct(st_first_self),
                            "proficiency": format_pct(st_prof),
                        }
                    )
                else:
                    stage_rows.append(
                        {
                            "lang": lang,
                            "stage": stage,
                            "first_req": "未確認",
                            "first_self": "未確認",
                            "proficiency": "0.0%",
                        }
                    )
            else:
                row[stage] = "0.0%"
                stage_rows.append(
                    {
                        "lang": lang,
                        "stage": stage,
                        "first_req": "未確認",
                        "first_self": "未確認",
                        "proficiency": "0.0%",
                    }
                )
        row["overall"] = format_pct(round1(weighted_total))
        summary_rows.append(row)

    return summary_rows, stage_rows, counts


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
    attempt_count: int = 1,
    ask_levels: list[str] | None = None,
) -> dict[str, Any]:
    """AIで技能分類のみ行い、数値集計はPythonの厳密計算で PROFICIENCY_LEVEL.md と README.md を更新する。"""
    status_label = str(grade_result.get("statusText") or grade_result.get("status") or "")
    if (
        grade_result.get("ungradable")
        or status_label.startswith("判定不可")
        or not str(context.get("exercise_md") or "").strip()
    ):
        return {
            "ok": True,
            "skipped": True,
            "message": "問題文がなく判定不可のため、習熟度は変更しませんでした。",
            "updated_files": [],
            "diffs": [],
        }

    prof_path = REPO_ROOT / "PROFICIENCY_LEVEL.md"
    readme_path = REPO_ROOT / "README.md"
    if not prof_path.is_file():
        raise RuntimeError("PROFICIENCY_LEVEL.md が見つかりません。")

    prof_text = prof_path.read_text(encoding="utf-8")
    state = load_proficiency_state(prof_text)
    before_table = parse_summary_table(prof_text)

    model = str(context.get("model") or "").strip()

    existing_skills = [
        {"lang": s["lang"], "stage": s["stage"], "skill": s["skill"]}
        for s in state.get("skills", {}).values()
    ]

    user_content = (
        f"## 既存スキル一覧\n"
        f"```json\n{json.dumps(existing_skills, ensure_ascii=False)}\n```\n\n"
        f"## 今回の採点対象\n"
        f"- ファイル: {context['relative_path']}（{context['exercise_format']}）\n"
        f"- 採点回数: {attempt_count}回目\n"
        f"- 質問回数: {ask_count}回\n\n"
        f"## 採点結果\n"
        f"```json\n{json.dumps(grade_result, ensure_ascii=False, indent=2)}\n```\n\n"
        f"## 問題文\n"
        f"{context['exercise_md'][:3500]}\n"
    )

    classified = call_llm_json(
        model=model,
        system_parts=[PROFICIENCY_CLASSIFY_PROMPT],
        messages=[{"role": "user", "content": user_content}],
    )

    records = classified.get("records") or []
    history_summary = str(classified.get("history_summary") or grade_result.get("summary") or "").strip()

    skills_map: dict[str, Any] = state.setdefault("skills", {})
    touched_skills: list[tuple[str, float]] = []

    today_str = datetime.now().strftime("%Y-%m-%d")
    quality_score = grade_result.get("code_quality_score")
    try:
        quality_val = max(0, min(15, int(quality_score))) if quality_score is not None else 10
    except Exception:
        quality_val = 10
    fmt_key = context.get("format_key", "scratch")
    clean_ask_levels = [str(x) for x in (ask_levels or []) if str(x) in HINT_LEVEL_PENALTY]

    for rec in records:
        lang = str(rec.get("lang", "")).strip()
        stage = str(rec.get("stage", "")).strip()
        skill = str(rec.get("skill", "")).strip()
        item_key = str(rec.get("item_key", "")).strip() or "全体"
        is_correct = bool(rec.get("is_correct", False))
        if lang not in LANGUAGES or stage not in STAGES or not skill:
            continue

        skill_id = f"{lang}::{stage}::{skill}"
        if skill_id not in skills_map:
            skills_map[skill_id] = {
                "lang": lang,
                "stage": stage,
                "skill": skill,
                "items": {},
            }
        skill_entry = skills_map[skill_id]
        prev_prof = round1(compute_skill_metrics(skill_entry)[2])

        if is_correct and not skill_entry.get("first_learned_date"):
            skill_entry["first_learned_date"] = today_str

        full_item_id = f"{context['relative_path']}::{item_key}"
        items_dict: dict[str, Any] = skill_entry.setdefault("items", {})
        existing_item = items_dict.get(full_item_id)

        if existing_item is None:
            items_dict[full_item_id] = {
                "format": fmt_key,
                "first_req": is_correct if attempt_count == 1 else False,
                "first_self": (is_correct and ask_count == 0) if attempt_count == 1 else False,
                "first_achieved_attempt": attempt_count if is_correct else None,
                "ask_count_on_achieve": ask_count if is_correct else 0,
                "ask_levels_on_achieve": clean_ask_levels if is_correct else [],
                "code_quality_score": quality_val if is_correct else 0,
                "achieved_date": today_str if is_correct else None,
            }
        else:
            existing_item["format"] = fmt_key
            # まだ達成していない項目が今回の再回答で達成できた場合のみ、最初の達成回数等を記録
            if is_correct and existing_item.get("first_achieved_attempt") is None:
                existing_item["first_achieved_attempt"] = attempt_count
                existing_item["ask_count_on_achieve"] = ask_count
                existing_item["ask_levels_on_achieve"] = clean_ask_levels
                existing_item["code_quality_score"] = quality_val
                existing_item["achieved_date"] = today_str
            elif is_correct:
                # 既に達成済みの項目でもコード品質が改善した場合は反映
                existing_item["code_quality_score"] = max(int(existing_item.get("code_quality_score", 0) or 0), quality_val)

        if not any(s_id == skill_id for s_id, _ in touched_skills):
            touched_skills.append((skill_id, prev_prof))

    # 状態ファイルを保存
    PROFICIENCY_STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    summary_rows, stage_rows, counts = compute_tables_from_state(state)
    diffs = compute_summary_diffs(before_table, summary_rows)
    new_table = build_summary_table_markdown(summary_rows)

    updated_prof = replace_summary_table(prof_text, new_table)
    updated_prof = re.sub(
        r"現在の集計はHTML \d+項目、CSS \d+項目、Python \d+項目です。",
        f"現在の集計はHTML {counts['HTML']}項目、CSS {counts['CSS']}項目、Python {counts['Python']}項目です。",
        updated_prof,
        count=1,
    )
    updated_prof = update_stage_rows(updated_prof, stage_rows)

    # 学習履歴の追記文をPythonで正確に生成
    history_lines: list[str] = []
    for skill_id, prev_prof in touched_skills:
        s_entry = skills_map[skill_id]
        _, _, new_prof, _ = compute_skill_metrics(s_entry)
        new_prof_r = round1(new_prof)
        delta = round1(new_prof_r - prev_prof)
        if delta > 0:
            delta_str = f"↑ +{delta:.1f}pt"
        elif delta < 0:
            delta_str = f"↓ {delta:.1f}pt"
        else:
            delta_str = "→ 0.0pt"
        history_lines.append(
            f"- **{s_entry['lang']}（{s_entry['stage']}）・{s_entry['skill']}**　"
            f"{new_prof_r:.1f}%（{delta_str} / {attempt_count}回目）\n\n"
            f"  {history_summary} [{context['exercise_format']}]({context['relative_path']})"
        )

    if history_lines:
        updated_prof = append_proficiency_history(updated_prof, "\n\n".join(history_lines))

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

    touched_names = ", ".join(
        f"{skills_map[s_id]['lang']}({skills_map[s_id]['skill']})" for s_id, _ in touched_skills
    )
    message = (
        f"{touched_names} の習熟度を厳密計算で更新しました（{attempt_count}回目）。"
        if touched_names
        else "習熟度を更新しました。"
    )

    return {
        "ok": True,
        "message": message,
        "updated_files": updated_files,
        "summary_table": summary_rows,
        "diffs": diffs,
    }


def list_non_html_exercises() -> list[dict[str, Any]]:
    """Python / JS フォルダ配下の課題ファイル一覧を返す。"""
    groups: list[dict[str, Any]] = []
    for lang_dir_name, exts in [("Python", {".py"}), ("JS", {".js", ".mjs", ".ts"})]:
        lang_dir = REPO_ROOT / lang_dir_name
        if not lang_dir.is_dir():
            continue
        date_dirs = sorted(
            [d for d in lang_dir.iterdir() if d.is_dir() and not d.name.startswith(".")],
            key=lambda p: p.name,
            reverse=True,
        )
        for d in date_dirs:
            files = sorted(
                [
                    f
                    for f in d.iterdir()
                    if f.is_file() and f.suffix.lower() in exts and not f.name.startswith(".")
                ],
                key=lambda p: p.name,
            )
            if not files:
                continue
            groups.append(
                {
                    "lang": lang_dir_name,
                    "folder": d.name,
                    "files": [
                        {
                            "name": f.name,
                            "path": "/" + f.relative_to(REPO_ROOT).as_posix(),
                        }
                        for f in files
                    ],
                }
            )
    return groups


def run_code_file(target_path: Path, stdin_text: str) -> dict[str, Any]:
    """Python / JS ファイルをタイムアウト付きで安全に実行する。"""
    suffix = target_path.suffix.lower()
    if suffix == ".py":
        cmd = [sys.executable, str(target_path)]
    elif suffix in {".js", ".mjs"}:
        cmd = ["node", str(target_path)]
    else:
        raise RuntimeError(f"実行に対応していない拡張子です: {suffix}")

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    try:
        proc = subprocess.run(
            cmd,
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(target_path.parent),
            env=env,
            timeout=5,
        )
        return {
            "ok": True,
            "returncode": proc.returncode,
            "stdin": stdin_text,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
        }
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "returncode": -1,
            "stdin": stdin_text,
            "stdout": "",
            "stderr": "タイムアウト（5秒超過）: input() がある場合は上の標準入力欄に入力値を入れて実行してください。",
        }
    except FileNotFoundError as e:
        raise RuntimeError(f"実行ランタイムが見つかりません: {e}") from e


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
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in {"/", "/index.html"}:
            dash_path = REPO_ROOT / "tools" / "dashboard.html"
            if not dash_path.is_file():
                self._send_json(404, {"error": "dashboard.html が見つかりません。"})
                return
            body = dash_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/files":
            self._send_json(200, {"ok": True, "groups": list_non_html_exercises()})
            return

        if parsed.path == "/api/user-status":
            self._send_json(200, {"ok": True, "status": load_user_status()})
            return

        if parsed.path == "/api/health":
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

        if parsed.path == "/api/exercise":
            params = urllib.parse.parse_qs(parsed.query)
            page_path = (params.get("pagePath") or [""])[0]
            target_path = resolve_repo_file(page_path)
            if not target_path:
                self._send_json(400, {"error": f"対象ファイルが見つかりません: {page_path}"})
                return
            context = collect_exercise_context(target_path)
            preview_path = target_path.parent / "preview" / target_path.name
            preview_href = f"preview/{target_path.name}" if preview_path.is_file() else ""
            self._send_json(
                200,
                {
                    "ok": True,
                    "exercise_md": context["exercise_md"],
                    "code": context["code"],
                    "model": context["model"],
                    "exercise_format": context["exercise_format"],
                    "preview_href": preview_href,
                },
            )
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        if self.path not in {"/api/grade", "/api/ask", "/api/update-proficiency", "/api/run", "/api/user-status"}:
            self._send_json(404, {"error": "Not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8")
            req_data = json.loads(raw_body)
        except Exception as e:
            self._send_json(400, {"error": f"リクエストの解析に失敗しました: {e}"})
            return

        if self.path == "/api/user-status":
            try:
                updated = save_user_status(req_data if isinstance(req_data, dict) else {})
                self._send_json(200, {"ok": True, "status": updated})
            except Exception as e:
                self._send_json(500, {"error": str(e)})
            return

        page_path = str(req_data.get("pagePath", ""))
        computed_styles = req_data.get("computedStyles", [])
        if not isinstance(computed_styles, list):
            computed_styles = []
        run_output = req_data.get("runOutput")
        if not isinstance(run_output, dict):
            run_output = None

        target_path = resolve_repo_file(page_path)
        if not target_path:
            self._send_json(400, {"error": f"対象ファイルが見つかりません: {page_path}"})
            return

        try:
            if self.path == "/api/run":
                stdin_text = str(req_data.get("stdin", ""))
                result = run_code_file(target_path, stdin_text)
                self._send_json(200, result)
                return

            context = collect_exercise_context(target_path)
            if self.path == "/api/grade":
                result = call_azure_openai(context, computed_styles, run_output=run_output)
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
                result = call_azure_openai_ask(
                    context, computed_styles, question, history, last_grade, run_output=run_output
                )
            else:
                grade_result = req_data.get("gradeResult")
                if not isinstance(grade_result, dict):
                    self._send_json(400, {"error": "先に「答え合わせを依頼」を実行してください。"})
                    return
                ask_count = int(req_data.get("askCount", 0) or 0)
                attempt_count = max(1, int(req_data.get("attemptCount", 1) or 1))
                ask_levels = req_data.get("askLevels")
                if not isinstance(ask_levels, list):
                    ask_levels = None
                result = update_proficiency_files(
                    context, grade_result, ask_count, attempt_count, ask_levels=ask_levels
                )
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
    url = f"http://127.0.0.1:{port}/"
    print(f"AI採点サーバーを起動しました: {url}")
    print(f"HTML/CSS モデル: {os.environ.get('AZURE_OPENAI_MODEL_HTML_CSS', 'gpt-6-luna')}")
    print(f"その他言語モデル: {os.environ.get('AZURE_OPENAI_MODEL_OTHER', 'claude-haiku-5-5')}")
    print("終了するには Ctrl+C を押してください。")

    open_browser = os.environ.get("GRADER_OPEN_BROWSER", "1").strip().lower() not in {"0", "false", "no"}
    if open_browser and "--no-browser" not in sys.argv:
        threading.Timer(0.5, webbrowser.open, args=[url]).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nサーバーを終了しました。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
