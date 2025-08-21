# -*- coding: utf-8 -*-
"""
기업명 하드코딩 → RSS 수집 → BeautifulSoup로 본문 추출 → JSON 저장 (최신순)
- 저장 구조:
  {
    "삼성전자": {
      "YYYY-MM-DD": [
        {"제목","내용","출처","url","작성시각(UTC ISO)","언어"}, ...
      ],
      ...
    }
  }
"""

import os, re, json, time, hashlib, pathlib, html
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
import requests
import feedparser
from bs4 import BeautifulSoup
from dateutil import parser as dtparser

# ========= 설정 (여기만 바꾸면 됨) =========
COMPANY = "SK하이닉스"  # ← 기업명 하드코딩
FEEDS = [
  "https://www.hankyung.com/feed/all-news",       # 한국경제
  "https://www.mk.co.kr/rss/40300001/",           # 매일경제
  "http://rss.moneytoday.co.kr/mt_news.xml",      # 머니투데이
  "http://rss.edaily.co.kr/edaily_news.xml",      # 이데일리
  "http://rss.donga.com/total.xml",               # 동아일보
  "https://news-ex.jtbc.co.kr/v1/get/rss/section/economy", # JTBC
]
LANGUAGE = "ko"
OUT_PATH = pathlib.Path("data/news_store.json")
TIMEOUT = 10
MAX_PER_FEED = 50       # 피드당 최대 수집
USER_AGENT = "Mozilla/5.0 (RAG-Ingest/1.0)"
# =========================================

OUT_PATH.parent.mkdir(parents=True, exist_ok=True)

def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()

def to_iso8601(dt_str: Optional[str]) -> str:
    if not dt_str:
        return now_iso()
    try:
        dt = dtparser.parse(dt_str)
        if not dt.tzinfo:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    except Exception:
        return now_iso()

def date_key(iso_ts: str) -> str:
    return iso_ts[:10]  # YYYY-MM-DD

def load_store() -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    if OUT_PATH.exists():
        with open(OUT_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def atomic_write(obj: Any):
    tmp = OUT_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, OUT_PATH)

def exists_url(items: List[Dict[str, Any]], url: str) -> bool:
    u = (url or "").strip().lower()
    for it in items:
        if (it.get("url") or "").strip().lower() == u:
            return True
    return False

def strip_text(s: str) -> str:
    if not s:
        return ""
    s = html.unescape(s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()

def fetch_html(url: str) -> Optional[str]:
    try:
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        if r.status_code == 200 and r.text:
            return r.text
    except requests.RequestException:
        return None
    return None

def extract_article_bs(html_text: str) -> str:
    """
    BeautifulSoup 우선 본문 추출 (간단 휴리스틱)
    - <article> 태그 우선
    - class/id에 'article|content|main|post|news' 포함한 큰 DIV/SECTION
    - 스크립트/스타일/내비 제거
    """
    soup = BeautifulSoup(html_text, "html.parser")

    # 불필요 태그 제거
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "aside"]):
        tag.decompose()

    # 후보 영역
    candidates = []
    # <article> 우선
    candidates += soup.find_all("article")
    # 클래스/아이디 휴리스틱
    if not candidates:
        pattern = re.compile(r"(article|content|main|post|news)", re.I)
        for tag in soup.find_all(["div", "section"], attrs={"class": pattern}):
            candidates.append(tag)
        for tag in soup.find_all(["div", "section"], attrs={"id": pattern}):
            candidates.append(tag)

    # 영역이 없으면 전체 문서에서 텍스트 추출(최후의 수단)
    if not candidates:
        text = soup.get_text(separator=" ")
        return strip_text(text)

    # 가장 텍스트가 많은 후보 선택
    def score(node):
        text = node.get_text(separator=" ")
        return len(text or "")
    best = max(candidates, key=score)
    text = best.get_text(separator=" ")
    return strip_text(text)

def entry_to_record(entry, feed_title: str) -> Dict[str, Any]:
    title = strip_text(getattr(entry, "title", "") or "")
    # RSS summary(HTML) 우선 파싱
    raw_summary = ""
    if getattr(entry, "content", None):
        try:
            raw_summary = entry.content[0].value or ""
        except Exception:
            raw_summary = ""
    if not raw_summary:
        raw_summary = getattr(entry, "summary", "") or ""
    summary_text = strip_text(re.sub(r"<[^>]+>", " ", raw_summary))

    link = getattr(entry, "link", "") or ""
    published = getattr(entry, "published", None) or getattr(entry, "updated", None)
    published_iso = to_iso8601(published)
    source = feed_title or ""

    # 본문: 링크가 있으면 페이지를 받아 BeautifulSoup로 추출, 실패 시 summary 사용
    content = summary_text
    if link:
        html_text = fetch_html(link)
        if html_text:
            extracted = extract_article_bs(html_text)
            # 너무 짧으면 summary 사용
            if extracted and len(extracted) > max(300, len(summary_text)):
                content = extracted

    return {
        "제목": title or "(제목 없음)",
        "내용": content or (title or ""),
        "출처": source,
        "url": link,
        "작성시각": published_iso,
        "언어": LANGUAGE
    }

def sort_desc_by_time(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(items, key=lambda x: x.get("작성시각", ""), reverse=True)

def ingest_company(company: str, feeds: List[str]) -> int:
    store = load_store()
    if company not in store:
        store[company] = {}

    saved = 0
    for feed_url in feeds:
        d = feedparser.parse(feed_url)
        feed_title = (d.feed.get("title") if d and d.get("feed") else "") or ""
        entries = d.entries or []
        # 최신글 우선: RSS는 보통 최신이 상단이라 그대로 순회
        count = 0
        for e in entries:
            if count >= MAX_PER_FEED:
                break
            rec = entry_to_record(e, feed_title)
            day = date_key(rec["작성시각"])
            store[company].setdefault(day, [])
            day_list = store[company][day]

            # 중복 URL 스킵
            if rec["url"] and exists_url(day_list, rec["url"]):
                continue

            day_list.append(rec)
            # 날짜 리스트 최신순 정렬 유지
            store[company][day] = sort_desc_by_time(day_list)

            saved += 1
            count += 1
            # polite delay (과도한 요청 방지)
            time.sleep(0.1)

    atomic_write(store)
    return saved

if __name__ == "__main__":
    total = ingest_company(COMPANY, FEEDS)
    print(f"[{COMPANY}] 저장 개수: {total}  → 파일: {OUT_PATH}")
