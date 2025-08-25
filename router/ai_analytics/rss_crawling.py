# -*- coding: utf-8 -*-
"""
네이버 뉴스 검색 API → 기업명/대표명 검색 → 본문 추출 → JSON 저장 (최신순)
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
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional
import requests
from bs4 import BeautifulSoup
from dateutil import parser as dtparser
from urllib.parse import urlparse, quote_plus

# ========= 설정 (여기만 바꾸면 됨) =========
COMPANY = "조인글로벌"  # ← 기본 회사명 (입력 없을 때만 사용)
CEO_NAME = "김민석"  # ← 대표명 (선택사항, 비어있으면 회사명만으로 검색)
LANGUAGE = "ko"
OUT_PATH = pathlib.Path("data/news_store.json")
TIMEOUT = 10
MAX_PER_SEARCH = 100      # 검색당 최대 수집
USER_AGENT = "Mozilla/5.0 (RAG-Ingest/1.0)"

# 네이버 API 설정 (필수)
NAVER_CLIENT_ID = "FazGp0qVRAZmNJL8M_w3"      # ← 네이버 개발자센터에서 발급받은 Client ID
NAVER_CLIENT_SECRET = "jURV1n5XpD"  # ← 네이버 개발자센터에서 발급받은 Client Secret
# =========================================

OUT_PATH.parent.mkdir(parents=True, exist_ok=True)

def build_search_queries(company: str, ceo_name: str = "") -> List[str]:
    """회사명과 대표명 기반 검색 쿼리 생성"""
    company = (company or "").strip()
    ceo_name = (ceo_name or "").strip()
    
    queries = []
    
    # 대표명 + 회사명 조합만 사용
    if ceo_name and company:
        queries.append(f"{ceo_name} {company}")
    
    return queries

def now_iso() -> str:
    # 한국 시간대 (UTC+9)로 현재 시간 반환
    kst = timezone(timedelta(hours=9))
    return datetime.now(kst).replace(microsecond=0).isoformat()

def to_iso8601(dt_str: Optional[str]) -> str:
    if not dt_str:
        return now_iso()
    try:
        dt = dtparser.parse(dt_str)
        if not dt.tzinfo:
            # 시간대 정보가 없으면 한국 시간으로 가정
            kst = timezone(timedelta(hours=9))
            dt = dt.replace(tzinfo=kst)
        else:
            # 기존 시간대를 한국 시간으로 변환
            kst = timezone(timedelta(hours=9))
            dt = dt.astimezone(kst)
        return dt.replace(microsecond=0).isoformat()
    except Exception:
        return now_iso()

def format_korean_time(iso_str: str) -> str:
    """ISO 8601 시간을 한국 시간 형식으로 변환 (YYYY-MM-DD HH:MM:SS)"""
    try:
        dt = datetime.fromisoformat(iso_str.replace('Z', '+00:00'))
        if dt.tzinfo:
            # UTC 시간을 한국 시간으로 변환
            kst = timezone(timedelta(hours=9))
            dt = dt.astimezone(kst)
        # 한국 시간 형식으로 반환
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return iso_str

def date_key(korean_time: str) -> str:
    """한국 시간 형식에서 날짜 키 추출 (YYYY-MM-DD)"""
    try:
        # "YYYY-MM-DD HH:MM:SS" 형식에서 날짜 부분만 추출
        return korean_time[:10]
    except Exception:
        # 기존 ISO 형식도 지원
        return korean_time[:10]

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

def search_naver_news(query: str, start: int = 1, display: int = 100) -> Optional[Dict[str, Any]]:
    """네이버 뉴스 검색 API 호출"""
    if not NAVER_CLIENT_ID or not NAVER_CLIENT_SECRET:
        print(f"[ERROR] 네이버 API 인증 정보가 설정되지 않았습니다.")
        print(f"NAVER_CLIENT_ID와 NAVER_CLIENT_SECRET을 설정해주세요.")
        return None
    
    url = "https://openapi.naver.com/v1/search/news.json"
    headers = {
        "X-Naver-Client-Id": NAVER_CLIENT_ID,
        "X-Naver-Client-Secret": NAVER_CLIENT_SECRET,
        "User-Agent": USER_AGENT
    }
    params = {
        "query": query,
        "display": min(display, 100),  # 네이버 API 최대 100개
        "start": start,
        "sort": "date"  # 최신순 정렬
    }
    
    try:
        response = requests.get(url, headers=headers, params=params, timeout=TIMEOUT)
        if response.status_code == 200:
            return response.json()
        else:
            print(f"[ERROR] 네이버 API 호출 실패: {response.status_code} - {response.text}")
            return None
    except Exception as e:
        print(f"[ERROR] 네이버 API 호출 중 오류: {e}")
        return None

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
    
    # 제목과 내용이 거의 동일한 경우
    if len(content) <= len(title) * 1.2:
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

def naver_item_to_record(item: Dict[str, Any], query: str) -> Dict[str, Any]:
    """네이버 뉴스 검색 결과를 레코드로 변환"""
    title = strip_text(item.get("title", "") or "")
    description = strip_text(item.get("description", "") or "")
    link = item.get("link", "") or ""
    originallink = item.get("originallink", "") or ""
    pubDate = item.get("pubDate", "")
    
    # URL 결정 (원본 링크 우선, 없으면 네이버 링크)
    final_url = originallink if originallink else link
    
    # 본문 추출 시도
    content = description
    if final_url and "news.naver.com" not in final_url:
        html_text = fetch_html(final_url)
        if html_text:
            extracted_text = extract_article_bs(html_text)
            if extracted_text and len(extracted_text) > len(description):
                content = extracted_text
                
                # canonical URL 확인
                canonical_url = extract_canonical_url(html_text, final_url)
                if canonical_url and canonical_url != final_url:
                    # canonical URL에서 본문 재추출 시도
                    canonical_html = fetch_html(canonical_url)
                    if canonical_html:
                        canonical_text = extract_article_bs(canonical_html)
                        if canonical_text and len(canonical_text) > len(content):
                            content = canonical_text
                            final_url = canonical_url
    
    # 제목이 본문에 포함되어 있는 경우 제거
    if content and title and len(title) > 10:
        content = remove_title_from_content(title, content)
    
    # 출처 추출
    source = ""
    if originallink:
        try:
            netloc = urlparse(originallink).netloc
            if netloc:
                source = netloc
        except Exception:
            pass
    
    # 날짜 파싱 - 한국 시간으로 정형화
    published_iso = to_iso8601(pubDate)
    published_korean = format_korean_time(published_iso)
    
    return {
        "제목": title or "(제목 없음)",
        "내용": content or description or "(내용 없음)",
        "출처": source,
        "url": final_url or link,
        "작성시각": published_korean,
        "언어": LANGUAGE
    }

def sort_desc_by_time(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """한국 시간 형식으로 정렬 (최신순)"""
    def parse_korean_time(time_str: str) -> datetime:
        try:
            # "YYYY-MM-DD HH:MM:SS" 형식을 파싱
            return datetime.strptime(time_str, "%Y-%m-%d %H:%M:%S")
        except Exception:
            # 기존 ISO 형식도 지원
            try:
                return datetime.fromisoformat(time_str.replace('Z', '+00:00'))
            except Exception:
                return datetime.min
    
    return sorted(items, key=lambda x: parse_korean_time(x.get("작성시각", "")), reverse=True)

def ingest_company(company: str, ceo_name: str = "") -> int:
    """네이버 뉴스 검색 API로 기업 뉴스 수집"""
    company = (company or "").strip()
    if not company:
        return 0

    store = load_store()
    if company not in store:
        store[company] = {}

    # 검색 쿼리 생성
    search_queries = build_search_queries(company, ceo_name)
    print(f"[{company}] 검색 쿼리: {search_queries}")
    
    if not search_queries:
        print(f"[ERROR] 검색 쿼리를 생성할 수 없습니다.")
        return 0

    candidates: List[Dict[str, Any]] = []
    seen_urls = set()
    
    for query in search_queries:
        print(f"[DEBUG] 검색 쿼리: {query}")
        
        # 네이버 뉴스 검색 API 호출
        search_result = search_naver_news(query, start=1, display=MAX_PER_SEARCH)
        if not search_result:
            print(f"[DEBUG] 검색 결과 없음: {query}")
            continue
        
        items = search_result.get("items", [])
        total = search_result.get("total", 0)
        print(f"[DEBUG] {query}: {len(items)}개 항목 (전체 {total}개)")
        
        for item in items:
            # 깨진 텍스트 체크
            title = item.get("title", "") or ""
            description = item.get("description", "") or ""
            if is_garbled_text(title) or is_garbled_text(description):
                print(f"[DEBUG] 깨진 텍스트 제외: {title[:50]}...")
                continue
            
            # 레코드 변환
            rec = naver_item_to_record(item, query)
            
            # 최종 결과도 깨진 텍스트 체크
            if is_garbled_text(rec["제목"]) or is_garbled_text(rec["내용"]):
                print(f"[DEBUG] 최종 깨진 텍스트 제외: {rec['제목'][:50]}...")
                continue
            
            # 중복 URL 체크
            url_key = (rec.get("url") or "").strip().lower()
            if url_key and url_key in seen_urls:
                print(f"[DEBUG] 중복 URL 제외: {rec['제목'][:50]}...")
                continue
            if url_key:
                seen_urls.add(url_key)
            
            candidates.append(rec)
            print(f"[DEBUG] 후보 추가: {rec['제목'][:50]}...")
            time.sleep(0.1)  # API 호출 제한 고려
    
    # 전체 최신순 정렬
    candidates.sort(key=lambda x: x.get("작성시각", ""), reverse=True)
    
    # 저장
    saved = 0
    for rec in candidates:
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
                        if url and "news.naver.com" not in url:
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
    
    # 네이버 API 인증 정보 확인
    if not NAVER_CLIENT_ID or not NAVER_CLIENT_SECRET:
        print("=" * 60)
        print("네이버 뉴스 검색 API 인증 정보가 설정되지 않았습니다.")
        print("다음 단계를 따라 설정해주세요:")
        print("1. https://developers.naver.com/apps/#/list 에서 애플리케이션 등록")
        print("2. 'Application > 애플리케이션 등록'에서 '뉴스 검색' API 선택")
        print("3. 발급받은 Client ID와 Client Secret을 코드 상단에 설정")
        print("=" * 60)
        sys.exit(1)
    
    # 명령행 인수 처리
    if len(sys.argv) > 1 and sys.argv[1] == "clean":
        # 기존 데이터 정리 모드
        print("기존 뉴스 데이터 정리 중...")
        store = load_store()
        cleaned_count = clean_duplicate_content(store)
        atomic_write(store)
        print(f"정리 완료: {cleaned_count}개 항목 개선됨")
        sys.exit(0)
    
    # 회사명과 대표명 설정
    target_company = COMPANY
    target_ceo = CEO_NAME
    
    # 명령행에서 회사명과 대표명 지정 가능
    if len(sys.argv) > 1:
        target_company = sys.argv[1]
    if len(sys.argv) > 2:
        target_ceo = sys.argv[2]
    
    print(f"[{target_company}] 네이버 뉴스 검색 시작")
    if target_ceo:
        print(f"대표명: {target_ceo}")
    print()
    
    total = ingest_company(target_company, target_ceo)
    print(f"[{target_company}] 저장 개수: {total}  → 파일: {OUT_PATH}")

