import os
import json
import hashlib
import urllib.parse
from datetime import datetime
from typing import List, Dict, Any

from openai import AsyncOpenAI


# ---------- Utilities ----------
def _slugify_company(name: str) -> str:
    s = (name or '').strip().lower()
    out = []
    for ch in s:
        if ch.isalnum() or ch in ['-', '_']:
            out.append(ch)
        elif ch.isspace() or ch in ['/', '\\', '.']:
            out.append('-')
    slug = ''.join(out).strip('-')
    return slug or 'unknown'


def _jsonl_path_for_company(company_name: str) -> str:
    base_dir = os.path.join('data', 'internal_docs', _slugify_company(company_name))
    os.makedirs(base_dir, exist_ok=True)
    return os.path.join(base_dir, 'docs.jsonl')


def _load_jsonl(path: str) -> List[Dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    items: List[Dict[str, Any]] = []
    with open(path, 'r', encoding='utf-8') as rf:
        for line in rf:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    items.append(obj)
            except Exception:
                continue
    return items


def _normalize_text(text: str) -> str:
    return (text or '').lower()


# ---------- Search (keyword) ----------
def keyword_search_company_jsonl(*, company_name: str, query_text: str, top_k: int = 3) -> List[Dict[str, Any]]:
    jsonl_path = _jsonl_path_for_company(company_name)
    corpus = _load_jsonl(jsonl_path)
    if not corpus:
        return []
    keywords = [t for t in (query_text or '').split() if t]
    if not keywords:
        return []

    def _kw_score(text: str) -> int:
        t = _normalize_text(text)
        score = 0
        for kw in keywords:
            k = _normalize_text(kw)
            if not k:
                continue
            score += t.count(k)
        return score

    scored: List[Dict[str, Any]] = []
    for doc in corpus:
        title = doc.get('title', '')
        raw_text = doc.get('raw_text', '')
        url = doc.get('url', '')
        src = doc.get('source', '')
        published = doc.get('published_at', '')
        score = _kw_score(title) + _kw_score(raw_text)
        if score <= 0:
            continue
        scored.append({
            'score': score,
            'title': title,
            'summary': (raw_text or '')[:300],
            'url': url,
            'source': {'title': src} if isinstance(src, str) else (src or {'title': ''}),
            'published': published,
            '_doc': doc,
        })

    if not scored:
        return []
    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored[: max(1, top_k)]


# ---------- Assemble ----------
def mmr_diversify(items: List[Dict[str, Any]], alpha: float = 0.7, top_k: int = 3) -> List[Dict[str, Any]]:
    if not items:
        return []
    selected: List[Dict[str, Any]] = []
    seen_titles = set()
    for it in sorted(items, key=lambda x: x.get('score', 0), reverse=True):
        title = (it.get('title') or '').strip().lower()
        if title in seen_titles:
            continue
        selected.append(it)
        seen_titles.add(title)
        if len(selected) >= max(1, top_k):
            break
    return selected


def neighbor_window(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return items or []


def apply_token_budget(snippets: List[Dict[str, Any]], max_chars: int = 1600) -> str:
    budget = max(200, max_chars)
    acc: List[str] = []
    used = 0
    for it in snippets:
        t = it.get('title', '')
        s = it.get('summary', '')
        chunk = f"- {t}\n  {s}\n"
        if used + len(chunk) > budget:
            break
        acc.append(chunk)
        used += len(chunk)
    return "".join(acc)


# ---------- Backfill (GPT keywords + RSS ingest) ----------
def _dedup_key(url: str, title: str) -> str:
    raw = (url or '') + '|' + (title or '')
    return hashlib.md5(raw.encode('utf-8')).hexdigest()


def _append_jsonl(company_name: str, rows: List[Dict[str, Any]]) -> int:
    path = _jsonl_path_for_company(company_name)
    seen = set()
    if os.path.isfile(path):
        with open(path, 'r', encoding='utf-8') as rf:
            for line in rf:
                try:
                    obj = json.loads(line)
                    if obj.get('hash'):
                        seen.add(obj['hash'])
                except Exception:
                    continue
    appended = 0
    now = datetime.utcnow().isoformat()
    with open(path, 'a', encoding='utf-8') as wf:
        for r in rows:
            url = r.get('url', '')
            title = r.get('title', '')
            h = _dedup_key(url, title)
            if not h or h in seen:
                continue
            obj = {
                'doc_id': h,
                'company_ids': [company_name],
                'title': title,
                'published_at': r.get('published', ''),
                'source': r.get('source', 'Google News'),
                'url': url,
                'raw_text': r.get('summary', ''),
                'lang': 'ko',
                'hash': h,
                'fetched_at': now,
            }
            wf.write(json.dumps(obj, ensure_ascii=False) + '\n')
            appended += 1
    return appended


async def _gpt_keywords_ko(company_name: str, intent_hints: List[str], top_n: int = 3) -> List[str]:
    api_key = (os.getenv('OPENAI_API_KEY') or '').strip().strip('"').strip("'")
    client = AsyncOpenAI(api_key=api_key)
    sys = "한국어 키워드만 JSON 배열로 간결하게 반환. 설명 금지."
    hints = ", ".join(intent_hints[:6])
    user = (
        f"회사: {company_name}\n"
        f"힌트: {hints}\n"
        f"요청: 회사명과 함께 쓸 한국어 검색 키워드 {top_n}개를 JSON 배열로만 반환"
    )
    try:
        resp = await client.chat.completions.create(
            messages=[{"role": "system", "content": sys}, {"role": "user", "content": user}],
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            temperature=0.2,
            max_tokens=128,
        )
        content = (resp.choices[0].message.content or '').strip()
        if '[' in content and ']' in content:
            content = content[content.find('['): content.rfind(']') + 1]
        arr = json.loads(content)
        kws = [str(x).strip() for x in arr if str(x).strip()]
        return kws[:top_n]
    except Exception:
        return []


def _rss_fetch(company_name: str, queries: List[str], max_per_query: int = 3) -> List[Dict[str, Any]]:
    try:
        import feedparser  # lazy import
    except Exception:
        return []

    rows: List[Dict[str, Any]] = []
    for q in queries:
        rss_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=ko&gl=KR&ceid=KR:ko"
        feed = feedparser.parse(rss_url)
        for entry in feed.entries[:max_per_query]:
            title = entry.get('title', '')
            url = entry.get('link', '')
            published = entry.get('published', '')
            summary = entry.get('summary', '')
            src = ''
            try:
                src = entry.get('source', {}).get('title', '')  # type: ignore
            except Exception:
                src = ''
            rows.append({
                'title': title,
                'url': url,
                'published': published,
                'summary': summary,
                'source': src or 'Google News',
            })
    return rows


async def backfill_and_ingest(company_name: str, intent_hints: List[str]) -> int:
    # top_n은 기존 환경변수 사용
    top_n = int(os.getenv('GPT_QUERY_TOP_N', '3'))
    kws = await _gpt_keywords_ko(company_name, intent_hints, top_n=top_n)
    if not kws:
        kws = [f"{company_name} {h}" for h in intent_hints[:3]] or [company_name]
    rows = _rss_fetch(company_name, kws, max_per_query=3)
    return _append_jsonl(company_name, rows)


# ---------- Gate (optional helper) ----------
def gate_relevance(*, text: str, target_company: str, require_company: bool, embed_sim: float | None, min_sim: float) -> Dict[str, Any]:
    t = (text or '').strip()
    if require_company and target_company and (target_company not in t):
        return {"decision": "block", "why": "require_target_company"}
    if embed_sim is not None and embed_sim < min_sim:
        return {"decision": "shrink", "why": f"embed_sim<{min_sim}"}
    return {"decision": "allow", "why": "ok"}


