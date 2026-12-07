#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地「网页习题搜答案」服务
==========================

作用：
  1. 接收网页脚本（Tampermonkey 用户脚本）发来的题目；
  2. 到百度 / 必应搜索题目，抽取「答案」；
  3. 把答案、置信度和来源链接返回给网页脚本；
  4. 本地缓存答过的题，支持人工纠错后记住正确答案。

用法：
  python server.py                         启动服务（默认 http://127.0.0.1:8765）
  python server.py --port 9000             换端口
  python server.py --ask "题目" --options "A.人民|B.公民"   命令行问一道题
  python server.py --selftest              运行离线解析自检

依赖：Python 3.9+，仅标准库；联网搜索优先用系统 curl，找不到时退回 urllib。
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CACHE_FILE = DATA_DIR / "cache.json"
CONFIG_FILE = BASE_DIR / "config.json"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

DEFAULT_CONFIG = {
    "host": "127.0.0.1",
    "port": 8765,
    "engines": ["baidu", "sogou", "360", "bing"],
    # 可选：接入任意 OpenAI 兼容接口（DeepSeek / 通义 / 本地 Ollama 等）
    # 填好后会自动优先使用大模型作答，失败时仍走网页搜索。
    "llm": {
        "enabled": True,
        "provider": "auto",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "account_model": "deepseek-flash",
        "api_key": "",
        "timeout": 40,
        "mode": "fallback",
        "min_confidence": 0.7,
    },
}

# --------------------------------------------------------------------------
# 通用小工具
# --------------------------------------------------------------------------

_WS_RE = re.compile(r"[\s\u3000\xa0]+")


def norm_space(text: str) -> str:
    return _WS_RE.sub(" ", text or "").strip()


def norm_letter(ch: str) -> str:
    """全角字母转半角。"""
    code = ord(ch)
    if 0xFF21 <= code <= 0xFF3A:  # Ａ-Ｚ
        return chr(code - 0xFF21 + ord("A"))
    return ch


def strip_tags(fragment: str) -> str:
    fragment = re.sub(r"<script[\s\S]*?</script>", " ", fragment, flags=re.I)
    fragment = re.sub(r"<style[\s\S]*?</style>", " ", fragment, flags=re.I)
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    return norm_space(html_lib.unescape(fragment))


def short(text: str, limit: int = 120) -> str:
    text = norm_space(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --------------------------------------------------------------------------
# 抓网页
# --------------------------------------------------------------------------

def _fetch_urllib(url: str, timeout: int) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _fetch_curl(url: str, timeout: int) -> bytes:
    curl = shutil.which("curl.exe") or shutil.which("curl")
    if not curl:
        raise RuntimeError("系统里找不到 curl")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cookie_file = DATA_DIR / "cookies.txt"
    cmd = [
        curl,
        "-sS",
        "-L",
        "--compressed",
        "--max-time",
        str(timeout),
        "-A",
        UA,
        "-H",
        "Accept-Language: zh-CN,zh;q=0.9,en;q=0.6",
        "-c",
        str(cookie_file),
        "-b",
        str(cookie_file),
        url,
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=timeout + 5)
    if proc.returncode != 0:
        raise RuntimeError("curl 失败: " + proc.stderr.decode("utf-8", "ignore")[:200])
    return proc.stdout


def fetch_bytes(url: str, timeout: int = 20) -> bytes:
    """先用 urllib，失败再用 curl（部分站点会拒绝 Python 的 TLS 指纹）。"""
    first_error: Exception | None = None
    try:
        return _fetch_urllib(url, timeout)
    except Exception as exc:  # noqa: BLE001
        first_error = exc
    try:
        return _fetch_curl(url, timeout)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"抓取失败: {first_error}; 备用方式: {exc}") from exc


def decode_html(raw: bytes) -> str:
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


