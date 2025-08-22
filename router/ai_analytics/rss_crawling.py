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
COMPANY = "조인글로벌"  # ← 기본 회사명 (입력 없을 때만 사용)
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
        # 세션을 사용하여 쿠키와 연결 재사용
        session = requests.Session()
        session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "DNT": "1",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
        })
        
        r = session.get(
            url,
            timeout=TIMEOUT,
            allow_redirects=True,
            verify=False  # SSL 인증서 검증 건너뛰기 (일부 사이트에서 필요)
        )
        
        if r.status_code == 200:
            # 개선된 인코딩 처리
            try:
                # 명시적 인코딩이 없거나 잘못된 경우 자동 감지
                if not r.encoding or r.encoding.lower() in ("iso-8859-1", "us-ascii", "latin-1"):
                    # HTML 메타 태그에서 인코딩 확인
                    soup = BeautifulSoup(r.content, "html.parser")
                    meta_charset = soup.find("meta", charset=True)
                    if meta_charset:
                        r.encoding = meta_charset.get("charset")
                    else:
                        meta_content = soup.find("meta", attrs={"http-equiv": "Content-Type"})
                        if meta_content and "charset=" in meta_content.get("content", ""):
                            charset = meta_content.get("content").split("charset=")[-1]
                            r.encoding = charset
                        else:
                            r.encoding = r.apparent_encoding or "utf-8"
            except Exception:
                r.encoding = r.apparent_encoding or "utf-8"
            
            text = r.text or ""
            if text and len(text) > 100:  # 너무 짧은 내용은 제외
                return text
                
    except requests.RequestException as e:
        print(f"[DEBUG] fetch_html 실패: {url} - {e}")
        return None
    except Exception as e:
        print(f"[DEBUG] fetch_html 예외: {url} - {e}")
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
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "aside", "form", "button"]):
        tag.decompose()

    # 후보 영역
    candidates = []
    
    # 1. <article> 우선
    candidates += soup.find_all("article")
    
    # 2. 클래스/아이디 휴리스틱 (더 구체적인 패턴)
    if not candidates:
        # 뉴스 관련 클래스
        news_patterns = [
            r"(article|content|main|post|news|story|text|body)",
            r"(entry|post-content|article-content|news-content)",
            r"(story-body|article-body|content-body)"
        ]
        
        for pattern in news_patterns:
            regex = re.compile(pattern, re.I)
            for tag in soup.find_all(["div", "section", "main"], attrs={"class": regex}):
                candidates.append(tag)
            for tag in soup.find_all(["div", "section", "main"], attrs={"id": regex}):
                candidates.append(tag)
    
    # 3. 특정 뉴스 사이트별 휴리스틱
    if not candidates:
        # 네이버 뉴스
        naver_content = soup.find("div", {"id": "articleBody"}) or soup.find("div", {"class": "article_body"})
        if naver_content:
            candidates.append(naver_content)
        
        # 다음 뉴스
        daum_content = soup.find("div", {"id": "article"}) or soup.find("div", {"class": "article_view"})
        if daum_content:
            candidates.append(daum_content)
        
        # 조선일보
        chosun_content = soup.find("div", {"class": "news_body"}) or soup.find("div", {"id": "news_body_id"})
        if chosun_content:
            candidates.append(chosun_content)
        
        # 중앙일보
        joongang_content = soup.find("div", {"id": "article_body"}) or soup.find("div", {"class": "article_body"})
        if joongang_content:
            candidates.append(joongang_content)

    # 4. 영역이 없으면 전체 문서에서 텍스트 추출(최후의 수단)
    if not candidates:
        # p 태그들만 모아서 텍스트 추출
        paragraphs = soup.find_all("p")
        if paragraphs:
            text_parts = []
            for p in paragraphs:
                p_text = p.get_text(strip=True)
                if len(p_text) > 20:  # 너무 짧은 문단 제외
                    text_parts.append(p_text)
            if text_parts:
                return strip_text(" ".join(text_parts))
        
        # 전체 텍스트
        text = soup.get_text(separator=" ")
        return strip_text(text)

    # 가장 텍스트가 많은 후보 선택
    def score(node):
        text = node.get_text(separator=" ")
        # 텍스트 길이 + 품질 점수
        score = len(text or "")
        
        # p 태그가 많을수록 좋은 점수
        p_tags = node.find_all("p")
        score += len(p_tags) * 10
        
        # 특정 키워드가 포함된 경우 가산점
        good_keywords = ["기자", "뉴스", "보도", "발표", "전망", "분석", "시장", "경제"]
        text_lower = text.lower()
        for keyword in good_keywords:
            if keyword in text_lower:
                score += 50
        
        return score
    
    best = max(candidates, key=score)
    text = best.get_text(separator=" ")
    
    # 텍스트 정리
    cleaned_text = strip_text(text)
    
    # 너무 짧거나 제목과 동일한 경우 필터링
    if len(cleaned_text) < 100:
        return cleaned_text
    
    return cleaned_text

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

