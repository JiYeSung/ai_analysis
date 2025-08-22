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

import os, re, json, time, pathlib, html
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
import requests
import feedparser
from bs4 import BeautifulSoup
from dateutil import parser as dtparser
from urllib.parse import urlparse, quote_plus

# ========= 설정 (여기만 바꾸면 됨) =========
COMPANY = "SK하이닉스"  # ← 기본 회사명 (입력 없을 때만 사용)
# FEEDS는 COMPANY 변수에 따라 동적으로 생성됩니다
LANGUAGE = "ko"
OUT_PATH = pathlib.Path("data/news_store.json")
TIMEOUT = 10
MAX_PER_FEED = 50       # 피드당 최대 수집
USER_AGENT = "Mozilla/5.0 (RAG-Ingest/1.0)"
# =========================================

OUT_PATH.parent.mkdir(parents=True, exist_ok=True)

# 고급 키워드/별칭 로직 제거: COMPANY 문자열 그대로로만 필터링합니다.

def build_keyword_feeds(company: str) -> List[str]:
    """회사명 기반 키워드 RSS 목록 생성 (Google News)"""
    company = (company or "").strip()
    if not company:
        return []
    
    # 기본 검색어
    q = quote_plus(company)
    feeds = [
        f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko",
    ]
    
    # 범용적인 추가 키워드 (모든 회사에 적용)
    feeds.extend([
        f"https://news.google.com/rss/search?q={q}+%EC%A3%BC%EA%B0%80&hl=ko&gl=KR&ceid=KR:ko",
        f"https://news.google.com/rss/search?q={q}+%EC%8B%9C%EC%9E%A5&hl=ko&gl=KR&ceid=KR:ko",
    ])
    
    return feeds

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