class _TextParser(HTMLParser):
    """把 HTML 变成带换行的纯文本（跳过脚本/样式）。"""

    SKIP = {"script", "style", "noscript", "template", "svg"}
    BLOCK = {
        "p", "div", "br", "li", "tr", "td", "th", "section", "article",
        "header", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "table",
        "ul", "ol", "dl", "dt", "dd", "blockquote", "pre", "form",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip_depth += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._skip_depth == 0:
            self.parts.append(data)

    def text(self) -> str:
        raw = "".join(self.parts)
        raw = raw.replace("\r", "\n")
        raw = re.sub(r"[ \t\f\v]+", " ", raw)
        raw = re.sub(r"\n\s*\n+", "\n", raw)
        return raw.strip()


def html_to_text(html: str) -> str:
    parser = _TextParser()
    try:
        parser.feed(html)
    except Exception:  # noqa: BLE001
        # 极端畸形页面退回正则
        return strip_tags(html)
    return parser.text()


def extract_h3_links(html: str) -> list[dict]:
    """粗略提取搜索结果的标题和链接。"""
    out: list[dict] = []
    seen: set[str] = set()
    for match in re.finditer(r"<h3[^>]*>([\s\S]*?)</h3>", html, flags=re.I):
        inner = match.group(1)
        title = strip_tags(inner)
        href_match = re.search(r'href="([^"]+)"', inner, flags=re.I)
        if not title or len(title) < 4:
            continue
        url = html_lib.unescape(href_match.group(1)) if href_match else ""
        if url.startswith("/"):
            url = "https://www.baidu.com" + url
        if title in seen:
            continue
        seen.add(title)
        out.append({"title": short(title, 80), "url": url})
        if len(out) >= 8:
            break
    return out


# --------------------------------------------------------------------------
# 搜索引擎
# --------------------------------------------------------------------------

class EngineError(RuntimeError):
    pass


# 同一引擎的最小请求间隔，避免连续请求触发验证码
_ENGINE_LOCK = threading.Lock()
_ENGINE_LAST: dict[str, float] = {}
_ENGINE_BLOCK: dict[str, float] = {}
_ENGINE_MIN_INTERVAL = 1.2


def engine_guard(engine: str) -> None:
    now = time.time()
    blocked_until = _ENGINE_BLOCK.get(engine, 0)
    if blocked_until > now:
        raise EngineError(f"{engine} 触发了网站验证，暂停 {int(blocked_until - now)} 秒")
    with _ENGINE_LOCK:
        slot = max(now, _ENGINE_LAST.get(engine, 0) + _ENGINE_MIN_INTERVAL)
        _ENGINE_LAST[engine] = slot
    wait = slot - now
    if wait > 0:
        time.sleep(wait)


def engine_block(engine: str, seconds: int) -> None:
    _ENGINE_BLOCK[engine] = time.time() + seconds


def _html_search(engine: str, url: str, timeout: int, blocked_markers: tuple[str, ...]) -> dict:
    engine_guard(engine)
    raw = fetch_bytes(url, timeout)
    page = decode_html(raw)
    text = html_to_text(page)
    if any(marker in text for marker in blocked_markers):
        engine_block(engine, 180)
        raise EngineError(f"{engine} 返回了验证/拦截页面，已暂停该搜索源 3 分钟")
    if len(text) < 300:
        raise EngineError(f"{engine} 结果页内容过少，稍后再试")
    return {
        "engine": engine,
        "query": url,
        "text": text[:40000],
        "sources": extract_h3_links(page),
    }


def search_baidu(query: str, timeout: int = 10) -> dict:
    # 移动版通常不触发验证码，桌面版作为补充
    mobile = "https://m.baidu.com/s?" + urllib.parse.urlencode({"word": query})
    try:
        result = _html_search(
            "baidu", mobile, min(8, timeout), ("百度安全验证", "访问过于频繁", "请输入验证码")
        )
        if len(result["text"]) > 800:
            return result
    except EngineError as exc:
        if "验证" in str(exc):
            raise
    url = "https://www.baidu.com/s?" + urllib.parse.urlencode({"wd": query, "rn": 10})
    return _html_search(
        "baidu", url, timeout, ("百度安全验证", "访问过于频繁", "请输入验证码")
    )


def search_sogou(query: str, timeout: int = 10) -> dict:
    # 搜狗移动版结果更完整，桌面版容易弹验证码
    q = query[:40]
    url = "https://wap.sogou.com/web/searchList.jsp?" + urllib.parse.urlencode({"keyword": q})
    return _html_search(
        "sogou", url, timeout, ("请输入验证码", "访问过于频繁", "系统检测到", "用户您好，我们的系统")
    )


def search_360(query: str, timeout: int = 10) -> dict:
    desktop = "https://www.so.com/s?" + urllib.parse.urlencode({"q": query, "pn": 1})
    try:
        return _html_search("360", desktop, timeout, ("访问验证", "请输入验证码", "网络繁忙"))
    except EngineError as exc:
        if "验证" in str(exc):
            raise
    mobile = "https://m.so.com/s?" + urllib.parse.urlencode({"q": query})
    return _html_search("360", mobile, timeout, ("访问验证", "请输入验证码", "网络繁忙"))


def search_bing(query: str, timeout: int = 10) -> dict:
    # RSS 版本结构稳定、无需解析复杂 HTML
    engine_guard("bing")
    url = "https://cn.bing.com/search?" + urllib.parse.urlencode(
        {"q": query, "format": "rss", "mkt": "zh-CN"}
    )
    raw = fetch_bytes(url, timeout)
    root = ET.fromstring(raw)
    items = root.findall(".//item")
    if not items:
        raise EngineError("必应没有返回结果")
    texts: list[str] = []
    sources: list[dict] = []
    for item in items[:10]:
        title = norm_space(item.findtext("title") or "")
        desc = strip_tags(item.findtext("description") or "")
        link = norm_space(item.findtext("link") or "")
        if title:
            sources.append({"title": short(title, 80), "url": link})
        if title or desc:
            texts.append(f"{title}\n{desc}")
    return {
        "engine": "bing",
        "query": query,
        "text": "\n\n".join(texts)[:30000],
        "sources": sources,
    }


ENGINES = {
    "baidu": search_baidu,
    "sogou": search_sogou,
    "360": search_360,
    "bing": search_bing,
}


# --------------------------------------------------------------------------
# 答案解析
# --------------------------------------------------------------------------

# 「正确答案：B」「答案：A、C」「故选D」等
ANSWER_LETTER_RE = re.compile(
    r"(?:正确答案|参考答案|标准答案|答案|正解|故选|应选|本题选|此题选)"
    r"\s*(?:应该|应|是|为|选|选择|[:：])?\s*"
    r"([A-HＡ-Ｈ](?:\s*[、,，/／和与及]?\s*[A-HＡ-Ｈ]){0,5})"
)

# 「答案：正确」「答案：错误」
ANSWER_JUDGE_RE = re.compile(
    r"(?:正确答案|参考答案|标准答案|答案|正解)"
    r"\s*(?:应该|应|是|为|选|[:：])?\s*"
    r"[:：]?\s*(正确|错误|对|错|√|×|✔|✘|不对)"
)

# 「答案：人民」这类直接给选项文字的
ANSWER_TEXT_RE = re.compile(
    r"(?:正确答案|参考答案|标准答案|答案|正解)"
    r"\s*(?:应该|应|是|为|选|选择|[:：])?\s*"
    r"[:：]?\s*([\u4e00-\u9fa5A-Za-z0-9《》()（）\"“”\-—]{2,30})"
)

# 解析里的「A.人民」「Ｂ、公民」
OPTION_ENUM_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-HＡ-Ｈ])\s*[.、．:：]\s*([^\s，。；;]{1,40})"
)


def normalize_options(options) -> list[dict]:
    """接受 [{'label','text'}] 或 ['A.人民', ...]，输出规范列表。"""
    out: list[dict] = []
    for idx, item in enumerate(options or []):
        if isinstance(item, dict):
            label = norm_letter(str(item.get("label") or "")).strip().upper()
            text = norm_space(str(item.get("text") or ""))
        else:
            raw = norm_space(str(item))
            match = re.match(r"^([A-Ha-hＡ-Ｈ])\s*[.、．:：]?\s*(.*)$", raw)
            if match:
                label = norm_letter(match.group(1)).upper()
                text = norm_space(match.group(2))
            else:
                label = chr(ord("A") + idx)
                text = raw
        if not label:
            label = chr(ord("A") + idx)
        if text:
            out.append({"label": label, "text": text})
    return out


def parse_options_text(raw: str) -> list[dict]:
    """把 'A.人民|B.公民|C.人民代表大会' 或每行一个的文本拆成选项。"""
    if not raw:
        return []
    parts = re.split(r"[|\n]+", raw)
    options: list[dict] = []
    for idx, part in enumerate(p for p in parts if p.strip()):
        part = part.strip()
        match = re.match(r"^([A-Ha-hＡ-Ｈ])\s*[.、．:：]?\s*(.*)$", part)
        if match:
            options.append(
                {"label": norm_letter(match.group(1)).upper(), "text": match.group(2).strip()}
            )
        else:
            options.append({"label": chr(ord("A") + idx), "text": part})
    return options


def option_similarity(a: str, b: str) -> float:
    a = norm_space(a)
    b = norm_space(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if len(a) >= 3 and len(b) >= 3 and (a in b or b in a):
        return 0.9
    common = len(set(a) & set(b))
    return common / max(len(set(a)), len(set(b)), 1)


def find_option_lists(text: str) -> list[dict]:
    """
    在文本里找出「A.人民 B.公民 C.…」这种选项清单。
    返回 [{pos, mapping:{'A':'人民',...}}]
    """
    lists: list[dict] = []
    # 按行找，避免跨题串行
    offset = 0
    for line in text.split("\n"):
        stripped = line.strip()
        if len(stripped) < 6:
            offset += len(line) + 1
            continue
        matches = list(OPTION_ENUM_RE.finditer(stripped))
        if len(matches) >= 2:
            mapping: dict[str, str] = {}
            last_idx = -1
            for match in matches:
                letter = norm_letter(match.group(1)).upper()
                idx = ord(letter) - ord("A")
                if idx <= last_idx:
                    continue
                value = match.group(2).strip(" ，。；;、")
                if not value:
                    continue
                mapping[letter] = value
                last_idx = idx
            if len(mapping) >= 2:
                lists.append({"pos": offset + matches[0].start(), "mapping": mapping})
        offset += len(line) + 1
    return lists


def pick_mapping(option_lists: list[dict], options: list[dict], center: int) -> dict[str, str]:
    """挑选与题目选项最吻合、距离答案位置最近的一份选项清单。"""
    best: dict[str, str] = {}
    best_score = -1.0
    for item in option_lists:
        mapping = item["mapping"]
        overlap = 0.0
        for label, text in mapping.items():
            for option in options:
                sim = option_similarity(text, option["text"])
                if sim > 0.75:
                    overlap += sim
                    break
        distance = abs(item["pos"] - center)
        score = overlap + max(0.0, 1.0 - distance / 6000.0)
        if score > best_score:
            best_score = score
            best = mapping
    return best


def clean_question(question: str) -> str:
    text = norm_space(question)
    text = re.sub(r"^[（(]?\d+[.、．)）]\s*", "", text)
    text = re.sub(r"^[（(]?(单选题|多选题|判断题|单项选择题|多项选择题|不定项选择题)[)）]?\s*", "", text)
    text = re.sub(r"[（(]\s*[）)]", "（ ）", text)
    return text.strip()


def build_queries(question: str, options: list[dict], qtype: str) -> list[str]:
    clean = clean_question(question)
    core = clean[:140]
    queries = [f"{core} 答案"]
    if len(core) > 46:
        # 长题干取最后一句，通常信息量最大
        tail = re.split(r"[。！？?；;]", core)
        tail = [t for t in tail if len(t) >= 8]
        if tail:
            queries.append(f"{clean_question(tail[-1])[:100]} 正确答案")
    else:
        queries.append(f"{core} 正确答案")
    if qtype in ("多选", "判断") and options:
        queries.append(core[:80] + " " + " ".join(o["text"][:12] for o in options[:5]) + " 答案")
    # 去重且限制条数
    seen: set[str] = set()
    out: list[str] = []
    for q in queries:
        q = norm_space(q)
        if q and q not in seen:
            seen.add(q)
            out.append(q)
    return out[:3]


_NON_WORD_RE = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)