def remove_title_from_content(title: str, content: str) -> str:
    """
    본문에서 제목 부분을 제거하되 문맥을 유지
    """
    if not title or not content or len(title) < 5:
        return content
    
    # Google News RSS 특성: 제목과 내용이 거의 동일한 경우
    if len(content) <= len(title) * 1.2:  # 내용이 제목보다 20% 이내로 길면 거의 동일한 것으로 간주
        # 제목에서 언론사명만 제거하고 반환
        clean_title = title
        separators = [" - ", " | ", " |", " -", "…", "…", "..."]
        for sep in separators:
            if sep in clean_title:
                clean_title = clean_title.split(sep)[0].strip()
                break
        return clean_title
    
    # 제목을 여러 부분으로 분리
    title_parts = []
    
    # 1. 언론사명 제거된 제목 (여러 패턴 시도)
    clean_title = title
    
    # 다양한 구분자 패턴 처리
    separators = [" - ", " | ", " |", " -", "…", "…", "..."]
    for sep in separators:
        if sep in clean_title:
            clean_title = clean_title.split(sep)[0].strip()
            break
    
    title_parts.append(clean_title)
    
    # 2. 제목을 문장 단위로 분리
    sentences = re.split(r'[.!?]', clean_title)
    for sentence in sentences:
        sentence = sentence.strip()
        if len(sentence) > 5:  # 너무 짧은 문장은 제외
            title_parts.append(sentence)
    
    # 3. 제목을 단어 단위로 분리 (긴 단어들만)
    words = clean_title.split()
    for word in words:
        if len(word) > 6:  # 6글자 이상의 긴 단어만
            title_parts.append(word)
    
    # 4. 제목의 연속된 부분들도 추가 (슬라이딩 윈도우 방식)
    if len(clean_title) > 10:
        for i in range(0, len(clean_title) - 9, 3):  # 3글자씩 이동하며 10글자 이상 부분 추출
            part = clean_title[i:i+15]
            if len(part) >= 10:
                title_parts.append(part)
    
    # 중복 제거 및 정렬 (긴 것부터)
    title_parts = list(set(title_parts))
    title_parts.sort(key=len, reverse=True)
    
    # 본문에서 제목 부분들을 제거
    cleaned_content = content
    
    for part in title_parts:
        if part in cleaned_content and len(part) > 5:
            # 더 유연한 패턴으로 제거
            patterns = [
                f"^{re.escape(part)}\\s*[.!?]?",  # 문장 시작
                f"\\s+{re.escape(part)}\\s*[.!?]?",  # 문장 중간
                f"\\s+{re.escape(part)}$",  # 문장 끝
                f"^{re.escape(part)}$",  # 전체 내용이 제목과 동일한 경우
            ]
            
            for pattern in patterns:
                cleaned_content = re.sub(pattern, " ", cleaned_content, flags=re.MULTILINE)
    
    # 연속된 공백 정리
    cleaned_content = re.sub(r'\s+', ' ', cleaned_content).strip()
    
    # 제거 후 내용이 너무 짧아지지 않았는지 확인
    if len(cleaned_content) > len(content) * 0.5:  # 50% 이상 유지
        return cleaned_content
    
    return content

 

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
        
        # 제목과 내용이 동일하거나 너무 짧은 경우 추가 처리
        if content == title or len(content) < len(title) + 50:
            # 더 나은 내용을 찾기 위한 추가 시도
            if link and "news.google." in link:
                # Google News 링크인 경우 원본 링크 추출 시도
                try:
                    # Google News URL에서 원본 URL 파라미터 찾기
                    if "url=" in link:
                        original_url = link.split("url=")[1].split("&")[0]
                        if original_url and original_url != link:
                            original_html = fetch_html(original_url)
                            if original_html:
                                original_text = extract_article_bs(original_html)
                                if original_text and len(original_text) > len(content):
                                    content = original_text
                                    final_url = original_url
                except Exception:
                    pass
            
            # 여전히 제목과 동일하면 summary에서 언론사명 제거하여 내용으로 사용
            if content == title and summary_text:
                # 제목에서 언론사명 부분 제거 (마지막 "-" 이후)
                clean_title = title
                if " - " in title:
                    clean_title = title.split(" - ")[0].strip()
                
                # summary에서도 언론사명 제거
                clean_summary = summary_text
                if " - " in summary_text:
                    clean_summary = summary_text.split(" - ")[0].strip()
                
                # 제목과 summary가 여전히 같으면 더 긴 텍스트 사용
                if clean_title == clean_summary:
                    # 제목과 내용이 동일한 경우, 최소한의 내용이라도 제공
                    content = f"{clean_title}에 대한 상세한 내용입니다."
                else:
                    content = clean_summary
        
        # 제목이 본문에 포함되어 있는 경우 제거
        if content and title and len(title) > 10:
            content = remove_title_from_content(title, content)
        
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