def parse_feed_with_requests(feed_url: str):
    """피드를 bytes로 받아 파싱(인코딩 문제 최소화). 실패시 기본 파싱 fallback"""
    try:
        r = requests.get(
            feed_url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml,application/xml;q=0.9,*/*;q=0.8"},
            timeout=TIMEOUT,
        )
        if r.status_code == 200 and r.content:
            return feedparser.parse(r.content)
    except requests.RequestException:
        pass
    return feedparser.parse(feed_url, request_headers={"User-Agent": USER_AGENT})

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
    # 깨진 한글만 제거 (EUC-KR 등에서 잘못 디코딩된 문자)
    s = re.sub(r"[\x80-\x9F\xE0-\xFF]", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()

def is_garbled_text(text: str) -> bool:
    """텍스트가 깨졌는지 확인 (비ASCII 문자 비율로 판단)"""
    if not text:
        return False
    # 깨진 한글 문자 비율이 20% 이상이면 깨진 것으로 간주
    garbled_count = len(re.findall(r"[\x80-\x9F\xE0-\xFF]", text))
    total_chars = len(text)
    if total_chars == 0:
        return False
    return (garbled_count / total_chars) > 0.2

def fetch_html(url: str) -> Optional[str]:
    try:
        r = requests.get(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
            },
            timeout=TIMEOUT,
        )
        if r.status_code == 200:
            # 개선된 인코딩 처리 (EUC-KR 등)
            try:
                if not r.encoding or r.encoding.lower() in ("iso-8859-1", "us-ascii"):
                    r.encoding = r.apparent_encoding or r.encoding
            except Exception:
                pass
            text = r.text or ""
            if text:
                return text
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

def extract_canonical_url(html_text: str, base_url: str) -> Optional[str]:
    try:
        soup = BeautifulSoup(html_text, "html.parser")
        # <link rel="canonical" href="...">
        link_tag = soup.find("link", attrs={"rel": ["canonical", "Canonical"]})
        href = link_tag.get("href") if link_tag else None
        if not href:
            # og:url
            og = soup.find("meta", attrs={"property": "og:url"})
            if og and og.get("content"):
                href = og.get("content")
        if not href:
            return None
        # 절대 URL 보장
        try:
            from urllib.parse import urljoin
            return urljoin(base_url, href)
        except Exception:
            return href
    except Exception:
        return None

 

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
    final_url = link
    if link:
        html_text = fetch_html(link)
        best_text = ""
        if html_text:
            extracted1 = extract_article_bs(html_text)
            if extracted1 and len(extracted1) > len(best_text):
                best_text = extracted1
            # canonical 재요청
            canonical_url = extract_canonical_url(html_text, link)
            if canonical_url and "news.google." not in canonical_url:
                html_text2 = fetch_html(canonical_url)
                if html_text2:
                    extracted2 = extract_article_bs(html_text2)
                    if extracted2 and len(extracted2) > len(best_text):
                        best_text = extracted2
                        final_url = canonical_url
            # 내용 채택
            if best_text and len(best_text) > max(300, len(summary_text)):
                content = best_text
        # 사이트명 보완
        if not source:
            try:
                netloc = urlparse(final_url or link).netloc
                if netloc:
                    source = netloc
            except Exception:
                pass

    return {
        "제목": title or "(제목 없음)",
        "내용": content or summary_text or "(내용 없음)",
        "출처": source,
        "url": final_url or link,
        "작성시각": published_iso,
        "언어": LANGUAGE
    }

def entry_title_and_summary(entry) -> str:
    title = strip_text(getattr(entry, "title", "") or "")
    raw_summary = ""
    if getattr(entry, "content", None):
        try:
            raw_summary = entry.content[0].value or ""
        except Exception:
            raw_summary = ""
    if not raw_summary:
        raw_summary = getattr(entry, "summary", "") or ""
    summary_text = strip_text(re.sub(r"<[^>]+>", " ", raw_summary))
    return f"{title} {summary_text}"

def sort_desc_by_time(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(items, key=lambda x: x.get("작성시각", ""), reverse=True)

def ingest_company(company: str, feeds: List[str]) -> int:
    """고정 FEEDS에서 COMPANY로 필터링하여 저장"""
    company = (company or "").strip()
    if not company:
        return 0

    store = load_store()
    if company not in store:
        store[company] = {}

    # 단순 문자열 포함으로만 필터링 → 모든 피드에서 후보를 모아 최신순 상위 N개만 저장
    company_lc = company.lower()

    candidates: List[Dict[str, Any]] = []
    seen_urls = set()
    for feed_url in feeds:
        print(f"[DEBUG] 피드 확인: {feed_url}")
        # 피드를 바이트로 받아 파싱하여 한글 인코딩 문제 최소화
        d = parse_feed_with_requests(feed_url)
        feed_title = (d.feed.get("title") if d and d.get("feed") else "") or ""
        entries = d.entries or []
        print(f"[DEBUG] {feed_title}: {len(entries)}개 항목")

        per_feed_candidates: List[Dict[str, Any]] = []
        for e in entries:
            # 1) RSS 제목+요약에 회사명이 있으면 통과
            early_text = entry_title_and_summary(e).lower()
            entry_title = getattr(e, "title", "") or ""
            # 깨진 텍스트는 제외
            if is_garbled_text(early_text):
                print(f"[DEBUG] 깨진 텍스트 제외: {entry_title[:50]}...")
                continue
            early_hit = company_lc in early_text

            # 2) 본문까지 추출 후 재검증
            rec = entry_to_record(e, feed_title)
            # 최종 결과도 깨진 텍스트 체크
            if is_garbled_text(rec["제목"]) or is_garbled_text(rec["내용"]):
                print(f"[DEBUG] 최종 깨진 텍스트 제외: {rec['제목'][:50]}...")
                continue
            combined_text = f"{rec['제목']} {rec['내용']}".lower()
            content_hit = company_lc in combined_text

            if not (early_hit or content_hit):
                print(f"[DEBUG] 키워드 매칭 실패: {entry_title[:50]}...")
                continue

            url_key = (rec.get("url") or "").strip().lower()
            if url_key and url_key in seen_urls:
                print(f"[DEBUG] 중복 URL 제외: {entry_title[:50]}...")
                continue
            if url_key:
                seen_urls.add(url_key)

            per_feed_candidates.append(rec)
            print(f"[DEBUG] 후보 추가: {rec['제목'][:50]}...")
            time.sleep(0.05)

        # 피드별 최신순 상위 N개만 선별
        per_feed_candidates.sort(key=lambda x: x.get("작성시각", ""), reverse=True)
        candidates.extend(per_feed_candidates[:MAX_PER_FEED])
        print(f"[DEBUG] {feed_title}: {len(per_feed_candidates)}개 후보 선별")

    # 전체 최신순 정렬 (피드별 상한만 적용)
    candidates.sort(key=lambda x: x.get("작성시각", ""), reverse=True)
    max_total = MAX_PER_FEED * max(1, len(feeds))
    selected = candidates[:max_total]

    saved = 0
    for rec in selected:
        day = date_key(rec["작성시각"])
        store[company].setdefault(day, [])
        day_list = store[company][day]
        if rec["url"] and exists_url(day_list, rec["url"]):
            continue
        day_list.append(rec)
        store[company][day] = sort_desc_by_time(day_list)
        saved += 1

    atomic_write(store)
    return saved

 

if __name__ == "__main__":
    # COMPANY에 맞는 Google News RSS 피드 생성
    feeds = build_keyword_feeds(COMPANY)
    print(f"[{COMPANY}] 생성된 RSS 피드: {len(feeds)}개")
    for i, feed in enumerate(feeds, 1):
        print(f"  {i}. {feed}")
    print()
    
    total = ingest_company(COMPANY, feeds)
    print(f"[{COMPANY}] 저장 개수: {total}  → 파일: {OUT_PATH}")