def _bigrams(text: str) -> set[str]:
    cleaned = _NON_WORD_RE.sub("", text or "").lower()
    return {cleaned[i: i + 2] for i in range(len(cleaned) - 1)}


def context_support(question: str, option_text: str, text: str, qb: set[str]) -> tuple[float, int]:
    """
    判断选项是不是紧跟在题干之后（填空题的答案通常如此）。
    只看选项所在分句前面的文字，避免把下一句里碰巧出现的词算成答案。
    返回 (最高匹配度, 出现次数)。
    """
    best = 0.0
    count = 0
    start = 0
    while count < 80:
        index = text.find(option_text, start)
        if index < 0:
            break
        count += 1
        start = index + len(option_text)
        # 跳过选项清单里的“A.人民”，那不是结论
        if re.search(r"[A-HＡ-Ｈ]\s*[.、．:：]\s*$", text[max(0, index - 4): index]):
            continue
        left = text[max(0, index - 80): index]
        left = re.split(r"[。！？!?；;\n]", left)[-1].strip()
        if len(left) < 4 or not qb:
            continue
        coverage = len(qb & _bigrams(left)) / len(qb)
        if coverage > best:
            best = coverage
    return best, count


def analyze(question: str, options: list[dict], qtype: str, corpus: str) -> dict:
    """从搜索到的文本里推断答案。"""
    text = corpus.replace("\u3000", " ").replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = clean_corpus(text)
    if not options:
        return {"answer": [], "confidence": 0.0, "score_map": {}, "notes": ["没有选项，无法判断"]}

    option_lists = find_option_lists(text)
    scores: dict[str, float] = {o["label"]: 0.0 for o in options}
    hits: list[dict] = []
    notes: list[str] = []

    def add(label: str, points: float, why: str) -> None:
        if label in scores:
            scores[label] += points
            hits.append({"label": label, "points": points, "why": why})

    def match_text(phrase: str, points: float, why: str) -> bool:
        phrase = norm_space(phrase).strip(" ，。；;、")
        if not phrase:
            return False
        best_label = None
        best_sim = 0.0
        for option in options:
            sim = option_similarity(phrase, option["text"])
            if sim > best_sim:
                best_sim = sim
                best_label = option["label"]
        if best_sim >= 0.78:
            # 精确/包含匹配权重高，部分重合打折
            add(best_label, points * (1.0 if best_sim >= 0.95 else 0.75), why)
            return True
        return False

    # 1) 逐个答案标记分析
    for match in ANSWER_LETTER_RE.finditer(text):
        token = "".join(norm_letter(c) for c in match.group(1) if c.strip())
        letters = list(dict.fromkeys(token))
        if not letters:
            continue
        window_start = max(0, match.start() - 120)
        window = text[window_start: match.end() + 220]
        mapping = pick_mapping(option_lists, options, match.start())
        mapped = 0
        for letter in letters:
            source_text = mapping.get(letter)
            if source_text and match_text(source_text, 7.0, f"答案字母 {letter} 对应选项“{source_text}”"):
                mapped += 1
            else:
                add(letter, 2.5, f"答案字母 {letter}（未能核对选项顺序）")
        # 答案标记后紧跟的选项文字
        after = text[match.end(): match.end() + 60]
        for option in options:
            if len(option["text"]) >= 2 and option["text"] in after:
                add(option["label"], 5.0, f"答案后紧跟“{option['text']}”")
        if mapped:
            notes.append(f"找到 {mapped} 个可核对的答案字母")

    # 2) 判断题答案
    for match in ANSWER_JUDGE_RE.finditer(text):
        word = match.group(1)
        yes = word in ("正确", "对", "√", "✔")
        no = word in ("错误", "错", "×", "✘", "不对")
        if not (yes or no):
            continue
        for option in options:
            ot = option["text"]
            if yes and re.search(r"正确|对|√|✔|是", ot):
                add(option["label"], 7.0, "判断题答案：正确")
            elif no and re.search(r"错误|错|×|✘|否|不对", ot):
                add(option["label"], 7.0, "判断题答案：错误")

    # 3) 「答案：人民」这类文字答案
    for match in ANSWER_TEXT_RE.finditer(text):
        match_text(match.group(1), 6.0, "答案直接给出文字")

    # 4) 选项出现在与题干高度相似的句子里（比纯词频可靠）
    qb = _bigrams(clean_question(question))
    for option in options:
        ot = option["text"]
        if len(ot) < 2:
            continue
        best_cov, count = context_support(question, ot, text, qb)
        if best_cov >= 0.5:
            add(
                option["label"],
                4.5 * best_cov,
                f"出现在与题干相似的语句中（匹配度 {best_cov:.0%}）",
            )
        # 5) 全文出现频次（弱信号）
        if count and len(ot) >= 3:
            add(option["label"], min(1.2, count * 0.12), f"全文出现 {count} 次")

    # 汇总
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    top_label, top_score = ranked[0] if ranked else ("", 0.0)
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0

    answer: list[str] = []
    confidence = 0.0
    # 证据太弱时宁可返回空，也不瞎猜
    if top_score >= 3.5:
        if qtype == "多选":
            multi = [label for label, score in ranked if score >= max(3.5, top_score * 0.6)]
            if len(multi) >= 2:
                answer = sorted(multi)
        else:
            answer = [top_label]
        if answer:
            confidence = min(0.97, 0.25 + top_score / 12.0)
            if second_score > 0 and second_score >= top_score * 0.8:
                confidence *= 0.72
            if top_score < 4.5:
                confidence = min(confidence, 0.45)

    return {
        "answer": answer,
        "confidence": round(confidence, 2),
        "score_map": {k: round(v, 2) for k, v in ranked},
        "notes": notes,
        "ranking": [{"label": k, "score": round(v, 2)} for k, v in ranked],
    }


_RELATED_RE = re.compile(r"大家还在搜|相关搜索|其他人还搜|猜你想搜|为您推荐|AI正在分析|热门搜索|问过的人")