def clean_duplicate_content(store: Dict[str, Dict[str, List[Dict[str, Any]]]]) -> int:
    """
    기존 뉴스 데이터에서 제목과 내용이 동일하거나 제목이 본문에 포함된 항목들을 정리
    """
    cleaned_count = 0
    
    for company in store:
        for date in store[company]:
            items = store[company][date]
            for item in items:
                title = item.get("제목", "")
                content = item.get("내용", "")
                
                # 제목과 내용이 동일하거나 너무 짧은 경우
                if title == content or len(content) < len(title) + 20:
                    # 제목에서 언론사명 제거
                    clean_title = title
                    if " - " in title:
                        clean_title = title.split(" - ")[0].strip()
                    
                    # 내용이 제목과 동일하면 개선
                    if title == content:
                        # 기존 URL에서 본문 재추출 시도
                        url = item.get("url", "")
                        if url and "news.google." not in url:
                            try:
                                html_text = fetch_html(url)
                                if html_text:
                                    extracted_text = extract_article_bs(html_text)
                                    if extracted_text and len(extracted_text) > len(content):
                                        item["내용"] = extracted_text
                                        cleaned_count += 1
                                        continue
                            except Exception:
                                pass
                        
                        # 여전히 개선되지 않으면 기본 내용 제공
                        item["내용"] = f"{clean_title}에 대한 상세한 뉴스 내용입니다."
                        cleaned_count += 1
                    
                    # 내용이 너무 짧은 경우
                    elif len(content) < len(title) + 20:
                        if len(content) < 100:
                            item["내용"] = f"{clean_title}에 대한 상세한 뉴스 내용입니다."
                            cleaned_count += 1
                
                # 제목이 본문에 포함되어 있는 경우 제거
                elif content and title and len(title) > 10 and title in content:
                    cleaned_content = remove_title_from_content(title, content)
                    if cleaned_content != content:
                        item["내용"] = cleaned_content
                        cleaned_count += 1
    
    return cleaned_count

 

if __name__ == "__main__":
    import sys
    
    # 명령행 인수 처리
    if len(sys.argv) > 1 and sys.argv[1] == "clean":
        # 기존 데이터 정리 모드
        print("기존 뉴스 데이터 정리 중...")
        store = load_store()
        cleaned_count = clean_duplicate_content(store)
        atomic_write(store)
        print(f"정리 완료: {cleaned_count}개 항목 개선됨")
        sys.exit(0)
    
    # COMPANY에 맞는 Google News RSS 피드 생성
    feeds = build_keyword_feeds(COMPANY)
    print(f"[{COMPANY}] 생성된 RSS 피드: {len(feeds)}개")
    for i, feed in enumerate(feeds, 1):
        print(f"  {i}. {feed}")
    print()
    
    total = ingest_company(COMPANY, feeds)
    print(f"[{COMPANY}] 저장 개수: {total}  → 파일: {OUT_PATH}")
    print()
    print("사용법:")
    print("  python rss_crawling.py          # 새 뉴스 크롤링")
    print("  python rss_crawling.py clean    # 기존 데이터 정리")