def clean_corpus(text: str) -> str:
    """去掉搜索结果页里的「相关搜索」等噪声，避免把推荐词当成答案线索。"""
    lines = text.split("\n")
    kept: list[str] = []
    skip = 0
    for line in lines:
        stripped = line.strip()
        if _RELATED_RE.search(stripped):
            skip = 10
            continue
        if skip > 0 and len(stripped) < 40:
            skip -= 1
            continue
        skip = 0
        kept.append(line)
    return "\n".join(kept)


def extract_snippets(corpus: str, options: list[dict] | None = None, limit: int = 4) -> list[str]:
    """挑出包含「答案」且有信息量的片段做证据展示。"""
    text = re.sub(r"\s+", " ", corpus)
    noisy = ("百度首页", "搜索设置", "登录体验", "AI正在分析", "为您推荐", "其他人还搜", "_360搜索", "百度搜索", "高级搜索")
    ranked: list[tuple[float, str]] = []
    seen: set[str] = set()
    for match in re.finditer(r"答案", text):
        start = max(0, match.start() - 60)
        end = min(len(text), match.end() + 100)
        frag = text[start:end].strip()
        if any(marker in frag for marker in noisy):
            continue
        key = frag[:30]
        if key in seen:
            continue
        seen.add(key)
        score = 0.0
        if re.search(r"答案\s*[:：]?\s*[A-HＡ-Ｈ]", frag):
            score += 3
        if re.search(r"正确答案|参考答案|标准答案", frag):
            score += 2
        if re.search(r"解析|正确|错误", frag):
            score += 1
        if options:
            score += sum(1 for option in options if len(option["text"]) >= 2 and option["text"] in frag)
        ranked.append((score, frag))
    ranked.sort(key=lambda item: (item[0], len(item[1])), reverse=True)
    return [frag for _, frag in ranked[:limit]]


# --------------------------------------------------------------------------
# 大模型（可选）
# --------------------------------------------------------------------------

DSH_HOME = Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))
DSH_CREDENTIALS = DSH_HOME / ".credentials.yaml"
DSH_MESSAGES_URL = "https://api.deepseek.com/anthropic/v1/messages"
DSH_MODELS_URL = "https://api.deepseek.com/models"


def dsh_account_token() -> str:
    """读取 DSH 登录后保存的账号令牌（仅本机使用，不写日志、不返回给页面）。"""
    try:
        text = DSH_CREDENTIALS.read_text(encoding="utf-8")
    except OSError:
        return ""
    match = re.search(
        r"token:\s*([^\s]+)\s*\n\s*issuer:\s*https://platform\.deepseek\.com", text
    )
    return match.group(1).strip() if match else ""


def llm_key(cfg: dict) -> str:
    if not cfg:
        return ""
    return (
        cfg.get("api_key")
        or os.environ.get("QUIZ_LLM_API_KEY")
        or os.environ.get("DEEPSEEK_API_KEY", "")
    )


def llm_provider(cfg: dict) -> str:
    """auto 时优先用 DSH 登录账号；填了 API Key 则用自定义接口。"""
    requested = str((cfg or {}).get("provider") or "auto").lower()
    if requested in ("account", "openai"):
        return requested
    if llm_key(cfg):
        return "openai"
    if dsh_account_token():
        return "account"
    return "openai"


def llm_ready(cfg: dict) -> bool:
    if not cfg or not cfg.get("enabled"):
        return False
    if llm_provider(cfg) == "account":
        return bool(dsh_account_token())
    return bool(llm_key(cfg) and cfg.get("base_url"))


def _llm_prompt(question: str, options: list[dict], qtype: str) -> str:
    option_lines = "\n".join(f"{o['label']}. {o['text']}" for o in options)
    return (
        "你是答题助手。请根据题目和选项，判断正确答案。\n"
        f"题型：{qtype or '未知'}\n题目：{question}\n选项：\n{option_lines}\n\n"
        "只输出 JSON，格式：{\"answer\":[\"A\"],\"reason\":\"简要理由\"}。"
        "多选题 answer 可包含多个字母；判断题按选项字母作答。"
    )


def _parse_llm_json(content: str) -> dict | None:
    match = re.search(r"\{[\s\S]*\}", content or "")
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    letters = [str(x).strip().upper() for x in parsed.get("answer", [])]
    letters = [norm_letter(x) for x in letters if x]
    if not letters:
        return None
    return {"answer": letters, "reason": str(parsed.get("reason") or "")[:300]}


def llm_answer_openai(
    question: str, options: list[dict], qtype: str, cfg: dict
) -> dict | None:
    api_key = llm_key(cfg)
    base_url = str(cfg.get("base_url") or "").rstrip("/")
    if not api_key or not base_url:
        return None
    payload = {
        "model": cfg.get("model") or "deepseek-chat",
        "messages": [
            {"role": "system", "content": "你只输出严格 JSON，不输出其他内容。"},
            {"role": "user", "content": _llm_prompt(question, options, qtype)},
        ],
        "temperature": 0,
        "max_tokens": 600,
    }
    req = urllib.request.Request(
        base_url + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    timeout = int(cfg.get("timeout") or 40)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", "ignore"))
    content = data["choices"][0]["message"]["content"]
    result = _parse_llm_json(content)
    if result:
        result["model"] = payload["model"]
    return result


def llm_answer_account(
    question: str, options: list[dict], qtype: str, cfg: dict
) -> dict | None:
    token = dsh_account_token()
    if not token:
        raise RuntimeError("没有检测到 DSH 登录，请先在 DSH 客户端登录，或填写自己的 API Key")
    model = str(cfg.get("account_model") or "deepseek-flash")
    payload = {
        "model": model,
        "max_tokens": 600,
        "thinking": {"type": "disabled"},
        "messages": [{"role": "user", "content": _llm_prompt(question, options, qtype)}],
    }
    req = urllib.request.Request(
        DSH_MESSAGES_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-dsh-auth-token": token,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    timeout = int(cfg.get("timeout") or 40)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", "ignore"))
    content = "".join(
        str(block.get("text") or "")
        for block in data.get("content", [])
        if block.get("type") == "text"
    )
    result = _parse_llm_json(content)
    if result:
        result["model"] = model
    return result


def llm_answer(question: str, options: list[dict], qtype: str, cfg: dict) -> dict | None:
    if not llm_ready(cfg):
        return None
    requested = str((cfg or {}).get("provider") or "auto").lower()
    if llm_provider(cfg) == "account":
        return llm_answer_account(question, options, qtype, cfg)
    try:
        result = llm_answer_openai(question, options, qtype, cfg)
        if result:
            return result
    except Exception:  # noqa: BLE001
        if requested != "auto" or not dsh_account_token():
            raise
    if requested == "auto" and dsh_account_token():
        return llm_answer_account(question, options, qtype, cfg)
    return None


def llm_ping(cfg: dict) -> dict:
    """测试大模型是否可用（不消耗 token）。"""
    if llm_provider(cfg) == "account":
        token = dsh_account_token()
        if not token:
            raise RuntimeError("没有检测到 DSH 登录")
        req = urllib.request.Request(
            DSH_MODELS_URL, headers={"x-dsh-auth-token": token}, method="GET"
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        models = [str(item.get("id")) for item in data.get("data", []) if item.get("id")]
        return {"ok": True, "provider": "account", "models": models[:20]}

    api_key = llm_key(cfg)
    base_url = str((cfg or {}).get("base_url") or "").rstrip("/")
    requested = str((cfg or {}).get("provider") or "auto").lower()
    if not api_key:
        raise RuntimeError("没有填写 API Key，也没有检测到 DSH 登录")
    if not base_url:
        raise RuntimeError("没有填写接口地址")
    req = urllib.request.Request(
        base_url + "/models",
        headers={"Authorization": f"Bearer {api_key}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
    except Exception:  # noqa: BLE001
        if requested == "auto" and dsh_account_token():
            return llm_ping({"provider": "account"})
        raise
    models = [str(item.get("id")) for item in data.get("data", []) if item.get("id")]
    return {"ok": True, "provider": "openai", "models": models[:20]}


# --------------------------------------------------------------------------
# 缓存
# --------------------------------------------------------------------------

class Cache:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.data: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            self.data = {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    @staticmethod
    def key(question: str, options: list[dict]) -> str:
        base = clean_question(question)
        base = re.sub(r"[\s，。；：、,.!?！？\"“”‘’()（）]", "", base)
        opt = "|".join(o["text"] for o in options)
        return hashlib.sha1((base + "||" + opt).encode("utf-8")).hexdigest()[:20]

    def get(self, key: str) -> dict | None:
        with self.lock:
            item = self.data.get(key)
            return dict(item) if item else None

    def put(self, key: str, payload: dict) -> None:
        with self.lock:
            self.data[key] = payload
            self._save()

    def stats(self) -> dict:
        with self.lock:
            sources: dict[str, int] = {}
            for item in self.data.values():
                sources[item.get("source", "?")] = sources.get(item.get("source", "?"), 0) + 1
            return {"total": len(self.data), "by_source": sources}


# --------------------------------------------------------------------------
# 查询主流程
# --------------------------------------------------------------------------

CONFIG: dict = {}
CACHE: Cache


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_FILE.exists():
        try:
            override = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] 读取 config.json 失败：{exc}")
            override = {}
        for key, value in override.items():
            if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                cfg[key].update(value)
            else:
                cfg[key] = value
    return cfg


CONFIG_LOCK = threading.Lock()


def save_config(updates: dict) -> dict:
    """把设置合并进 config.json，并立即生效。"""
    with CONFIG_LOCK:
        for key, value in updates.items():
            if isinstance(value, dict) and isinstance(CONFIG.get(key), dict):
                CONFIG[key].update(value)
            else:
                CONFIG[key] = value
        try:
            CONFIG_FILE.write_text(
                json.dumps(CONFIG, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"保存 config.json 失败：{exc}") from exc
    return CONFIG


def config_view() -> dict:
    llm = CONFIG.get("llm") or {}
    key = llm_key(llm)
    return {
        "port": CONFIG.get("port"),
        "engines": CONFIG.get("engines"),
        "llm": {
            "enabled": bool(llm.get("enabled")),
            "provider": llm.get("provider") or "auto",
            "base_url": llm.get("base_url") or "",
            "model": llm.get("model") or "",
            "account_model": llm.get("account_model") or "deepseek-flash",
            "mode": llm.get("mode") or "fallback",
            "min_confidence": llm.get("min_confidence", 0.7),
            "has_key": bool(key),
            "key_tail": key[-4:] if key else "",
            "account_available": bool(dsh_account_token()),
        },
    }


def answer_question(question: str, options_raw, qtype: str = "", refresh: bool = False) -> dict:
    started = time.time()
    options = normalize_options(options_raw)
    if not question or not norm_space(question):
        return {"ok": False, "error": "题目为空"}
    if not options:
        return {"ok": False, "error": "没有提供选项"}

    key = Cache.key(question, options)
    if not refresh:
        cached = CACHE.get(key)
        # 低置信度的旧缓存不再直接返回：如果大模型可用，重新走一遍“搜索 + 兜底”
        if cached and cached.get("answer"):
            cached_confidence = float(cached.get("confidence") or 0)
            if cached_confidence >= 0.7 or not llm_ready(CONFIG.get("llm") or {}):
                cached["cached"] = True
                cached["elapsed_ms"] = int((time.time() - started) * 1000)
                return {"ok": True, **cached}

    queries = build_queries(question, options, qtype)
    engines = [e for e in (CONFIG.get("engines") or ["baidu"]) if e in ENGINES] or ["baidu"]
    results: list[dict] = []
    errors: list[str] = []
    llm_result: dict | None = None

    def run_round(jobs: list[tuple[str, str]], pool) -> tuple[list[dict], list[str]]:
        got: list[dict] = []
        errs: list[str] = []
        futures = {pool.submit(ENGINES[engine], query): engine for engine, query in jobs}
        for future, engine in futures.items():
            try:
                got.append(future.result(timeout=16))
            except Exception as exc:  # noqa: BLE001
                errs.append(f"{engine}: {exc}")
        return got, errs

    with ThreadPoolExecutor(max_workers=6) as pool:
        llm_future = None
        if (CONFIG.get("llm") or {}).get("enabled") and llm_ready(CONFIG.get("llm")):
            if str((CONFIG.get("llm") or {}).get("mode") or "fallback") == "always":
                llm_future = pool.submit(llm_answer, question, options, qtype, CONFIG["llm"])
        round_results, round_errors = run_round([(engine, queries[0]) for engine in engines], pool)
        results += round_results
        errors += round_errors

        corpus = "\n\n".join(item["text"] for item in results)
        analysis = analyze(question, options, qtype, corpus) if corpus else {
            "answer": [], "confidence": 0.0, "notes": [], "ranking": []
        }

        # 第一轮没找到像样的答案时，换一条查询再试（优先用刚才没被拦的源）
        if (not analysis["answer"] or analysis["confidence"] < 0.5) and len(queries) > 1:
            succeeded = {item["engine"] for item in results}
            retry_engines = [engine for engine in engines if engine not in succeeded][:2] or engines[:1]
            more, more_errors = run_round([(engine, queries[1]) for engine in retry_engines], pool)
            if more:
                results += more
                errors += more_errors
                corpus = "\n\n".join(item["text"] for item in results)
                retry_analysis = analyze(question, options, qtype, corpus)
                if (
                    retry_analysis["confidence"] > analysis["confidence"]
                    or (retry_analysis["answer"] and not analysis["answer"])
                ):
                    analysis = retry_analysis

        if llm_future is not None:
            try:
                llm_result = llm_future.result(timeout=60)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"llm: {exc}")

    # 联网没搜到（或置信度太低）时，调用大模型兜底
    llm_cfg = CONFIG.get("llm") or {}
    llm_on = llm_ready(llm_cfg)
    llm_mode = str(llm_cfg.get("mode") or "fallback").lower()
    try:
        llm_threshold = float(llm_cfg.get("min_confidence", 0.7))
    except (TypeError, ValueError):
        llm_threshold = 0.7
    if (
        llm_on
        and llm_result is None
        and llm_mode != "always"
        and (not analysis["answer"] or analysis["confidence"] < llm_threshold)
    ):
        try:
            llm_result = llm_answer(question, options, qtype, llm_cfg)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"llm: {exc}")

    sources: list[dict] = []
    for item in results:
        for src in item.get("sources", [])[:4]:
            if src not in sources:
                sources.append({"engine": item["engine"], **src})

    answer = analysis["answer"]
    confidence = analysis["confidence"]
    reason = "；".join(analysis.get("notes") or [])
    source = "search"
    llm_used = False

    if llm_result:
        valid = sorted({x for x in llm_result["answer"] if x in {o["label"] for o in options}})
        if valid:
            search_answer = answer[:]
            llm_used = True
            source = "llm"
            model_name = str(
                llm_result.get("model") or llm_cfg.get("model") or "DeepSeek"
            )
            if search_answer and set(valid) == set(search_answer):
                confidence = max(confidence, 0.95)
                reason = "网页搜索与大模型结论一致"
            elif search_answer:
                confidence = max(confidence, 0.8)
                reason = (
                    f"大模型答案 {'/'.join(valid)} 与搜索候选 {'/'.join(search_answer)} 不一致，已采用大模型"
                )
            else:
                confidence = max(confidence, 0.82)
                reason = f"网页搜索未找到答案，已由大模型（{model_name}）作答"
            answer = valid
            sources.insert(
                0,
                {
                    "engine": "llm",
                    "title": f"{model_name}：{llm_result.get('reason') or '大模型作答'}",
                    "url": "",
                },
            )

    if not answer and not results and not llm_result:
        return {
            "ok": False,
            "error": "所有搜索源都失败了：" + "；".join(errors[:3]),
            "errors": errors,
        }

    # 仍然没有答案时，按得分最高的候选兜底填入，避免自动流程中断
    if not answer:
        ranking = analysis.get("ranking") or []
        if ranking and float(ranking[0].get("score") or 0) >= 1.0:
            answer = [ranking[0]["label"]]
            confidence = 0.2
            source = "search"
            llm_used = False
            reason = "未找到可靠答案，按最可能的候选填入（建议核对）"

    answer_texts = [
        next((o["text"] for o in options if o["label"] == label), "") for label in answer
    ]
    if not reason:
        if answer:
            reason = "综合搜索结果推断，可展开证据核对"
        else:
            reason = "未搜索到明确答案"
            if errors:
                reason += "（部分搜索源失败）"
    payload = {
        "question": question,
        "type": qtype,
        "options": options,
        "answer": answer,
        "answer_texts": answer_texts,
        "confidence": round(confidence, 2),
        "confidence_label": "高" if confidence >= 0.72 else ("中" if confidence >= 0.45 else "低"),
        "reason": reason,
        "source": source,
        "llm_used": llm_used,
        "sources": sources[:8],
        "snippets": extract_snippets(corpus, options)[:4],
        "ranking": analysis.get("ranking", []),
        "cached": False,
        "created_at": int(time.time()),
        "elapsed_ms": int((time.time() - started) * 1000),
    }
    # 只缓存像样的答案，低置信度结果下次重新搜
    if answer and confidence >= 0.7:
        CACHE.put(key, payload)
    if errors:
        payload["errors"] = list(dict.fromkeys(errors))[:5]
    return {"ok": True, **payload}


# --------------------------------------------------------------------------
# HTTP 服务
# --------------------------------------------------------------------------

INDEX_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>习题搜答案 · 控制台</title>
<style>
:root{color-scheme:light}
*{box-sizing:border-box}
body{margin:0;font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
background:#f4f6fa;color:#1f2430}
.wrap{max-width:820px;margin:0 auto;padding:28px 18px 60px}
h1{font-size:20px;margin:0 0 4px}
.sub{color:#6b7280;font-size:13px;margin-bottom:18px}
.card{background:#fff;border:1px solid #e4e8f0;border-radius:12px;padding:16px;margin-bottom:14px;
box-shadow:0 1px 2px rgba(16,24,40,.04)}
label{font-weight:600;font-size:13px;display:block;margin-bottom:6px}
textarea,input,select{width:100%;padding:9px 11px;border:1px solid #d5dbe6;border-radius:8px;
font:inherit;background:#fff;outline:none}
textarea:focus,input:focus,select:focus{border-color:#5b8def;box-shadow:0 0 0 3px rgba(91,141,239,.15)}
textarea{resize:vertical}
.row{display:flex;gap:10px;margin-top:10px;flex-wrap:wrap}
.row>*{flex:1;min-width:150px}
button{cursor:pointer;border:0;border-radius:8px;padding:10px 18px;font:inherit;font-weight:600;
background:#3b6fe0;color:#fff}
button:hover{background:#2f5fc9}
button.ghost{background:#eef2fa;color:#33415c}
#status{color:#6b7280;font-size:13px;margin-left:8px}
.ans{font-size:15px}
.ans b{font-size:22px;color:#0f7b3f;margin-right:8px}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;background:#eef2fa;color:#33415c;margin-left:6px}
.badge.high{background:#e5f7ec;color:#0f7b3f}
.badge.low{background:#fdecec;color:#b42318}
.hit{padding:8px 10px;background:#f7f9fc;border-radius:8px;margin:6px 0;font-size:13px;color:#4b5563}
a{color:#2f5fc9}
</style></head><body><div class="wrap">
<h1>习题搜答案 · 控制台</h1>
<div class="sub">本地服务已启动。网页上请配合 Tampermonkey 脚本使用；这里可手动测试任意题目。</div>
<div class="card" style="border-color:#bfdbfe;background:#f8fbff">
  <b>网页脚本：</b>
  <a href="/quiz_helper.user.js">点此安装 / 重装</a>（需先装 Tampermonkey）
  &nbsp;·&nbsp; <a href="/check">脚本自检</a>
  &nbsp;·&nbsp; <a href="/demo">打开演示页</a>
  &nbsp;·&nbsp; <a href="/bookmarklet">备用注入（免 Tampermonkey）</a>
  <div class="sub" style="margin:6px 0 0">装好后回到考试页刷新；右下角会出现「🔍 搜答案」。</div>
</div>
<div class="card">
  <label>题目</label>
  <textarea id="q" rows="3" placeholder="粘贴题干，例如：中华人民共和国的一切权力属于（ ）。"></textarea>
  <div class="row">
    <div><label>题型</label><select id="type">
      <option value="">自动</option><option value="单选">单选</option>
      <option value="多选">多选</option><option value="判断">判断</option>
    </select></div>
  </div>
  <div style="margin-top:10px"><label>选项（每行一个，或 A.xx|B.xx）</label>
  <textarea id="opts" rows="4" placeholder="A.中国共产党&#10;B.国家&#10;C.各级政府&#10;D.人民"></textarea></div>
  <div class="row" style="align-items:center">
    <button id="go">搜索答案</button>
    <button id="clear" class="ghost">清空</button>
    <span id="status"></span>
  </div>
</div>
<div class="card">
  <label>大模型兜底（DeepSeek，可选）</label>
  <div class="sub" style="margin:-2px 0 10px">
    联网搜不到答案（或置信度低于 70%）时，自动调用大模型作答。检测到 DSH 登录时可直接用，无需填 Key；Key 只保存在本机 config.json。
  </div>
  <div class="row">
    <label style="display:flex;align-items:center;gap:6px;font-weight:600;flex:0 0 auto;margin:0">
      <input type="checkbox" id="llm-enabled" style="width:auto;margin:0"> 启用兜底
    </label>
    <div><label>使用方式</label><select id="llm-provider">
      <option value="auto">自动（优先 DSH 账号）</option>
      <option value="account">DSH 账号（免 Key）</option>
      <option value="openai">自定义 API Key</option>
    </select></div>
    <div><label>模型（自定义 Key 时用）</label><input id="llm-model" placeholder="deepseek-chat"></div>
  </div>
  <div class="row">
    <div><label>接口地址</label><input id="llm-base" placeholder="https://api.deepseek.com/v1"></div>
    <div><label>API Key</label><input id="llm-key" type="password" placeholder="sk-...（留空表示不修改）"></div>
  </div>
  <div class="row" style="align-items:center">
    <button id="llm-save" style="flex:0 0 auto">保存设置</button>
    <button id="llm-test" class="ghost" style="flex:0 0 auto">测试连接</button>
    <span id="llm-status" class="sub" style="margin:0"></span>
  </div>
</div>
<div class="card" id="result" style="display:none"></div>
<script>
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function render(data){
  const box = $('result'); box.style.display='block';
  if(!data.ok){ box.innerHTML = '<b style="color:#b42318">出错：</b>'+esc(data.error||'未知错误'); return; }
  const conf = data.confidence_label || '';
  const cls = conf==='高'?'high':(conf==='低'?'low':'');
  let h = '<div class="ans">答案：<b>'+esc((data.answer||[]).join(' / ')||'—')+'</b>'+
    esc((data.answer_texts||[]).join(' / '))+
    '<span class="badge '+cls+'">置信度 '+esc(conf)+' '+esc(data.confidence)+'</span></div>';
  h += '<div class="sub" style="margin:6px 0 10px">'+esc(data.reason||'')+
       (data.cached?' · <b>来自缓存</b>':'')+' · '+esc(data.elapsed_ms)+'ms</div>';
  if(data.ranking && data.ranking.length){
    h += '<div class="hit"><b>候选得分：</b>'+data.ranking.slice(0,6).map(r=>esc(r.label)+' '+esc(r.score)).join(' ｜ ')+'</div>';
  }
  (data.snippets||[]).forEach(s=>{ h += '<div class="hit">'+esc(s)+'</div>'; });
  if(data.sources && data.sources.length){
    h += '<div style="margin-top:10px"><b>来源：</b><br>'+
      data.sources.map(s=> s.url ? '<a target="_blank" rel="noreferrer" href="'+esc(s.url)+'">'+esc(s.title)+'</a>' : esc(s.title)).join('<br>')+'</div>';
  }
  box.innerHTML = h;
}
async function loadLlm(){
  try{
    const d = await (await fetch('/api/config')).json();
    const llm = d.llm || {};
    $('llm-enabled').checked = !!llm.enabled;
    $('llm-provider').value = llm.provider || 'auto';
    $('llm-model').value = llm.model || 'deepseek-chat';
    $('llm-base').value = llm.base_url || 'https://api.deepseek.com/v1';
    $('llm-key').placeholder = llm.has_key ? ('已保存（尾号 '+llm.key_tail+'），留空不改') : 'sk-...（留空则用 DSH 账号）';
    const bits = [];
    if(llm.account_available) bits.push('检测到 DSH 登录（可免 Key）');
    if(llm.has_key) bits.push('已配置 Key');
    $('llm-status').textContent = bits.length ? bits.join(' · ') : '未检测到 DSH 登录，也未配置 Key';
  }catch(e){}
}
loadLlm();
$('llm-save').onclick = async () => {
  const payload = {llm:{
    enabled:$('llm-enabled').checked,
    provider:$('llm-provider').value,
    model:$('llm-model').value.trim(),
    base_url:$('llm-base').value.trim()
  }};
  const key = $('llm-key').value.trim();
  if(key) payload.llm.api_key = key;
  $('llm-status').textContent='保存中…';
  try{
    const r = await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const d = await r.json();
    if(!d.ok) throw new Error(d.error||'保存失败');
    const bits = ['已保存'];
    if(d.llm && d.llm.account_available) bits.push('DSH 账号可用');
    if(d.llm && d.llm.has_key) bits.push('Key 已配置');
    $('llm-status').textContent = bits.join(' · ');
    $('llm-key').value='';
    $('llm-key').placeholder = d.llm && d.llm.has_key ? ('已保存（尾号 '+d.llm.key_tail+'），留空不改') : 'sk-...（留空则用 DSH 账号）';
  }catch(e){ $('llm-status').textContent='保存失败：'+e.message; }
};
$('llm-test').onclick = async () => {
  $('llm-status').textContent='测试中…';
  try{
    const body={
      provider:$('llm-provider').value,
      base_url:$('llm-base').value.trim(),
      model:$('llm-model').value.trim()
    };
    const key=$('llm-key').value.trim(); if(key) body.api_key=key;
    const r=await fetch('/api/llm/test',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const d=await r.json();
    if(d.ok) $('llm-status').textContent='连接成功（'+(d.provider==='account'?'DSH 账号':'自定义 Key')+'）'+(d.models&&d.models.length?'，模型：'+d.models.slice(0,3).join('、'):'');
    else $('llm-status').textContent='连接失败：'+(d.error||'未知错误');
  }catch(e){ $('llm-status').textContent='连接失败：'+e.message; }
};
$('go').onclick = async () => {
  const question = $('q').value.trim();
  const options = $('opts').value.split(/\\n+/).map(s=>s.trim()).filter(Boolean);
  if(!question){ $('status').textContent='先填题目'; return; }
  $('status').textContent='搜索中…'; $('result').style.display='none';
  const t0 = Date.now();
  try{
    const r = await fetch('/api/answer',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({question, options, type:$('type').value, refresh:true})});
    const data = await r.json(); render(data);
    $('status').textContent='完成 · '+((Date.now()-t0)/1000).toFixed(1)+'s';
  }catch(e){ $('status').textContent='请求失败：'+e; }
};
$('clear').onclick = ()=>{ $('q').value=''; $('opts').value=''; $('result').style.display='none'; $('status').textContent=''; };
fetch('/api/stats').then(r=>r.json()).then(s=>{
  $('status').textContent = '缓存 '+s.total+' 题';
}).catch(()=>{});
</script></div></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "QuizHelper/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # noqa: A003
        if os.environ.get("QUIZ_DEBUG"):
            super().log_message(fmt, *args)

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass

    # ---- 基础响应 ----
    def _send(self, body: bytes, status: int = 200, content_type: str = "application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def _json(self, obj, status: int = 200):
        self._send(json.dumps(obj, ensure_ascii=False).encode("utf-8"), status)

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8", "ignore"))
        except json.JSONDecodeError:
            return {}

    # ---- 路由 ----
    def do_OPTIONS(self):  # noqa: N802
        self._send(b"", 204)

    def do_GET(self):  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(INDEX_HTML.encode("utf-8"), 200, "text/html; charset=utf-8")
            return
        if path == "/demo":
            demo = BASE_DIR / "demo.html"
            if demo.exists():
                self._send(demo.read_bytes(), 200, "text/html; charset=utf-8")
            else:
                self._send(b"demo.html not found", 404, "text/plain; charset=utf-8")
            return
        if path in ("/demo_next", "/demo_next.html"):
            page = BASE_DIR / "demo_next.html"
            if page.exists():
                self._send(page.read_bytes(), 200, "text/html; charset=utf-8")
            else:
                self._send(b"demo_next.html not found", 404, "text/plain; charset=utf-8")
            return
        if path in ("/check", "/check.html"):
            check = BASE_DIR / "check.html"
            if check.exists():
                self._send(check.read_bytes(), 200, "text/html; charset=utf-8")
            else:
                self._send(b"check.html not found", 404, "text/plain; charset=utf-8")
            return
        if path in ("/bookmarklet", "/bookmarklet.html"):
            page = BASE_DIR / "bookmarklet.html"
            if page.exists():
                self._send(page.read_bytes(), 200, "text/html; charset=utf-8")
            else:
                self._send(b"bookmarklet.html not found", 404, "text/plain; charset=utf-8")
            return
        if path == "/quiz_helper.user.js":
            script = BASE_DIR / "quiz_helper.user.js"
            if script.exists():
                self._send(script.read_bytes(), 200, "text/javascript; charset=utf-8")
            else:
                self._send(b"not found", 404, "text/plain; charset=utf-8")
            return
        if path == "/probe.user.js":
            probe = BASE_DIR / "probe.user.js"
            if probe.exists():
                self._send(probe.read_bytes(), 200, "text/javascript; charset=utf-8")
            else:
                self._send(b"not found", 404, "text/plain; charset=utf-8")
            return
        if path == "/api/health":
            self._json({"ok": True, "name": "quiz-helper", "version": "1.0", "cache": CACHE.stats()})
            return
        if path == "/api/config":
            self._json({"ok": True, **config_view()})
            return
        if path == "/api/stats":
            self._json(CACHE.stats())
            return
        if path == "/favicon.ico":
            self._send(b"", 204)
            return
        self._json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        try:
            if path == "/api/answer":
                data = self._read_json()
                result = answer_question(
                    str(data.get("question") or data.get("q") or ""),
                    data.get("options") or [],
                    str(data.get("type") or ""),
                    bool(data.get("refresh")),
                )
                self._json(result)
                return
            if path == "/api/llm/test":
                data = self._read_json()
                cfg = dict(CONFIG.get("llm") or {})
                for field in ("provider", "base_url", "model", "account_model", "api_key"):
                    if data.get(field):
                        cfg[field] = data[field]
                try:
                    result = llm_ping(cfg)
                    self._json({"ok": True, **result})
                except Exception as exc:  # noqa: BLE001
                    self._json({"ok": False, "error": str(exc)})
                return
            if path == "/api/config":
                data = self._read_json()
                llm = data.get("llm") or {}
                allowed: dict = {}
                for field in (
                    "enabled",
                    "provider",
                    "base_url",
                    "model",
                    "account_model",
                    "mode",
                    "min_confidence",
                ):
                    if field in llm:
                        allowed[field] = llm[field]
                if llm.get("api_key"):
                    allowed["api_key"] = str(llm["api_key"]).strip()
                if "enabled" in allowed:
                    allowed["enabled"] = bool(allowed["enabled"])
                try:
                    save_config({"llm": allowed})
                except Exception as exc:  # noqa: BLE001
                    self._json({"ok": False, "error": str(exc)}, 500)
                    return
                self._json({"ok": True, **config_view()})
                return
            if path == "/api/feedback":
                data = self._read_json()
                question = str(data.get("question") or "")
                options = normalize_options(data.get("options") or [])
                correct = [norm_letter(str(x)).upper() for x in (data.get("correct") or [])]
                if not question or not options or not correct:
                    self._json({"ok": False, "error": "参数不完整"}, 400)
                    return
                key = Cache.key(question, options)
                payload = {
                    "question": question,
                    "type": str(data.get("type") or ""),
                    "options": options,
                    "answer": correct,
                    "answer_texts": [
                        next((o["text"] for o in options if o["label"] == c), "") for c in correct
                    ],
                    "confidence": 1.0,
                    "confidence_label": "人工",
                    "reason": "人工确认的答案",
                    "source": "user",
                    "sources": [],
                    "snippets": [],
                    "cached": False,
                    "created_at": int(time.time()),
                    "elapsed_ms": 0,
                }
                CACHE.put(key, payload)
                self._json({"ok": True, **payload})
                return
            self._json({"ok": False, "error": "not found"}, 404)
        except Exception as exc:  # noqa: BLE001
            self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500)


# --------------------------------------------------------------------------
# 自检 / CLI
# --------------------------------------------------------------------------

def selftest() -> int:
    cases = [
        {
            "name": "单选题字母+选项清单",
            "options": ["A.中国共产党", "B.国家", "C.各级政府", "D.人民"],
            "corpus": "中华人民共和国的一切权力属于: A.中国共产党 B.国家 C.各级政府 D.人民 "
                      "正确答案:D 解析 根据《宪法》第二条，中华人民共和国的一切权力属于人民。",
            "expect": ["D"],
        },
        {
            "name": "选项顺序被换过",
            "options": ["A.人民", "B.公民", "C.人民代表大会", "D.人民政府"],
            "corpus": "题目：一切权力属于（ ） A.公民 B.人民政府 C.人民代表大会 D.人民 答案：D",
            "expect": ["A"],
        },
        {
            "name": "文本答案",
            "options": ["A.监管", "B.打击", "C.惩治", "D.监督"],
            "corpus": "建立健全惩治和预防腐败体系，教育是基础，制度是保证，（）是关键。 "
                      "正确答案：监督。解析：……",
            "expect": ["D"],
        },
        {
            "name": "判断题",
            "options": ["A.正确", "B.错误"],
            "corpus": "国家的一切权力属于人民。 答案：正确",
            "expect": ["A"],
        },
        {
            "name": "多选题",
            "options": [
                "A.政治教育与理论学习相结合",
                "B.经常教育与集中教育相结合",
                "C.普及教育与重点教育相结合",
                "D.理论教育与行为教育相结合",
            ],
            "corpus": "A.政治教育与理论学习相结合 B.经常教育与集中教育相结合 "
                      "C.普及教育与重点教育相结合 D.理论教育与行为教育相结合 正确答案：BCD",
            "expect": ["B", "C", "D"],
        },
    ]
    failed = 0
    for case in cases:
        options = normalize_options(case["options"])
        qtype = "多选" if len(case["expect"]) > 1 else ("判断" if "正确" in case["options"][0] else "单选")
        result = analyze("题干", options, qtype, case["corpus"])
        ok = result["answer"] == case["expect"]
        failed += 0 if ok else 1
        print(f"[{'PASS' if ok else 'FAIL'}] {case['name']}: got {result['answer']} expect {case['expect']}")
    print("OK" if failed == 0 else f"{failed} case(s) failed")
    return 0 if failed == 0 else 1


def cli_ask(args) -> int:
    options = parse_options_text(args.options)
    if not options:
        print("请用 --options 提供选项，例如 --options \"A.人民|B.公民\"", file=sys.stderr)
        return 2
    result = answer_question(args.ask, options, args.type or "", refresh=True)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


def main(argv=None) -> int:
    global CONFIG, CACHE
    parser = argparse.ArgumentParser(description="网页习题搜答案本地服务")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--ask", help="命令行查询一道题")
    parser.add_argument("--options", help="选项，用 | 或换行分隔")
    parser.add_argument("--type", help="题型：单选/多选/判断")
    parser.add_argument("--engines", help="指定搜索源，逗号分隔：baidu,sogou,360,bing")
    parser.add_argument("--selftest", action="store_true", help="运行离线解析自检")
    parser.add_argument("--open", action="store_true", help="启动后打开浏览器控制台")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args(argv)

    CONFIG = load_config()
    if args.engines:
        CONFIG["engines"] = [e.strip() for e in args.engines.split(",") if e.strip()]
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CACHE = Cache(CACHE_FILE)

    if args.selftest:
        return selftest()
    if args.ask:
        return cli_ask(args)

    host = args.host or CONFIG.get("host") or "127.0.0.1"
    port = args.port or int(CONFIG.get("port") or 8765)
    try:
        httpd = ThreadingHTTPServer((host, port), Handler)
    except OSError as exc:
        print(f"启动失败：端口 {port} 可能已被占用（{exc}）。")
        print("可以修改 config.json 里的 port，或先关闭占用该端口的程序。")
        return 1
    url = f"http://{host}:{port}/"
    print("=" * 52)
    print("  网页习题搜答案 · 本地服务")
    print(f"  控制台: {url}")
    print(f"  演示页: {url}demo")
    print("  保持这个窗口开着；按 Ctrl+C 停止")
    print("=" * 52)
    auto_open = not args.no_browser
    if auto_open:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    raise SystemExit(main())
