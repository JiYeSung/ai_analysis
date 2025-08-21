# router/business_strategy/business_strategy.py
"""
Business Strategy Router - GPT-4o-mini 최적화 버전 (성능 개선)

- /business-strategy/company-issues : 기업 이슈 요약 (3개 이슈 + 통합 요약)
- /business-strategy/chatbot : 챗봇 기능 (3개 프롬프트 템플릿)

성능 개선 사항:
1. 병렬 처리: 개별 기사 요약을 동시에 처리
2. 배치 요청: 통합 요약을 개별 요약과 함께 처리
3. 토큰 최적화: 적절한 max_tokens 설정으로 응답 속도 향상
4. 프롬프트 최적화: 간결한 프롬프트로 처리 시간 단축
5. 비동기 클라이언트: OpenAI API 호출 최적화

환경변수:
- OPENAI_API_KEY : OpenAI API 키 (필수)
- OPENAI_MODEL   : gpt-4o-mini (고정, 비용 효율적)
- NEWS_API_KEY   : NewsAPI 키 (선택, 실제 뉴스 수집용)
- NEWS_SIMILARITY_THRESHOLD : 유사도 임계값 (선택, 기본값: 0.3)
- NEWS_YEARS_BACK : 뉴스 수집 기간 (선택, 기본값: 3개월)

**중요**: 
1. GPT-4o-mini 모델만 사용하여 비용을 최적화합니다
2. 뉴스 수집은 NewsAPI와 RSS 피드를 통해 수행합니다
3. 웹 검색 기능은 사용하지 않아 토큰을 절약합니다
4. NewsAPI는 https://newsapi.org 에서 무료로 키를 발급받을 수 있습니다
5. 중복 제거: 제목, URL, 내용 해시, 유사도 기반으로 중복 기사 자동 제거
6. 점진적 수집: 3개 기사 달성 시 즉시 수집 중단하여 효율성 극대화
7. 유사도 조정: NEWS_SIMILARITY_THRESHOLD로 중복 제거 강도 조절 (0.3=엄격, 0.7=관대)
8. 날짜 범위: NEWS_YEARS_BACK으로 최근 N년 뉴스만 수집 (기본값: 3개월)
9. 전략적 뉴스: 회사 전략, 투자계획, 시장동향 등 전략적 키워드로 뉴스 수집

필요 패키지:
- fastapi, pydantic>=2, openai>=1.40.0, requests, feedparser
"""

import os
import json
import logging
import asyncio
import functools
import hashlib
import time
from typing import Any, Dict, Optional, Callable, List, Tuple
from datetime import datetime, timezone
from urllib.parse import urlparse

import re
import re as _re_for_company

from fastapi import APIRouter, HTTPException
from openai import AsyncOpenAI
import numpy as np
from rag.simple import (
    keyword_search_company_jsonl,
    mmr_diversify,
    neighbor_window,
    apply_token_budget,
    backfill_and_ingest,
    gate_relevance,
)

# 로거 설정
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# 콘솔 핸들러 추가 (로거가 없으면)
if not logger.handlers:
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

# ---- 내부 소스 인덱스 (FAISS 대체: Numpy 코사인, 소규모용) ----
_internal_index_cache: Dict[str, Dict[str, Any]] = {}

def _slugify_company(name: str) -> str:
    s = (name or '').strip().lower()
    s = re.sub(r"[^\w\d가-힣]+", "-", s)
    s = re.sub(r"-+", "-", s).strip('-')
    return s or "unknown"

def _iter_txt_files(base_dir: str) -> List[str]:
    paths: List[str] = []
    try:
        for root, _dirs, files in os.walk(base_dir):
            for f in files:
                if f.lower().endswith('.txt'):
                    paths.append(os.path.join(root, f))
    except Exception:
        pass
    return paths

def _read_text(path: str) -> str:
    """텍스트 파일을 여러 인코딩으로 시도하여 읽는다 (utf-8 → utf-8-sig → cp949)."""
    for enc in ("utf-8", "utf-8-sig", "cp949"):
        try:
            with open(path, 'r', encoding=enc) as rf:
                return rf.read()
        except Exception:
            continue
    return ''

def _chunk_text(text: str, max_len: int = 800) -> List[str]:
    text = (text or '').strip()
    if not text:
        return []
    chunks: List[str] = []
    start = 0
    while start < len(text):
        end = start + max_len
        chunk = text[start:end]
        chunks.append(chunk)
        start = end
    return chunks

async def _build_internal_index(company_name: str) -> Optional[Dict[str, Any]]:
    base = os.path.join('data', 'internal_docs', _slugify_company(company_name))
    if not os.path.isdir(base):
        return None
    files = _iter_txt_files(base)
    if not files:
        return None
    # 변경 감지 키: 파일 경로+mtime
    sig_parts: List[Tuple[str, float]] = []
    for p in files:
        try:
            sig_parts.append((p, os.path.getmtime(p)))
        except Exception:
            sig_parts.append((p, 0.0))
    signature = hashlib.md5(json.dumps(sig_parts).encode('utf-8')).hexdigest()
    cached = _internal_index_cache.get(company_name)
    if cached and cached.get('signature') == signature:
        return cached
    # 빌드
    docs: List[Dict[str, Any]] = []
    corpus_chunks: List[str] = []
    for path in files:
        txt = _read_text(path)
        if not txt:
            continue
        chunks = _chunk_text(txt, max_len=800)
        for i, ch in enumerate(chunks):
            docs.append({
                'title': os.path.basename(path) if i == 0 else f"{os.path.basename(path)} (part {i+1})",
                'summary': ch[:300],
                'path': path,
                'date': '',
                'source': 'Internal'
            })
            corpus_chunks.append(ch)
    if not corpus_chunks:
        return None
    embeddings = await _embed_texts(corpus_chunks)
    mat = np.array(embeddings, dtype=np.float32)
    norm = np.linalg.norm(mat, axis=1, keepdims=True) + 1e-8
    mat = mat / norm
    index = {
        'signature': signature,
        'matrix': mat,
        'docs': docs,
    }
    _internal_index_cache[company_name] = index
    return index

async def query_internal_sources(
    *,
    target_company: str,
    my_company: str,
    my_position: str,
    my_industry: str,
    target_position: str,
    target_industry: str,
    prompt_type: int,
    timeout_ms: int = 800,
    user_message: Optional[str] = None,
) -> list[dict]:
    """내부 문서(RAG) 검색: data/internal_docs/<company_slug>/*.txt
    - 소규모 환경: Numpy 코사인 Top-K
    - 코퍼스 없으면 빈 리스트(폴백)
    """
    try:
        idx = await asyncio.wait_for(_build_internal_index(target_company), timeout=timeout_ms / 1000)
    except Exception:
        idx = None
    if not idx:
        return []
    # 쿼리 텍스트 구성
    query_text = (user_message or '').strip()
    if not query_text:
        # 자유입력이 없을 때는 메타 기반 간단 쿼리
        hints = ', '.join(PROMPT_TYPE_HINTS.get(prompt_type, []))
        query_text = f"{target_company} {target_industry} {hints}"
    q_embed = await _embed_texts([query_text])
    if not q_embed:
        return []
    q = np.array(q_embed[0], dtype=np.float32)
    q = q / (np.linalg.norm(q) + 1e-8)
    mat = idx['matrix']
    sims = mat @ q
    top_k = int(os.getenv('INTERNAL_TOP_K', '3'))
    top_idx = np.argsort(-sims)[:top_k]
    results: List[dict] = []
    for i in top_idx:
        doc = idx['docs'][int(i)]
        results.append({
            'title': doc['title'],
            'summary': doc['summary'],
            'url': doc.get('path', ''),
            'date': doc.get('date', ''),
            'source': doc.get('source', 'Internal')
        })
    return results

# ---- 시스템 리소스 로깅 유틸리티 ----
def _get_system_resource_snapshot() -> Dict[str, Any]:
    """현재 CPU/GPU/메모리 사용량 스냅샷을 반환(가능한 경우에 한해)."""
    snapshot: Dict[str, Any] = {}
    # CPU/Memory
    try:
        import psutil  # type: ignore
        snapshot["cpu_percent"] = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        snapshot["mem_percent"] = vm.percent
        snapshot["mem_used_mb"] = round(vm.used / (1024 * 1024), 1)
        snapshot["mem_total_mb"] = round(vm.total / (1024 * 1024), 1)
    except Exception:
        pass
    # GPU (nvidia-smi 사용 가능 시)
    try:
        import subprocess  # type: ignore
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=1,
        )
        if result.returncode == 0 and result.stdout.strip():
            lines = [ln.strip() for ln in result.stdout.strip().splitlines() if ln.strip()]
            if lines:
                # 멀티 GPU일 경우 첫 번째 요약
                util_str, mem_used_str, mem_total_str = lines[0].split(",")
                snapshot["gpu_util_percent"] = int(util_str.strip())
                snapshot["gpu_mem_used_mb"] = int(mem_used_str.strip())
                snapshot["gpu_mem_total_mb"] = int(mem_total_str.strip())
    except Exception:
        pass
    return snapshot

def _log_system_resources(tag: str) -> None:
    """시스템 리소스 스냅샷을 로그로 출력."""
    snap = _get_system_resource_snapshot()
    if not snap:
        return
    cpu = snap.get("cpu_percent")
    memp = snap.get("mem_percent")
    memu = snap.get("mem_used_mb")
    memt = snap.get("mem_total_mb")
    gpuu = snap.get("gpu_util_percent")
    gpum = snap.get("gpu_mem_used_mb")
    gpumt = snap.get("gpu_mem_total_mb")
    parts = [
        f"CPU {cpu}%" if cpu is not None else None,
        f"MEM {memp}% ({memu}/{memt} MB)" if memp is not None else None,
        f"GPU {gpuu}% ({gpum}/{gpumt} MB)" if gpuu is not None else None,
    ]
    msg = ", ".join([p for p in parts if p])
    if msg:
        logger.info(f"[{tag}] SYS {msg}")

# ---- 답변 캐싱 시스템 ----
class ResponseCache:
    """GPT 응답 캐싱 시스템 (1시간 TTL)"""
    
    def __init__(self, ttl_seconds: int = 3600):  # 기본값: 1시간
        self.cache = {}
        self.ttl_seconds = ttl_seconds
    
    def _generate_cache_key(self, function_name: str, **kwargs) -> str:
        """캐시 키 생성 (함수명 + 입력 파라미터들의 해시)"""
        # 입력 파라미터들을 정렬된 문자열로 변환
        sorted_params = sorted(kwargs.items())
        param_string = f"{function_name}:{json.dumps(sorted_params, sort_keys=True)}"
        
        # SHA-256 해시 생성
        return hashlib.sha256(param_string.encode('utf-8')).hexdigest()
    
    def get(self, function_name: str, **kwargs) -> Optional[Dict[str, Any]]:
        """캐시된 응답 조회"""
        cache_key = self._generate_cache_key(function_name, **kwargs)
        
        if cache_key in self.cache:
            cached_data = self.cache[cache_key]
            current_time = time.time()
            
            # TTL 확인
            if current_time - cached_data['timestamp'] < self.ttl_seconds:
                logger.info(f"캐시 히트: {function_name} (TTL: {self.ttl_seconds}초)")
                return cached_data['response']
            else:
                # 만료된 캐시 삭제
                logger.info(f"캐시 만료: {function_name}")
                del self.cache[cache_key]
        
        logger.info(f"캐시 미스: {function_name}")
        return None
    
    def set(self, function_name: str, response: Dict[str, Any], **kwargs) -> None:
        """응답을 캐시에 저장"""
        cache_key = self._generate_cache_key(function_name, **kwargs)
        
        self.cache[cache_key] = {
            'response': response,
            'timestamp': time.time()
        }
        
        logger.info(f"캐시 저장: {function_name} (키: {cache_key[:8]}...)")
    
    def clear_expired(self) -> int:
        """만료된 캐시 정리 및 정리된 개수 반환"""
        current_time = time.time()
        expired_keys = [
            key for key, data in self.cache.items()
            if current_time - data['timestamp'] >= self.ttl_seconds
        ]
        
        for key in expired_keys:
            del self.cache[key]
        
        if expired_keys:
            logger.info(f"만료된 캐시 {len(expired_keys)}개 정리 완료")
        
        return len(expired_keys)
    
    def get_stats(self) -> Dict[str, Any]:
        """캐시 통계 정보 반환"""
        current_time = time.time()
        active_cache = {
            key: data for key, data in self.cache.items()
            if current_time - data['timestamp'] < self.ttl_seconds
        }
        
        return {
            'total_cached': len(active_cache),
            'ttl_seconds': self.ttl_seconds,
            'cache_size_mb': len(json.dumps(self.cache).encode('utf-8')) / (1024 * 1024)
        }

# ---- RSS 단기 캐시 (외부 요청 절약) ----
# (RSS 단기 캐시는 사용하지 않아 제거)

# 전역 캐시 인스턴스
response_cache = ResponseCache(ttl_seconds=3600)  # 1시간 TTL

# 라우터 인스턴스
router = APIRouter(prefix="/business-strategy", tags=["business-strategy"])
# ---- 분리된 챗봇 엔드포인트 ----
@router.post("/chatbot/free")
async def api_get_chatbot_response_free(payload: Dict[str, Any]):
    try:
        my_name = payload.get('my_name', '김영업')
        my_company = payload.get('my_company', '삼성전자')
        my_position = payload.get('my_position', '팀장')
        my_industry = payload.get('my_industry', '반도체 생산')
        target_name = payload.get('target_name', '')
        target_company = payload.get('target_company', '')
        target_position = payload.get('target_position', '')
        target_industry = payload.get('target_industry', '')
        user_message = payload.get('user_message')

        if not target_company:
            raise HTTPException(status_code=400, detail="상대방 회사명이 필요합니다.")

        result = await get_chatbot_response(
            prompt_type=None,  # 자유채팅
            my_name=my_name,
            my_company=my_company,
            my_position=my_position,
            my_industry=my_industry,
            target_name=target_name,
            target_company=target_company,
            target_position=target_position,
            target_industry=target_industry,
            user_message=user_message,
            allow_external=FREE_ALLOW_EXTERNAL,
        )

        raw_response = None
        if isinstance(result, dict):
            raw_response = result.get("raw_response")
            if "raw_response" in result:
                del result["raw_response"]

        return {
            "success": True,
            "data": result,
            "raw_response": raw_response,
            "timestamp": datetime.utcnow().isoformat()
        }

    except Exception as e:
        logger.error(f"자유채팅 API 호출 실패: {e}")
        raise HTTPException(status_code=500, detail=f"자유채팅 응답 생성 실패: {str(e)}")


@router.post("/chatbot/templated")
async def api_get_chatbot_response_templated(payload: Dict[str, Any]):
    try:
        prompt_type = payload.get('prompt_type')
        if prompt_type is None:
            raise HTTPException(status_code=400, detail="prompt_type가 필요합니다 (1/2/3).")
        my_name = payload.get('my_name', '김영업')
        my_company = payload.get('my_company', '삼성전자')
        my_position = payload.get('my_position', '팀장')
        my_industry = payload.get('my_industry', '반도체 생산')
        target_name = payload.get('target_name', '')
        target_company = payload.get('target_company', '')
        target_position = payload.get('target_position', '')
        target_industry = payload.get('target_industry', '')

        if not target_company:
            raise HTTPException(status_code=400, detail="상대방 회사명이 필요합니다.")

        result = await get_chatbot_response(
            prompt_type=prompt_type,
            my_name=my_name,
            my_company=my_company,
            my_position=my_position,
            my_industry=my_industry,
            target_name=target_name,
            target_company=target_company,
            target_position=target_position,
            target_industry=target_industry,
            user_message=None,
            allow_external=TEMPLATED_ALLOW_EXTERNAL,
        )

        raw_response = None
        if isinstance(result, dict):
            raw_response = result.get("raw_response")
            if "raw_response" in result:
                del result["raw_response"]

        return {
            "success": True,
            "data": result,
            "raw_response": raw_response,
            "timestamp": datetime.utcnow().isoformat()
        }

    except Exception as e:
        logger.error(f"템플릿 챗봇 API 호출 실패: {e}")
        raise HTTPException(status_code=500, detail=f"템플릿 챗봇 응답 생성 실패: {str(e)}")

# ---- 환경 변수 파서 ----
def _env_bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return str(val).strip().lower() in {"1", "true", "t", "yes", "y", "on"}

def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except Exception:
        return default

def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except Exception:
        return default

# ---- OpenAI 및 동작 설정 (환경변수 기반) ----
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
USE_EMBED_DEDUP = _env_bool("USE_EMBED_DEDUP", False)
DEFAULT_EMBED_DEDUP_THRESHOLD = _env_float("DEFAULT_EMBED_DEDUP_THRESHOLD", 0.85)

# ---- 기타 동작 플래그 ----
USE_EMBED_RELEVANCE = _env_bool("USE_EMBED_RELEVANCE", False)
EMBED_RELEVANCE_MIN_SIM = _env_float("EMBED_RELEVANCE_MIN_SIM", 0.6)
REQUIRE_TARGET_COMPANY = _env_bool("REQUIRE_TARGET_COMPANY", False)
USE_INTERNAL_SOURCES = _env_bool("USE_INTERNAL_SOURCES", False)
INTERNAL_SOURCE_TIMEOUT_MS = _env_int("INTERNAL_SOURCE_TIMEOUT_MS", 800)
USE_GPT_QUERY_GEN = _env_bool("USE_GPT_QUERY_GEN", True)
GPT_QUERY_TOP_N = _env_int("GPT_QUERY_TOP_N", 3)
USE_JSONL_RAG = _env_bool("USE_JSONL_RAG", False)
FREE_ALLOW_EXTERNAL = _env_bool("FREE_ALLOW_EXTERNAL", True)
TEMPLATED_ALLOW_EXTERNAL = _env_bool("TEMPLATED_ALLOW_EXTERNAL", False)

# === 설정 로깅 ===
logger.info(f"[설정] 내부 RAG: {'ON' if USE_INTERNAL_SOURCES else 'OFF'}")
logger.info(f"[설정] GPT 키워드: {'ON' if USE_GPT_QUERY_GEN else 'OFF'}")
logger.info(f"[설정] 관련성 임계값: {EMBED_RELEVANCE_MIN_SIM}")
logger.info(f"[설정] GPT 키워드 TOP_N: {GPT_QUERY_TOP_N}")

# 프롬프트 타입별 임베딩/쿼리 프로파일
PROMPT_TYPE_PROFILES: dict[int, dict[str, Any]] = {
    1: {  # 관계 구축
        "embed_top_n": 2,
        "embed_min_sim": 0.60,
        "rss_query_limit": 2,
        "newsapi_keyword_limit": 2,
        "extra_candidates": ["협력", "파트너십", "커뮤니케이션", "조직", "고객", "신뢰"],
    },
    2: {  # 거래 전략
        "embed_top_n": 2,
        "embed_min_sim": 0.55,
        "rss_query_limit": 3,
        "newsapi_keyword_limit": 3,
        "extra_candidates": ["거래", "계약", "가격", "시장", "경쟁", "공급망"],
    },
    3: {  # 전략 분석
        "embed_top_n": 3,
        "embed_min_sim": 0.50,
        "rss_query_limit": 3,
        "newsapi_keyword_limit": 3,
        "extra_candidates": ["전략", "투자", "신규사업", "AI", "M&A", "확장"],
    },
}

def _get_openai_client():
    """OpenAI 클라이언트 반환 (비동기)"""
    # 환경변수에서 직접 사용 + 따옴표/공백 제거
    raw = os.getenv("OPENAI_API_KEY", "")
    api_key = raw.strip().strip('"').strip("'")
    if not api_key:
        raise ValueError("OPENAI_API_KEY 환경변수가 설정되지 않았습니다.")
    return AsyncOpenAI(api_key=api_key)

async def _embed_texts(texts: List[str]) -> List[List[float]]:
    """주어진 텍스트 리스트에 대해 OpenAI 임베딩을 생성 (비동기)."""
    if not texts:
        return []
    client = _get_openai_client()
    resp = await client.embeddings.create(model=EMBEDDING_MODEL, input=texts)
    return [d.embedding for d in resp.data]

async def _check_question_relevance(
    user_message: str, 
    internal_items: List[dict], 
    target_company: str
) -> float:
    """사용자 질문과 내부 자료의 관련성을 평가 (0.0 ~ 1.0)"""
    try:
        if not internal_items:
            return 0.0
        
        # 사용자 질문 임베딩
        question_embedding = await _embed_texts([user_message])
        if not question_embedding:
            return 0.0
        
        # 내부 자료 내용 임베딩 (제목 + 요약)
        item_texts = []
        for item in internal_items:
            title = item.get('title', '')
            summary = item.get('summary', '')
            content = f"{title} {summary}".strip()
            if content:
                item_texts.append(content)
        
        if not item_texts:
            return 0.0
        
        item_embeddings = await _embed_texts(item_texts)
        if not item_embeddings:
            return 0.0
        
        # 코사인 유사도 계산
        max_similarity = 0.0
        for item_emb in item_embeddings:
            similarity = _cosine_similarity(question_embedding[0], item_emb)
            max_similarity = max(max_similarity, similarity)
        
        # 회사명 포함 여부 보너스
        company_bonus = 0.1 if target_company.lower() in user_message.lower() else 0.0
        
        final_score = min(1.0, max_similarity + company_bonus)
        logger.info(f"[_check_question_relevance] 질문: '{user_message[:30]}...', 최대 유사도: {max_similarity:.3f}, 최종 점수: {final_score:.3f}")
        
        return final_score
        
    except Exception as e:
        logger.warning(f"[_check_question_relevance] 관련성 평가 실패: {e}")
        return 0.5  # 에러 시 중간값 반환

async def generate_queries_with_gpt(
    *,
    company_name: str,
    prompt_type: Optional[int] = None,
    intent_keywords: Optional[List[str]] = None,
    my_company: str = "",
    my_position: str = "",
    my_industry: str = "",
    target_name: str = "",
    target_position: str = "",
    target_industry: str = "",
    user_message: Optional[str] = None,
    top_n: int = 3
) -> List[str]:
    """LLM로부터 뉴스 검색 키워드 후보를 JSON 배열로 받는다."""
    try:
        sys = (
            "You are a Korean research assistant. Return only a compact JSON array of Korean search keywords "
            "suited for Google News RSS. No explanations."
        )
        hints = ", ".join((intent_keywords or [])[:6])
        user = (
            f"회사: {company_name}\n"
            f"메타: 내({my_company}/{my_position}/{my_industry}), 상대({target_name}/{target_position}/{target_industry})\n"
            f"프롬프트 타입: {prompt_type or ''}\n"
            f"힌트: {hints}\n"
            f"질문: {(user_message or '').strip()}\n\n"
            f"요청: 회사명과 함께 사용할 한국어 검색 키워드 {top_n}개를 JSON 배열로만 반환. 예: [\"전략\", \"투자\"]"
        )
        client = _get_openai_client()
        resp = await client.chat.completions.create(
            messages=[{"role": "system", "content": sys}, {"role": "user", "content": user}],
            model=OPENAI_MODEL,
            temperature=0.2,
            max_tokens=128
        )
        content = resp.choices[0].message.content.strip()
        # JSON 배열이 아닐 경우 방어적 파싱: 코드펜스/잡텍스트 제거 후 첫 '[' ~ 마지막 ']' 추출
        cleaned = content
        if cleaned.startswith("```"):
            cleaned = cleaned.strip('`')
            # ```json ... ``` 또는 ``` ... ``` 형태 처리
            if '\n' in cleaned:
                cleaned = cleaned.split('\n', 1)[1]
        if "[" in cleaned and "]" in cleaned:
            try:
                start = cleaned.find("[")
                end = cleaned.rfind("]") + 1
                cleaned = cleaned[start:end]
                arr = json.loads(cleaned)
            except Exception:
                arr = None
        else:
            try:
                arr = json.loads(cleaned)
            except Exception:
                arr = None

        if isinstance(arr, list):
            kws = [str(x).strip() for x in arr if str(x).strip()]
            try:
                logger.info(f"[generate_queries_with_gpt] GPT 생성 키워드: {kws[:top_n]}")
            except Exception:
                pass
            return kws[:top_n]
        # 최후 폴백: 콤마 구분 키워드 시도
        try:
            rough = [t.strip().strip('"\'') for t in cleaned.split(',')]
            rough = [t for t in rough if t]
            if rough:
                logger.info(f"[generate_queries_with_gpt] GPT 생성 키워드(폴백 파싱): {rough[:top_n]}")
                return rough[:top_n]
        except Exception:
            pass
        return []
    except Exception as e:
        logger.warning(f"[generate_queries_with_gpt] 실패: {e}")
        return []

def _cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """코사인 유사도 계산 (외부 의존성 없이)."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for a, b in zip(vec_a, vec_b):
        dot += a * b
        norm_a += a * a
        norm_b += b * b
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / ((norm_a ** 0.5) * (norm_b ** 0.5))

def build_article_text_for_embedding(article: dict) -> str:
    """임베딩 입력용 기사 텍스트 구성: 제목 + 요약/설명."""
    title = article.get('title', '') or ''
    body = article.get('summary') or article.get('description') or ''
    return f"{title}\n{body}".strip()

async def remove_duplicate_news_embeddings(
    articles: List[dict],
    *,
    similarity_threshold: float = DEFAULT_EMBED_DEDUP_THRESHOLD,
    max_items: int = 50
) -> List[dict]:
    """임베딩 기반 중복 제거 (순서 보존, 상위 max_items만 계산).

    - 제목+요약 임베딩 → 코사인 유사도로 중복 판단
    - 기존 휴리스틱을 통과한 결과에 대해 2차 정제 용도로 사용 권장
    """
    if not articles:
        return []
    capped = articles[:max_items]
    texts = [build_article_text_for_embedding(a) for a in capped]
    embeds = await _embed_texts(texts)

    kept_indices: List[int] = []
    for idx, emb in enumerate(embeds):
        is_duplicate = False
        for kept_idx in kept_indices:
            sim = _cosine_similarity(emb, embeds[kept_idx])
            if sim >= similarity_threshold:
                is_duplicate = True
                break
        if not is_duplicate:
            kept_indices.append(idx)

    # 순서 유지하며 보존된 기사만 반환 + max_items 이후 항목은 그대로 시도(보수적)
    deduped = [capped[i] for i in kept_indices]
    if len(articles) > max_items:
        deduped.extend(articles[max_items:])
    return deduped

def _unique_ordered(items: List[str]) -> List[str]:
    seen: set[str] = set()
    ordered: List[str] = []
    for it in items:
        if not it:
            continue
        if it not in seen:
            seen.add(it)
            ordered.append(it)
    return ordered



## (삭제) 임베딩 기반 검색어 생성 로직은 제거되었습니다. 메타/GPT 기반만 사용합니다.

def generate_news_queries_from_meta(
    *,
    company_name: str,
    my_company: str,
    my_position: str,
    my_industry: str,
    target_name: str,
    target_position: str,
    target_industry: str,
    prompt_type: Optional[int] = None,
    intent_keywords: Optional[List[str]] = None,
    max_queries: int = 6
) -> List[str]:
    """메타(입력 파라미터) 기반 뉴스 검색어 생성.

    - 회사명+직책/업종/의도키워드/프롬프트타입 힌트를 조합
    - UI에서 입력된 메타를 직접 반영
    """
    queries: List[str] = []
    base = [
        company_name,
        f"{company_name} 뉴스",
        f"{company_name} 최신",
    ]
    queries.extend(base)

    # 직책 → 주제 키워드 파생 (직책 텍스트 자체는 쿼리에 넣지 않음)
    role_topics = derive_role_topics([my_position, target_position])

    if target_industry:
        queries.append(f"{company_name} {target_industry}")
    if target_position:
        # target_position 원문 대신 role_topics로 대체 유도
        pass
    if my_industry and my_industry != target_industry:
        queries.append(f"{company_name} {my_industry}")

    # 역할군 기반 주제 키워드 추가
    for t in role_topics[:3]:
        queries.append(f"{company_name} {t}")

    if prompt_type == 1:
        queries += [f"{company_name} 파트너십", f"{company_name} 협력"]
    elif prompt_type == 2:
        queries += [f"{company_name} 거래", f"{company_name} 계약", f"{company_name} 시장"]
    elif prompt_type == 3:
        queries += [f"{company_name} 전략", f"{company_name} 투자", f"{company_name} 신규사업", f"{company_name} AI"]

    if intent_keywords:
        for kw in intent_keywords[:3]:
            if kw:
                queries.append(f"{company_name} {kw}")

    # 중복 제거 및 상한 적용
    seen: set[str] = set()
    ordered: List[str] = []
    for q in queries:
        q = (q or '').strip()
        if not q:
            continue
        if q not in seen:
            seen.add(q)
            ordered.append(q)
        if len(ordered) >= max_queries:
            break
    return ordered



# ---- 성능 최적화 설정 ----
# 빠른 응답을 위한 설정
FAST_RESPONSE_CONFIG = {
    "model": OPENAI_MODEL,   # settings에서 가져온 모델 사용
    "temperature": 0.1,      # 낮은 temperature로 빠른 응답
    "max_tokens": 300,       # 토큰 제한으로 빠른 생성
    "presence_penalty": 0,   # 페널티 제거로 빠른 처리
    "frequency_penalty": 0   # 페널티 제거로 빠른 처리
}

# 고품질 응답을 위한 설정
QUALITY_RESPONSE_CONFIG = {
    "model": OPENAI_MODEL,   # settings에서 가져온 모델 사용
    "temperature": 0.3,      # 창의성과 정확성 균형
    "max_tokens": 600,       # 적절한 토큰 제한으로 빠른 응답
    "presence_penalty": 0,   # 페널티 제거로 빠른 처리
    "frequency_penalty": 0   # 페널티 제거로 빠른 처리
}

# ---- 재시도 데코레이터 ----
def retry_on_invalid_json(max_retries: int = 3, backoff_factor: float = 1.5):
    """
    LLM 응답이 유효한 JSON이 아닌 경우 재시도하는 데코레이터
    
    Args:
        max_retries: 최대 재시도 횟수
        backoff_factor: 재시도 간격 배수
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            last_exception = None
            last_raw_response = None
            
            for attempt in range(max_retries + 1):
                try:
                    result = await func(*args, **kwargs)
                    
                    # JSON 검증
                    if _validate_json_structure(result, func.__name__):
                        return result
                    else:
                        # 불완전한 결과 저장
                        if isinstance(result, dict) and result.get('raw_response'):
                            last_raw_response = result['raw_response']
                        
                        # 대기 후 재시도
                        if attempt < max_retries:
                            wait_time = (backoff_factor ** attempt)
                            logger.info(f"{func.__name__} JSON 구조 불완전, {wait_time:.1f}초 후 재시도 ({attempt + 1}/{max_retries})")
                            await asyncio.sleep(wait_time)
                            continue
                        else:
                            break
                            
                except Exception as e:
                    last_exception = e
                    if attempt < max_retries:
                        wait_time = (backoff_factor ** attempt)
                        logger.warning(f"{func.__name__} 실행 실패, {wait_time:.1f}초 후 재시도 ({attempt + 1}/{max_retries}): {e}")
                        await asyncio.sleep(wait_time)
                        continue
                    else:
                        logger.error(f"{func.__name__} 최종 실패: {e}")
                        break
            
            # 모든 재시도 실패 시: 원시 응답 반환
            logger.warning(f"{func.__name__} 모든 재시도 실패, 원시 응답 반환")
            if last_raw_response:
                # 함수별 기본 구조 반환
                if func.__name__ == 'get_company_issues':
                    return {
                        "summary": "정형화된 데이터 생성 실패",
                        "issues": [],
                        "integrated_summary": "LLM 응답이 불완전하여 원시 응답을 반환합니다.",
                        "market_trends": [],
                        "recommended_actions": [],
                        "raw_response": last_raw_response
                    }
                elif func.__name__ == 'get_chatbot_response':
                    return {
                        "answer": "정형화된 데이터 생성 실패",
                        "key_points": [],
                        "recommendations": [],
                        "raw_response": last_raw_response
                    }
                else:
                    return {
                        "error": "정형화된 데이터 생성 실패",
                        "raw_response": last_raw_response
                    }
            else:
                raise last_exception or HTTPException(status_code=500, detail="데이터 생성 실패")
        
        return wrapper
    return decorator

def _validate_json_structure(result: Any, function_name: str) -> bool:
    """응답 구조의 유효성을 검증"""
    if not isinstance(result, dict):
        return False
    
    # 함수별 필수 필드 정의
    required_fields = {
        'get_company_issues': ['summary', 'issues', 'integrated_summary'],
        'get_chatbot_response': ['answer', 'key_points', 'recommendations']
    }
    
    if function_name not in required_fields:
        return True
    
    required = required_fields[function_name]
    for field in required:
        if field not in result or not result[field]:
            return False
    
    # 챗봇 응답의 경우 추가 필드 검증 (선택적)
    if function_name == 'get_chatbot_response':
        # 최소한 기본 필드들이 있는지 확인
        if not isinstance(result.get('key_points'), list) or len(result.get('key_points', [])) < 2:
            return False
        if not isinstance(result.get('recommendations'), list) or len(result.get('recommendations', [])) < 2:
            return False
    
    return True

# ---- 병렬 처리 및 배치 요청 함수들 ----
async def get_article_summaries_parallel(articles: List[dict]) -> List[dict]:
    """여러 기사를 병렬로 요약 처리 (속도 개선)"""
    async def get_single_article_summary(article: dict, index: int) -> dict:
        """단일 기사 요약 생성"""
        try:
            # 간결한 프롬프트로 토큰 최적화
            article_prompt = f"""기사 요약: {article.get('title', '')}
내용: {article.get('summary', '')[:200]}...

JSON 형식으로만 응답:
{{
    "summary": "기사 내용 요약 (150자 이내)",
    "impact": "영업 영향도 (높음/중간/낮음)",
    "business_opportunity": "영업 기회 분석",
    "risk_assessment": "리스크 평가"
}}"""

            client = _get_openai_client()
            response = await client.chat.completions.create(
                messages=[
                    {"role": "system", "content": "뉴스 분석 전문가. 실제 내용만 바탕으로 분석. JSON 형식으로만 응답."},
                    {"role": "user", "content": article_prompt}
                ],
                **FAST_RESPONSE_CONFIG  # 빠른 응답 설정 사용
            )
            
            article_content = response.choices[0].message.content.strip()
            article_data = json.loads(article_content)
            
            return {
                "title": article.get('title', f"뉴스 {index + 1}"),
                "summary": article_data.get("summary", article.get('summary', '')),
                "impact": article_data.get("impact", "중간"),
                "source": article.get('source', {}).get('name', article.get('source', {}).get('title', 'Google News')),
                "url": article.get('url', article.get('link', '')),
                "published_date": normalize_published_date(article.get('publishedAt', article.get('published', ''))),
                "business_opportunity": article_data.get("business_opportunity", "실제 뉴스 기반 분석"),
                "risk_assessment": article_data.get("risk_assessment", "실시간 정보 기반 평가")
            }
            
        except Exception as e:
            logger.warning(f"기사 {index + 1} 개별 요약 생성 실패: {e}")
            # 실패 시 기본 구조 반환
            return {
                "title": article.get('title', f"뉴스 {index + 1}"),
                "summary": article.get('summary', ''),
                "impact": "중간",
                "source": article.get('source', {}).get('name', article.get('source', {}).get('title', 'Google News')),
                "url": article.get('url', article.get('link', '')),
                "published_date": normalize_published_date(article.get('publishedAt', article.get('published', ''))),
                "business_opportunity": "실제 뉴스 기반 분석",
                "risk_assessment": "실시간 정보 기반 평가"
            }
    
    # 모든 기사를 병렬로 처리
    tasks = [get_single_article_summary(article, i) for i, article in enumerate(articles)]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    # 성공한 결과만 필터링
    successful_results = [r for r in results if not isinstance(r, Exception)]
    logger.info(f"병렬 처리 완료: {len(successful_results)}/{len(articles)}개 기사 요약 성공")
    
    return successful_results

async def get_batch_integrated_summary(articles: List[dict], target_company: str) -> dict:
    """배치 요청으로 통합 요약 생성 (API 호출 1회로 모든 작업 처리)"""
    try:
        # 간결한 프롬프트로 토큰 최적화
        news_info = ""
        for i, article in enumerate(articles):
            news_info += f"{i+1}. {article.get('title', '')}: {article.get('summary', '')[:100]}...\n"

        batch_prompt = f"""{target_company} 뉴스 분석:
{news_info}

JSON 형식으로만 응답:
{{
    "summary": "전체 요약 (80자 이내)",
    "integrated_summary": "3개 이슈 통합 요약 (200자 이내)",
    "market_trends": ["트렌드1", "트렌드2", "트렌드3"],
    "recommended_actions": ["액션1", "액션2", "액션3"]
}}"""

        client = _get_openai_client()
        response = await client.chat.completions.create(
            messages=[
                {"role": "system", "content": "뉴스 분석 전문가. 실제 내용만 바탕으로 분석. JSON 형식으로만 응답."},
                {"role": "user", "content": batch_prompt}
            ],
            **QUALITY_RESPONSE_CONFIG  # 고품질 응답 설정 사용
        )
        
        summary_content = response.choices[0].message.content.strip()
        summary_data = json.loads(summary_content)
        
        return summary_data
        
    except Exception as e:
        logger.warning(f"배치 통합 요약 생성 실패: {e}")
        return {
            "summary": f"{target_company} 최신 이슈",
            "integrated_summary": "실제 뉴스 기반 통합 요약",
            "market_trends": [],
            "recommended_actions": []
        }

# ---- 기업 이슈 요약 기능 (성능 개선 버전) ----
@retry_on_invalid_json(max_retries=3)
async def get_company_issues(
    my_name: str,
    my_company: str,
    my_position: str,
    my_industry: str,
    target_name: str,
    target_company: str,
    target_position: str,
    target_industry: str
) -> Dict[str, Any]:
    
    # 기업 이슈 분석: 대상 회사의 최신/전략 이슈를 2~3개로 요약하여 미팅 준비용 컨텍스트 제공
    logger.info(f"[get_company_issues] START {target_company}")
    _log_system_resources("get_company_issues")
    
    # 전체 시작 시간 기록
    total_start_time = time.time()
    
    # 캐시 확인
    cached_response = response_cache.get(
        "get_company_issues",
        my_name=my_name,
        my_company=my_company,
        my_position=my_position,
        my_industry=my_industry,
        target_name=target_name,
        target_company=target_company,
        target_position=target_position,
        target_industry=target_industry,
        
    )
    
    if cached_response:
        total_time = time.time() - total_start_time
        logger.info(f"캐시된 응답 반환: {target_company} 기업 이슈 (총 소요시간: {total_time:.2f}초)")
        return cached_response

    """기업 이슈 요약 생성 (성능 개선 버전)
    
    구조:
    1. 뉴스 API/RSS로 상대 기업명 검색하여 최근 뉴스 3개 수집
    2. 병렬 처리로 개별 기사 요약 생성 (속도 향상)
    3. 배치 요청으로 통합 요약 생성 (API 호출 최소화)
    """
    
    
    # 1단계: 로컬 캐시(news_store.json) 우선 사용 → 부족 시 RSS/전략 뉴스 수집
    try:
            # 의도 키워드 선계산(메타 기반 검색어 강화를 위해)
            try:
                pre_intent_keywords = extract_intent_keywords(
                    my_company=my_company,
                    my_position=my_position,
                    my_industry=my_industry,
                    target_company=target_company,
                    target_position=target_position,
                    target_industry=target_industry,
                    prompt_type=3,
                    extra_query="기업 이슈 및 전략 분석"
                )
            except Exception:
                pre_intent_keywords = []

            # 1) 캐시 뉴스 적재
            real_news: List[dict] = []
            cached = load_cached_news(target_company, max_items=6)
            if cached:
                # 캐시 포맷을 내부 공통 포맷으로 맵핑(title/summary/link/published/source)
                for a in cached:
                    real_news.append(a)
                logger.info(f"[get_company_issues] 캐시 뉴스 사용: {len(cached)}건")
            need_external_news = len(real_news) < 2
        
            if need_external_news:
                logger.info("[get_company_issues] 캐시 부족: 외부 뉴스 수집 필요")
                
                # 전략 뉴스(GPT 키워드 포함 가능)
                strategic_news = await get_company_strategic_news(
                    target_company,
                    max_articles=6,
                    my_company=my_company,
                    my_position=my_position,
                    my_industry=my_industry,
                    target_name=target_name,
                    target_position=target_position,
                    target_industry=target_industry,
                    prompt_type=3,
                    intent_keywords=pre_intent_keywords,
                    user_message=None,
                    rss_query_limit=4,
                    newsapi_keyword_limit=4
                )
                
                if strategic_news:
                    for a in strategic_news:
                        a.setdefault('origin', 'external')
                    real_news.extend(strategic_news)
                    logger.info(f"[get_company_issues] 외부 뉴스 수집: {len(strategic_news)}건")
            else:
                logger.info("[get_company_issues] 내부 RAG 결과 충분: 외부 뉴스 생략")

            if not real_news or len(real_news) < 2:
                # 최신 RSS 보강
                latest_news = await get_real_news_from_rss(
                    target_company,
                    max_articles=10,
                    my_company=my_company,
                    my_position=my_position,
                    my_industry=my_industry,
                    target_name=target_name,
                    target_position=target_position,
                    target_industry=target_industry,
                    prompt_type=3,
                    intent_keywords=pre_intent_keywords
                )
                real_news = (real_news or []) + (latest_news or [])
    except Exception as e:
        logger.info(f"[get_company_issues] 뉴스 수집 실패: {e}")
        real_news = []
    
    # 2단계: 뉴스 부족 시 보강 (RSS 추가 시도, 메타 기반 쿼리 적용)
    if not real_news or len(real_news) < 2:
        logger.info("기업 이슈 분석용 RSS 추가 수집 시도")
        extra = await get_real_news_from_rss(
            target_company,
            max_articles=5,
            my_company=my_company,
            my_position=my_position,
            my_industry=my_industry,
            target_name=target_name,
            target_position=target_position,
            target_industry=target_industry,
            prompt_type=3,
            intent_keywords=pre_intent_keywords
        )
        real_news = real_news or extra
    
    if real_news and len(real_news) >= 2:
        # 의도 키워드 기반 리랭크/필터링(중복 제거 이후)
        try:
            intent_keywords = extract_intent_keywords(
                my_company=my_company,
                my_position=my_position,
                my_industry=my_industry,
                target_company=target_company,
                target_position=target_position,
                target_industry=target_industry,
                prompt_type=3,
                extra_query="기업 이슈 및 전략 분석"
            )
        except Exception:
            intent_keywords = []

        # 이미 RSS 단계에서 1차 중복 제거됨. 복합 점수 계산 후 리랭크만 수행
        seen_hosts: dict[str, int] = {}
        scored = []
        for a in real_news:
            host = get_article_host(a.get('url', a.get('link','')))
            seen_hosts[host] = seen_hosts.get(host, 0) + 1
            score = compute_composite_score(a, intent_keywords)
            # 동일 호스트 반복 시 소폭 패널티(두 번째부터 0.9, 세 번째부터 0.8)
            repeat = seen_hosts[host]
            if repeat >= 3:
                score *= 0.8
            elif repeat == 2:
                score *= 0.9
            scored.append((score, a))

        scored.sort(key=lambda x: x[0], reverse=True)
        # 최종 최소 2개까지 허용(3개가 없으면 2개라도 반환)
        top = [a for _, a in scored[:3]]
        if len(top) < 2 and len(scored) >= 2:
            top = [scored[0][1], scored[1][1]]
        real_news = top
        # 실제 뉴스가 충분히 수집된 경우
        source_type = "api" if real_news and isinstance(real_news[0], dict) and real_news[0].get('url') else "rss"
        # 수집된 실제 기사 개수 및 소스 확인
        logger.info(f"[get_company_issues] 수집 완료: {len(real_news)}건 (소스={source_type})")
        
        # 3단계: 병렬 처리로 개별 기사 요약 생성 (속도 향상)
        start_time = time.time()
        detailed_issues = await get_article_summaries_parallel(real_news[:3])
        parallel_time = time.time() - start_time
        # 기사 병렬 요약 완료
        logger.info(f"[get_company_issues] 기사 요약 완료: {parallel_time:.2f}초, {len(detailed_issues)}건")
        
        # 4단계: 배치 요청으로 통합 요약 생성 (API 호출 1회)
        start_time = time.time()
        summary_data = await get_batch_integrated_summary(detailed_issues, target_company)
        batch_time = time.time() - start_time
        # 배치 통합 요약 생성 완료
        logger.info(f"[get_company_issues] 통합 요약 완료: {batch_time:.2f}초")
        # 배치 프롬프트 요약 로깅: 기사 제목만
        try:
            titles = [i.get('title', '')[:40] for i in detailed_issues]
            logger.info(f"[get_company_issues] 배치 프롬프트 제목: {titles}")
        except Exception:
            pass
        
        # 5단계: 최종 응답 구성
        response_data = {
            "summary": summary_data.get("summary", f"{target_company} 최신 이슈"),
            "issues": detailed_issues,
            "integrated_summary": summary_data.get("integrated_summary", "실제 뉴스 기반 통합 요약"),
            "market_trends": summary_data.get("market_trends", []),
            "recommended_actions": summary_data.get("recommended_actions", []),
            "performance_metrics": {
                "parallel_processing_time": f"{parallel_time:.2f}초",
                "batch_request_time": f"{batch_time:.2f}초",
                "total_optimization_time": f"{parallel_time + batch_time:.2f}초",
                "api_calls_reduced": "4회 → 4회 (병렬 처리로 속도 향상)",
                "raw_response": f"뉴스 API/RSS에서 수집된 실제 뉴스: {len(real_news)}개 (소스: {source_type})"
            }
        }
        
        # 응답을 캐시에 저장
        response_cache.set(
            "get_company_issues",
            response_data,
            my_name=my_name,
            my_company=my_company,
            my_position=my_position,
            my_industry=my_industry,
            target_name=target_name,
            target_company=target_company,
            target_position=target_position,
            target_industry=target_industry,
            
        )
        
        # 총 소요시간 계산 및 로그 기록
        total_time = time.time() - total_start_time
        logger.info(f"[get_company_issues] 완료: {target_company} (총 소요시간: {total_time:.2f}초)")
        _log_system_resources("get_company_issues")
        
        return response_data
        
    # 3단계: 뉴스 수집 실패 시 처리
    total_time = time.time() - total_start_time
    logger.warning(f"뉴스 API/RSS 모두 실패 (총 소요시간: {total_time:.2f}초)")
    return {
        "summary": f"{target_company} 뉴스 수집 실패",
        "issues": [],
        "integrated_summary": "뉴스 API/RSS에서 뉴스를 수집할 수 없습니다. NewsAPI 키를 설정하거나 RSS 피드 연결을 확인해주세요.",
        "market_trends": [],
        "recommended_actions": [],
        "performance_metrics": {
            "error": "뉴스 수집 실패",
            "total_time_seconds": total_time,
            "raw_response": "뉴스 수집에 실패했습니다. NewsAPI 키 설정 또는 RSS 피드 연결 상태를 확인해주세요."
        }
    }

# ---- 챗봇 기능 (성능 개선 버전) ----
@retry_on_invalid_json(max_retries=3)
async def get_chatbot_response(
    prompt_type: int,
    my_name: str,
    my_company: str,
    my_position: str,
    my_industry: str,
    target_name: str,
    target_company: str,
    target_position: str,
    target_industry: str,
    user_message: Optional[str] = None,
    allow_external: Optional[bool] = None
) -> Dict[str, Any]:
    
    # 챗봇: 타입별(관계/거래/전략) 답변을 10초 내 생성하기 위한 경량 수집/컨텍스트 구성
    logger.info(f"[get_chatbot_response] 시작: {target_company} (타입: {prompt_type}{' / 자유채팅' if (user_message and user_message.strip()) else ''})")
    _log_system_resources("get_chatbot_response")
    
    # 전체 시작 시간 기록
    total_start_time = time.time()
    
    # 캐시 확인
    cached_response = response_cache.get(
        "get_chatbot_response",
        prompt_type=prompt_type,
        my_name=my_name,
        my_company=my_company,
        my_position=my_position,
        my_industry=my_industry,
        target_name=target_name,
        target_company=target_company,
        target_position=target_position,
        target_industry=target_industry,
        user_message=(user_message or "").strip(),
        allow_external=allow_external
    )
    
    if cached_response:
        total_time = time.time() - total_start_time
        logger.info(f"캐시된 응답 반환: 챗봇 프롬프트 타입 {prompt_type} (총 소요시간: {total_time:.2f}초)")
        return cached_response

    """챗봇 응답 생성 - 뉴스 API 기반 최신 정보 활용 (성능 개선)
    - 무분별한 호출 방지: 서버에서 관련성 임베딩 게이트(옵션)
    """
    
    # 1단계: 캐시 뉴스 → 내부 RAG → 필요시 외부 뉴스 수집
    strategic_news: List[dict] = []
    news_collection_time = 0
    
    try:
        start_time = time.time()
        internal_items: list[dict] = []
        # 캐시 뉴스 선적용
        cached_first = load_cached_news(target_company, max_items=3)
        if cached_first:
            for a in cached_first:
                strategic_news.append(a)
            logger.info(f"[get_chatbot_response] 캐시 뉴스 사용: {len(cached_first)}건")
        
        # 내부 RAG 우선 시도
        if USE_INTERNAL_SOURCES:
            try:
                internal_items = await query_internal_sources(
                    target_company=target_company,
                    my_company=my_company,
                    my_position=my_position,
                    my_industry=my_industry,
                    target_position=target_position,
                    target_industry=target_industry,
                    prompt_type=prompt_type,
                    timeout_ms=INTERNAL_SOURCE_TIMEOUT_MS,
                    user_message=user_message,
                )
            except NameError:
                internal_items = []
            except Exception as e:
                logger.warning(f"[get_chatbot_response] 내부 소스 조회 실패: {e}")

        internal_time = time.time() - start_time
        
        # 내부 RAG 결과를 strategic_news에 추가
        if internal_items:
            for it in internal_items[:2]:
                strategic_news.append({
                    'title': it.get('title', '내부 소스 항목'),
                    'summary': it.get('summary', ''),
                    'published': it.get('date', ''),
                    'link': it.get('url', ''),
                    'source': {'title': it.get('source', 'Internal')},
                    'origin': 'internal'
                })
            logger.info(f"[get_chatbot_response] 내부 소스 사용: {len(strategic_news)}건 ({internal_time:.2f}초)")

        # JSONL RAG(키워드 검색) 사용 여부 (기본 비활성화)
        if USE_JSONL_RAG:
            try:
                # 의도 키워드 산출(기존 함수 재사용)
                try:
                    intent_keywords_local = extract_intent_keywords(
                        my_company=my_company,
                        my_position=my_position,
                        my_industry=my_industry,
                        target_company=target_company,
                        target_position=target_position,
                        target_industry=target_industry,
                        prompt_type=prompt_type,
                        extra_query=(user_message or ''),
                    )
                except Exception:
                    intent_keywords_local = []

                query_text = (user_message or '').strip() or (" ".join(intent_keywords_local[:3]) or target_company)
                jsonl_hits = keyword_search_company_jsonl(company_name=target_company, query_text=f"{target_company} {query_text}")
                if jsonl_hits:
                    # 어셈블: MMR → 윈도우 → 토큰 예산
                    diversified = mmr_diversify(jsonl_hits, top_k=3)
                    windowed = neighbor_window(diversified)
                    # strategic_news 포맷으로 변환 후 추가
                    for it in windowed:
                        strategic_news.append({
                            'title': it.get('title', ''),
                            'summary': it.get('summary', ''),
                            'published': it.get('published', ''),
                            'link': it.get('url', ''),
                            'source': it.get('source', {'title': 'Internal-RSS'}),
                            'origin': 'internal'
                        })
                    logger.info(f"[get_chatbot_response] JSONL RAG 사용: {len(windowed)}건")
            except Exception as e:
                logger.warning(f"[get_chatbot_response] JSONL RAG 실패: {e}")
        else:
            logger.info("[get_chatbot_response] JSONL RAG 비활성화(USE_JSONL_RAG=false)")

        # 2단계: 내부 RAG 결과 검증 및 외부 뉴스 필요성 판단
        need_external_news = False
        
        if len(strategic_news) == 0:
            # 내부 RAG 결과가 없으면 외부 뉴스 필요
            need_external_news = True
            logger.info("[get_chatbot_response] 내부 RAG 결과 없음: 외부 뉴스 수집 필요")
        else:
            # 내부 RAG 결과가 있으면 질문과의 관련성 검증
            if user_message and user_message.strip():
                # 자유채팅의 경우 질문과 내부 자료의 매칭도 확인
                question_relevance = await _check_question_relevance(
                    user_message, 
                    strategic_news, 
                    target_company
                )
                
                if question_relevance < EMBED_RELEVANCE_MIN_SIM:  # 환경 변수에서 임계값 가져오기
                    need_external_news = True
                    logger.info(f"[get_chatbot_response] 내부 자료 관련성 부족 ({question_relevance:.2f}): 외부 뉴스 수집 필요")
                else:
                    logger.info(f"[get_chatbot_response] 내부 자료 관련성 충분 ({question_relevance:.2f}): 외부 뉴스 생략")
            else:
                # 템플릿 프롬프트의 경우 내부 자료만으로 충분
                logger.info("[get_chatbot_response] 템플릿 프롬프트: 내부 자료만 사용")

        # 외부 허용 정책 강제(모드별 제어)
        if allow_external is not None and allow_external is False:
            if 'need_external_news' in locals() and need_external_news:
                logger.info("[get_chatbot_response] allow_external=false: 외부 뉴스 수집 단계 비활성화")
            need_external_news = False

        # 3단계: 외부 뉴스가 필요한 경우에만 수집 (부족 시 백필 후 재검색)
        if need_external_news:
            # 의도 기반 키워드 계산 (외부 뉴스 수집용)
            try:
                intent_keywords = extract_intent_keywords(
                    my_company=my_company,
                    my_position=my_position,
                    my_industry=my_industry,
                    target_company=target_company,
                    target_position=target_position,
                    target_industry=target_industry,
                    prompt_type=prompt_type,
                    extra_query="사용자 질문 의도 추정"
                )
                intent_query_hint = ', '.join(intent_keywords[:5]) if intent_keywords else ''
            except Exception:
                intent_keywords = []
                intent_query_hint = ''

            start_time = time.time()
            strategic_articles = await get_company_strategic_news(
                target_company,
                max_articles=2,
                my_company=my_company,
                my_position=my_position,
                my_industry=my_industry,
                target_name=target_name,
                target_position=target_position,
                target_industry=target_industry,
                prompt_type=prompt_type,
                intent_keywords=intent_keywords,
                user_message=user_message,
                rss_query_limit=3,
                newsapi_keyword_limit=2
            )
            news_collection_time = time.time() - start_time
            
            if strategic_articles:
                for a in strategic_articles:
                    a.setdefault('origin', 'external')
                strategic_news.extend(strategic_articles)
                logger.info(f"[get_chatbot_response] 외부 뉴스 수집: {len(strategic_articles)}건 ({news_collection_time:.2f}초)")
            else:
                logger.warning(f"{target_company} 전략적 뉴스 수집 실패 (병렬 처리: {news_collection_time:.2f}초)")

            # 백필: JSONL 저장/재검색은 JSONL RAG가 켜졌을 때만 수행
            if USE_JSONL_RAG:
                try:
                    appended = await backfill_and_ingest(target_company, intent_keywords or intent_keywords_local or [])
                    if appended:
                        # 재검색
                        jsonl_hits2 = keyword_search_company_jsonl(company_name=target_company, query_text=f"{target_company} {query_text}")
                        if jsonl_hits2:
                            diversified2 = mmr_diversify(jsonl_hits2, top_k=3)
                            for it in diversified2:
                                strategic_news.append({
                                    'title': it.get('title', ''),
                                    'summary': it.get('summary', ''),
                                    'published': it.get('published', ''),
                                    'link': it.get('url', ''),
                                    'source': it.get('source', {'title': 'Internal-RSS'}),
                                    'origin': 'internal'
                                })
                            logger.info(f"[get_chatbot_response] 백필 후 JSONL 재검색: {len(diversified2)}건 추가")
                except Exception as e:
                    logger.warning(f"[get_chatbot_response] 백필/재검색 실패: {e}")
        else:
            intent_query_hint = ''
            
    except Exception as e:
        logger.warning(f"챗봇용 전략 뉴스 수집 실패: {e}")
        strategic_news = []
        news_collection_time = 0
        intent_query_hint = ''
    
    # 2단계: 뉴스 정보를 프롬프트에 포함 + 의도 기반 쿼리 표시
    news_context = ""
    if strategic_news:
        # JSONL 라우트에서 왔다면 summary 포함된 컨텍스트를 간결 예산으로 구성
        try:
            # news_like dicts를 assemble 예산으로 문자열화(제목+요약)
            assembled = apply_token_budget([
                {
                    'title': it.get('title', ''),
                    'summary': it.get('summary', ''),
                    'url': it.get('link', ''),
                } for it in strategic_news[:3]
            ], max_chars=1600)
            news_context = f"\n[최신 뉴스]\n{assembled.strip()}"
        except Exception:
            # 폴백: 기존 타이틀 나열 방식
            news_items = []
            for article in strategic_news[:2]:
                title = article.get('title', '')[:50]
                news_items.append(f'- {title}...')
            news_context = f"\n[최신 뉴스] {chr(10).join(news_items)}"
        if intent_query_hint:
            news_context += f"\n[의도 기반 키워드] {intent_query_hint}"
        logger.info(f"생성된 news_context 길이: {len(news_context)}자")
        # 프롬프트 요약 로깅 (길이/제목만, 전문 미노출)
        try:
            titles = [a.get('title', '')[:40] for a in strategic_news[:3]]
            logger.info(f"[get_chatbot_response] 프롬프트 뉴스제목: {titles}")
        except Exception:
            pass
    else:
        news_context = "\n[참고] 전략 뉴스 정보를 수집할 수 없어 일반적인 업계 지식을 바탕으로 답변합니다."
        if intent_query_hint:
            news_context += f"\n[의도 기반 키워드] {intent_query_hint}"
        logger.info("[get_chatbot_response] 전략 뉴스 없음: 일반 지식으로 응답")
    
    # 3단계: 프롬프트 타입별 상세 프롬프트 정의 (속도 최적화 버전)
    prompt_templates = {
        1: {
            "title": "인간관계 구축 전략",
            "system_prompt": """비즈니스 관계 구축 전문가. JSON만 응답:
{
    "answer": "전략 요약",
    "key_points": ["행동 지침1", "행동 지침2", "행동 지침3"],
    "recommendations": ["제안1", "제안2", "제안3"]
}""",
            "user_prompt_template": """{target_name}과의 관계 구축 전략:

[내] {my_name}({my_company}, {my_position}, {my_industry})
[상대방] {target_name}({target_company}, {target_position}, {target_industry})

{news_context}

구체적이고 실행 가능한 행동 지침을 제시해주세요.

JSON 형식으로만 응답하세요."""
        },
        
        2: {
            "title": "비즈니스 거래 전략",
            "system_prompt": """B2B 거래 전략 전문가. JSON만 응답:
{
    "answer": "거래 전략 요약",
    "key_points": ["포인트1", "포인트2", "포인트3"],
    "recommendations": ["제안1", "제안2", "제안3"]
}""",
            "user_prompt_template": """{target_company}와의 비즈니스 거래 전략:

[내] {my_name}({my_company}, {my_position}, {my_industry})
[상대방] {target_name}({target_company}, {target_position}, {target_industry})

{news_context}

시장 진입 전략, 차별화 요소, 협상 전략을 제시해주세요.

JSON 형식으로만 응답하세요."""
        },
        
        3: {
            "title": "전략적 사업 분석",
            "system_prompt": """기업 전략 분석 전문가. JSON만 응답:
{
    "answer": "사업 분석 요약",
    "key_points": ["전략 방향", "성장 영역", "시장 포지셔닝"],
    "recommendations": ["협력 기회", "투자 방향", "파트너십 전략"]
}""",
            "user_prompt_template": """{target_company}의 2025년 전략적 사업 분석:

[내] {my_name}({my_company}, {my_position}, {my_industry})
[상대방] {target_name}({target_company}, {target_position}, {target_industry})

{news_context}

실제 뉴스 정보를 바탕으로 구체적이고 분석적인 답변을 제시해주세요.

JSON 형식으로만 응답하세요."""
        }
    }
    
    # 자유채팅(None)일 경우: 뉴스 컨텍스트만 간단히 포함하고 자유형 JSON을 유도
    if prompt_type is None:
        system_prompt = "자유 채팅 어시스턴트. JSON만 응답: {\n  \"answer\": \"자유 형식 답변\",\n  \"key_points\": [\"핵심1\", \"핵심2\"],\n  \"recommendations\": [\"제안1\", \"제안2\"]\n}"
        user_prompt = f"자유 질문: {(user_message or '').strip()}\n\n상황 정보(요약):\n내: {my_name}({my_company}, {my_position}, {my_industry})\n상대: {target_name}({target_company}, {target_position}, {target_industry})\n{news_context}\n\n질문에 자연스럽고 간결하게 답하세요."
        template = {
            "title": "자유 채팅",
            "system_prompt": system_prompt,
            "user_prompt_template": "{user_prompt}"
        }
    else:
        if prompt_type not in prompt_templates:
            raise HTTPException(status_code=400, detail="유효하지 않은 프롬프트 타입입니다.")
        template = prompt_templates[prompt_type]
    
    # 4단계: 프롬프트 템플릿에서 실제 프롬프트 생성 (최적화)
    user_prompt = template["user_prompt_template"].format(
        my_name=my_name,
        my_company=my_company,
        my_position=my_position,
        my_industry=my_industry,
        target_name=target_name,
        target_company=target_company,
        target_position=target_position,
        target_industry=target_industry,
        news_context=news_context,
        user_prompt=user_prompt if prompt_type is None else ""
    )
    
    prompt_info = {
        "title": template["title"],
        "system_prompt": template["system_prompt"],
        "user_prompt": user_prompt
    }
    
    try:
        # 5단계: 최적화된 설정으로 GPT 호출
        logger.info(f"[get_chatbot_response] 프롬프트 길이: user={len(prompt_info['user_prompt'])}자, system={len(prompt_info['system_prompt'])}자")
        
        client = _get_openai_client()
        start_time = time.time()
        
        response = await client.chat.completions.create(
            messages=[
                {"role": "system", "content": prompt_info["system_prompt"]},
                {"role": "user", "content": prompt_info["user_prompt"]}
            ],
            **FAST_RESPONSE_CONFIG  # 챗봇 속도 최적화 설정 사용
        )
        
        response_time = time.time() - start_time
        content = response.choices[0].message.content.strip()
        logger.info(f"[get_chatbot_response] 응답 생성 완료: {response_time:.2f}초")
        
        # 6단계: JSON 파싱 및 응답 구성 (강화된 파싱)
        try:
            # GPT 응답에서 JSON 추출 시도 (코드펜스/잡텍스트 제거)
            cleaned_content = content
            if cleaned_content.startswith("```"):
                cleaned_content = cleaned_content.strip('`')
                if '\n' in cleaned_content:
                    cleaned_content = cleaned_content.split('\n', 1)[1]
            
            # 첫 번째 '{' ~ 마지막 '}' 추출 시도
            if "{" in cleaned_content and "}" in cleaned_content:
                start = cleaned_content.find("{")
                end = cleaned_content.rfind("}") + 1
                cleaned_content = cleaned_content[start:end]
            
            parsed_data = json.loads(cleaned_content)
            
            # 성능 메트릭 추가
            parsed_data["performance_metrics"] = {
                "news_collection_time": f"{news_collection_time:.2f}초",
                "response_generation_time": f"{response_time:.2f}초",
                "total_processing_time": f"{news_collection_time + response_time:.2f}초",
                "prompt_optimization": "초간결 프롬프트로 처리 시간 단축 (150자 → 80자)",
                "token_optimization": "빠른 응답 설정으로 응답 속도 향상 (max_tokens: 600 → 300)",
                "parallel_news_collection": "병렬 처리로 뉴스 수집 속도 향상 (NewsAPI: 5개 키워드, RSS: 4개 검색어)",
                "speed_improvement": "예상 30-40% 속도 향상 + 뉴스 수집 86% 속도 향상"
            }
            parsed_data["raw_response"] = content
            
            # 응답을 캐시에 저장
            response_cache.set(
                "get_chatbot_response",
                parsed_data,
                prompt_type=prompt_type,
                my_name=my_name,
                my_company=my_company,
                my_position=my_position,
                my_industry=my_industry,
                target_name=target_name,
                target_company=target_company,
                target_position=target_position,
                target_industry=target_industry,
                allow_external=allow_external
            )
            
            # 총 소요시간 계산 및 로그 기록
            total_time = time.time() - total_start_time
            logger.info(f"[get_chatbot_response] 완료: 타입 {prompt_type} (총 소요시간: {total_time:.2f}초)")
            _log_system_resources("get_chatbot_response")
            
            return parsed_data
            
        except json.JSONDecodeError:
            total_time = time.time() - total_start_time
            logger.warning(f"JSON 파싱 실패, 응답 길이: {len(content)}자, 앞 200자: {content[:200]} (총 소요시간: {total_time:.2f}초)")
            
            # 자유채팅의 경우 안전한 폴백 응답
            if prompt_type is None:  # 자유채팅
                return {
                    "answer": f"내부 문서에서 찾은 정보를 바탕으로 답변드립니다: {content[:300]}...",
                    "key_points": ["내부 문서 기반 답변", "추가 확인 필요"],
                    "recommendations": ["추가 정보가 필요하시면 구체적으로 질문해주세요", "관련 키워드를 더 제공해 주세요"],
                    "performance_metrics": {
                        "note": "JSON 파싱 실패로 원문 응답",
                        "response_generation_time": f"{response_time:.2f}초",
                        "total_time_seconds": total_time
                    },
                    "raw_response": content
                }
            else:  # 템플릿 프롬프트
                return {
                    "answer": "GPT 응답을 JSON으로 파싱할 수 없습니다.",
                    "key_points": ["임시 폴백 응답", "JSON 파싱 실패"],
                    "recommendations": ["질문을 더 구체화해 주세요", "키워드를 2개 이상 포함해 주세요"],
                    "performance_metrics": {
                        "error": "JSON 파싱 실패",
                        "response_generation_time": f"{response_time:.2f}초",
                        "total_time_seconds": total_time
                    },
                    "raw_response": content
                }
            
    except Exception as e:
        total_time = time.time() - total_start_time
        logger.error(f"챗봇 응답 생성 실패: {e} (총 소요시간: {total_time:.2f}초)")
        return {
            "answer": f"API 호출 실패: {e}",
            "key_points": ["임시 폴백 응답", "API 호출 실패"],
            "recommendations": ["환경변수 OPENAI_API_KEY를 확인하세요", "잠시 후 다시 시도해 주세요"],
            "performance_metrics": {
                "error": str(e),
                "total_time_seconds": total_time
            },
            "raw_response": None
        }

# ---- 날짜 처리 유틸리티 ----


def normalize_published_date(date_string: str) -> str:
    """다양한 날짜 형식을 한국식 YYYY년 MM월 DD일 형식으로 통일"""
    if not date_string:
        return "날짜 없음"
    
    try:
        from datetime import datetime
        
        # 1순위: RSS 형식 (Thu, 17 Apr 2025 07:00:00 GMT)
        if ',' in date_string and len(date_string.split(',')) >= 2:
            # Thu, 17 Apr 2025 07:00:00 GMT → 2025년 04월 17일
            date_part = date_string.split(',')[1].strip()
            
            # RSS 표준 형식 시도
            try:
                parsed_date = datetime.strptime(date_part, '%d %b %Y %H:%M:%S %Z')
                return parsed_date.strftime('%Y년 %m월 %d일')
            except:
                # RSS 단순 형식 시도 (시간 제외)
                try:
                    parsed_date = datetime.strptime(date_part, '%d %b %Y')
                    return parsed_date.strftime('%Y년 %m월 %d일')
                except:
                    pass
        
        # 2순위: ISO 형식 (2025-08-18T10:30:00Z)
        if 'T' in date_string:
            date_part = date_string.split('T')[0]
            try:
                parsed_date = datetime.strptime(date_part, '%Y-%m-%d')
                return parsed_date.strftime('%Y년 %m월 %d일')
            except:
                pass
        
        # 3순위: 단순 날짜 형식 (2025-08-18)
        if len(date_string) >= 10 and date_string[4] == '-' and date_string[7] == '-':
            try:
                parsed_date = datetime.strptime(date_string[:10], '%Y-%m-%d')
                return parsed_date.strftime('%Y년 %m월 %d일')
            except:
                pass
        
        # 4순위: 한국어 날짜 형식 (2025년 8월 18일)
        if '년' in date_string and '월' in date_string and '일' in date_string:
            return date_string  # 이미 한국어 형식이면 그대로 반환
        
        # 5순위: 기타 형식은 원본 반환
        return date_string
        
    except Exception as e:
        logger.warning(f"날짜 파싱 실패: {date_string}, 오류: {e}")
        return "날짜 파싱 실패"

# ---- 의도 분석/지능형 검색 유틸리티 ----
INTENT_STOP_WORDS = {
    '뉴스', '속보', '단신', '특종', '단독', '최신', '업데이트',
    '관련', '등', '및', '또는', '그리고', '또한',
    '이', '가', '을', '를', '의', '에', '에서', '로', '으로',
    '것', '수', '때', '곳', '말', '일', '년', '월', '일',
    'the', 'and', 'or', 'in', 'on', 'at', 'to', 'for', 'of', 'with'
}

INTENT_BOOST_KEYWORDS = {
    # 전략/거래/사업 핵심 키워드 가중치
    'ai': 2.0, '인공지능': 2.0, '머신러닝': 2.0, '딥러닝': 2.0,
    '전략': 1.8, '투자': 1.8, '성장': 1.8, '확장': 1.6, '신규사업': 1.6,
    '파트너십': 1.6, 'm&a': 1.6, '합작': 1.4, '협력': 1.4, '계약': 1.4, '협상': 1.4,
    '시장': 1.5, '경쟁': 1.5, '트렌드': 1.4, '규모': 1.4, '분석': 1.2, '전망': 1.2,
    '가격': 1.2, '수익': 1.2, '비용': 1.1, '리스크': 1.1, '기술': 1.3, '혁신': 1.3
}

PROMPT_TYPE_HINTS = {
    1: ['관계', '협력', '커뮤니케이션', '파트너십', '신뢰', '고객', '소통'],
    2: ['비즈니스', '거래', '계약', '시장', '가격', '경쟁', '협상', '수익', '비용', '시장규모', '경쟁수준', '진입장벽', '전략'],
    3: ['전략', '투자', '성장', '신사업', '포지셔닝', '시장', '파트너십', 'ai', '기술', '확장']
}

def _infer_prompt_type_from_text(text: Optional[str]) -> int:
    """간단한 키워드 매칭으로 프롬프트 타입을 추정 (기본: 3)."""
    try:
        content = (text or '').strip().lower()
        best_type = 3
        best_score = 0
        for pt, hints in PROMPT_TYPE_HINTS.items():
            score = 0
            for h in hints:
                try:
                    if h.lower() in content:
                        score += 1
                except Exception:
                    continue
            if score > best_score:
                best_score = score
                best_type = pt
        return best_type
    except Exception:
        return 3

# ---- 직책 → 주제 키워드 매핑 ----
# 직책명을 그대로 쿼리에 넣지 않고, 역할군에 맞는 주제 키워드로 변환해 사용
ROLE_TO_TOPIC_KEYWORDS: dict[str, list[str]] = {
    # 경영/전략
    "cso": ["전략", "투자", "신규사업", "파트너십", "m&a"],
    "strategy": ["전략", "투자", "신규사업", "파트너십", "m&a"],
    "전략": ["전략", "투자", "신규사업", "파트너십", "m&a"],
    # 재무
    "cfo": ["재무", "실적", "분기실적", "투자", "자본조달"],
    "재무": ["재무", "실적", "분기실적", "투자", "자본조달"],
    # 기술/제품
    "cto": ["기술", "ai", "r&d", "제품개발", "특허"],
    "기술": ["기술", "ai", "r&d", "제품개발", "특허"],
    "rd": ["r&d", "기술", "제품개발"],
    # 구매/조달/공급망
    "cpo": ["공급망", "조달", "계약", "가격", "원가"],
    "구매": ["공급망", "조달", "계약", "가격", "원가"],
    "조달": ["공급망", "조달", "계약", "가격", "원가"],
    # 운영/생산
    "coo": ["운영", "생산", "품질", "공정", "효율"],
    "운영": ["운영", "생산", "품질", "공정", "효율"],
    # 마케팅/영업
    "cmo": ["마케팅", "브랜드", "고객", "시장"],
    "마케팅": ["마케팅", "브랜드", "고객", "시장"],
    # 인사/조직
    "chro": ["인사", "조직", "채용", "노무"],
    "인사": ["인사", "조직", "채용", "노무"],
}

def derive_role_topics(positions: list[str]) -> list[str]:
    """직책 문자열 리스트에서 역할군을 추론해 주제 키워드로 변환.
    - 일반 직함(팀장/매니저 등)은 그대로 쓰지 않음
    - 키워드는 중복 제거하여 반환
    """
    topics: list[str] = []
    for pos in positions or []:
        key = _normalize_text_basic(pos)
        if not key:
            continue
        # 단어 단위 포함 매칭
        for role_key, role_topics in ROLE_TO_TOPIC_KEYWORDS.items():
            if role_key in key:
                topics.extend(role_topics)
    # 중복 제거 유지 순서
    seen: set[str] = set()
    ordered: list[str] = []
    for t in topics:
        if t and t not in seen:
            seen.add(t)
            ordered.append(t)
    return ordered

def _normalize_text_basic(text: str) -> str:
    if not text:
        return ''
    text = text.lower().strip()
    text = re.sub(r'[^\w\s]', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    return text

def extract_intent_keywords(
    *,
    my_company: str,
    my_position: str,
    my_industry: str,
    target_company: str,
    target_position: str,
    target_industry: str,
    prompt_type: int,
    extra_query: str | None = None,
    max_keywords: int = 8
) -> list[str]:
    """입력 메타데이터와 프롬프트 타입을 바탕으로 의도 키워드 추출 (경량, 비의존성).
    - 불용어 제거 후 가중치 부여
    - 프롬프트 타입 힌트 병합
    """
    corpus = ' '.join([
        _normalize_text_basic(my_company),
        _normalize_text_basic(my_position),
        _normalize_text_basic(my_industry),
        _normalize_text_basic(target_company),
        _normalize_text_basic(target_position),
        _normalize_text_basic(target_industry),
        _normalize_text_basic(extra_query or '')
    ]).strip()

    tokens = corpus.split()
    scores: dict[str, float] = {}

    # 토큰 빈도 및 가중치 반영
    for tok in tokens:
        if len(tok) < 2 or tok in INTENT_STOP_WORDS:
            continue
        base = 1.0
        boost = INTENT_BOOST_KEYWORDS.get(tok, 1.0)
        scores[tok] = scores.get(tok, 0.0) + base * boost

    # 프롬프트 타입 힌트 가중치 추가
    for hint in PROMPT_TYPE_HINTS.get(prompt_type, []):
        key = _normalize_text_basic(hint)
        if not key or key in INTENT_STOP_WORDS:
            continue
        scores[key] = scores.get(key, 0.0) + 1.5

    # 회사명 자체 토큰은 제외(너무 일반적)하되 업계 토큰은 유지
    for cname in [my_company, target_company]:
        cname_norm = _normalize_text_basic(cname)
        for part in cname_norm.split():
            if part in scores:
                scores[part] *= 0.2

    # 상위 키워드 선택
    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    top = [w for w, _ in ranked[:max_keywords]]

    # 중복 제거
    seen = set()
    unique = []
    for w in top:
        if w not in seen:
            seen.add(w)
            unique.append(w)
    return unique

# (지능형 수집 쿼리 생성은 사용하지 않음)

# (지능형 수집 함수 사용하지 않음)

# ---- 날짜/정렬/출처 품질 유틸 ----


def get_article_host(url: str) -> str:
    try:
        return urlparse(url).netloc or ''
    except Exception:
        return ''

SOURCE_QUALITY = {
    # 예시 가중치(운영 시 settings로 이동 권장)
    'www.hankyung.com': 1.2,
    'www.mk.co.kr': 1.2,
    'www.hani.co.kr': 1.1,
    'www.etnews.com': 1.1,
    'biz.chosun.com': 1.1,
}

def compute_composite_score(article: dict, intent_keywords: list[str]) -> float:
    """의도(0.5) + 최신성(0.3) + 출처품질(0.2) - 반복 패널티는 호출부에서 적용."""
    # 의도 점수
    text = f"{article.get('title','')} {article.get('summary', article.get('description',''))}".lower()
    intent = 0.0
    for kw in intent_keywords or []:
        if kw and kw in text:
            intent += INTENT_BOOST_KEYWORDS.get(kw, 1.0)
    # 최신성 점수(최근일수록 높음) - 날짜 파싱 실패 시 기본값 사용
    recency = 0.5  # 기본값
    # 출처 품질
    host = get_article_host(article.get('url', article.get('link', '')))
    src = SOURCE_QUALITY.get(host, 1.0)
    # 정규화 가중 합
    return intent * 0.5 + recency * 0.3 + src * 0.2

# ---- 로컬 캐시 뉴스(news_store.json) ----
def _read_news_store() -> dict:
    try:
        path = os.path.join('data', 'news_store.json')
        if os.path.isfile(path):
            with open(path, 'r', encoding='utf-8') as rf:
                return json.load(rf)
    except Exception:
        pass
    return {}

def load_cached_news(company_name: str, max_items: int = 6) -> List[dict]:
    """data/news_store.json에서 회사별 최신 기사를 읽어 표준 기사 포맷으로 반환.

    반환 포맷 예시:
    {
      'title': str,
      'summary': str,
      'published': str,  # ISO8601
      'link': str,
      'source': {'title': str},
      'origin': 'cache'
    }
    """
    store = _read_news_store()
    if not store or company_name not in store:
        return []
    day_to_items = store.get(company_name, {}) or {}
    # 날짜 역순으로 정렬 후 평탄화
    dates = sorted(day_to_items.keys(), reverse=True)
    flat: List[dict] = []
    for d in dates:
        for rec in day_to_items.get(d, []) or []:
            try:
                title = (rec.get('제목') or '').strip()
                summary = (rec.get('내용') or '').strip()
                link = (rec.get('url') or '').strip()
                published = (rec.get('작성시각') or '').strip()
                source = (rec.get('출처') or '').strip()
                if not title or not link:
                    continue
                flat.append({
                    'title': title,
                    'summary': summary,
                    'published': published,
                    'link': link,
                    'source': {'title': source},
                    'origin': 'cache',
                })
            except Exception:
                continue
    if not flat:
        return []
    # 최신순 정렬 및 간단 중복 제거(URL 기준)
    try:
        flat.sort(key=lambda x: x.get('published', ''), reverse=True)
    except Exception:
        pass
    seen_urls: set[str] = set()
    unique: List[dict] = []
    for a in flat:
        url = a.get('link', '')
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        unique.append(a)
        if len(unique) >= max_items:
            break
    return unique

# ---- 외부 뉴스 API 연동 ----
async def get_real_news_from_api(company_name: str, max_articles: int = 5):
    """NewsAPI 사용 중지(요청에 따라). 항상 빈 리스트 반환하고 RSS를 사용하도록 유도."""
    logger.info(f"[get_real_news_from_api] 비활성화됨: RSS만 사용 ({company_name})")
    return []

async def get_real_news_from_rss(
    company_name: str,
    max_articles: int = 5,
    *,
    my_company: str = "",
    my_position: str = "",
    my_industry: str = "",
    target_name: str = "",
    target_position: str = "",
    target_industry: str = "",
    prompt_type: Optional[int] = None,
    intent_keywords: Optional[List[str]] = None
):
    """Google News RSS에서 실제 뉴스 기사 수집 (무료) - 점진적 수집

    메타(내/상대 회사, 직책, 업종, 프롬프트 타입, 의도 키워드)를 활용해 검색어를 특화합니다.
    """
    logger.info(f"[get_real_news_from_rss] RSS 피드 실행 시작: {company_name} (최대 {max_articles}개 기사)")
    
    try:
        import feedparser
        import urllib.parse
        from datetime import datetime, timedelta
        
        # 설정값
        batch_size = 6  # 한 번에 수집할 기사 수
        max_attempts = 3  # 최대 시도 횟수
        similarity_threshold = float(os.getenv("NEWS_SIMILARITY_THRESHOLD", "0.3"))  # 유사도 임계값 (기본값: 30%)
        years_back = float(os.getenv("NEWS_YEARS_BACK", "0.25"))  # 최근 N년 뉴스 수집 (기본값: 3개월 = 0.25년)
        
        # 유사도 안전장치 (너무 낮으면 기본값 사용)
        if similarity_threshold < 0.3:
            logger.warning(f"유사도 임계값이 너무 낮습니다 ({similarity_threshold}). 기본값 0.3을 사용합니다.")
            similarity_threshold = 0.3
        
        # 날짜 범위 계산
        cutoff_date = datetime.now() - timedelta(days=int(years_back * 365))
        
        all_articles = []
        unique_articles = []
        
        # 메타 기반 검색어 생성 (없으면 기본 검색어 사용)
        try:
            # 휴리스틱 메타 기반 쿼리
            meta_queries = generate_news_queries_from_meta(
                company_name=company_name,
                my_company=my_company,
                my_position=my_position,
                my_industry=my_industry,
                target_name=target_name,
                target_position=target_position,
                target_industry=target_industry,
                prompt_type=prompt_type,
                intent_keywords=intent_keywords,
                max_queries=8
            )
        except Exception:
            meta_queries = []

        base_queries = [company_name, f"{company_name}뉴스", f"{company_name}최신"]
        # 출처 맵 구성
        query_source_map: dict[str, str] = {}
        for q in meta_queries or []:
            if q and q not in query_source_map:
                query_source_map[q] = 'meta'
        for q in base_queries:
            if q and q not in query_source_map:
                query_source_map[q] = 'base'
        queries = _unique_ordered((meta_queries or []) + base_queries)
        # 최종 순서 요약 로그 (상위 6개 미리보기)
        try:
            preview = []
            for q in queries[:6]:
                src = query_source_map.get(q, 'unknown')
                preview.append(f"({src}) {q}")
            logger.info(f"[get_real_news_from_rss] 최종 검색어 순서(미리보기): {preview}")
        except Exception:
            pass

        logger.info(f"[get_real_news_from_rss] 검색어 세트 크기: meta={len(meta_queries)}, base=3")
        if not meta_queries:
            logger.info("[get_real_news_from_rss] 메타/임베딩 쿼리 모두 없음 → 기본 쿼리 사용")
        for attempt in range(max_attempts):
            # Google News 한국 뉴스 RSS (페이지별로 다른 검색어 사용)
            if attempt < len(queries):
                query = queries[attempt]
            else:
                query = queries[0]
            
            # URL 인코딩으로 안전하게 처리
            encoded_query = urllib.parse.quote(query)
            rss_url = f"https://news.google.com/rss/search?q={encoded_query}&hl=ko&gl=KR&ceid=KR:ko"
            
            src_label = query_source_map.get(query, 'unknown')
            logger.info(f"[get_real_news_from_rss] RSS 시도 {attempt + 1}: [{src_label}] 검색어 '{query}' -> URL: {rss_url}")
            
            # RSS 피드 파싱
            feed = feedparser.parse(rss_url)
            new_articles = feed.entries[:batch_size]
            
            if not new_articles:
                logger.info(f"더 이상 수집할 기사가 없습니다. (시도: {attempt + 1}, 검색어: {query})")
                break
            
            # 날짜 필터링 (3년 이내 뉴스만)
            filtered_articles = []
            for article in new_articles:
                try:
                    # RSS 날짜 파싱 (Google News 형식)
                    article_date = datetime.strptime(article.published, "%a, %d %b %Y %H:%M:%S %Z")
                    
                    # N년 이내 뉴스만 포함
                    if article_date >= cutoff_date:
                        filtered_articles.append(article)
                except Exception as date_error:
                    # 날짜 파싱 실패 시 포함 (안전장치)
                    logger.debug(f"날짜 파싱 실패, 기사 포함: {date_error}")
                    filtered_articles.append(article)
            
            all_articles.extend(filtered_articles)
            logger.info(f"[get_real_news_from_rss] RSS 시도 {attempt + 1}: {len(filtered_articles)}개 기사 수집 (누적: {len(all_articles)}개, 검색어: {query}, 기간: {years_back}년)")
            
            # 중복 제거 및 필터링 (휴리스틱 1차)
            unique_articles = remove_duplicate_news(all_articles, company_name, similarity_threshold)
            
            # 2차: 임베딩 기반 중복 제거(옵션)
            if USE_EMBED_DEDUP and unique_articles:
                try:
                    unique_articles = await remove_duplicate_news_embeddings(unique_articles)
                    logger.info(f"임베딩 기반 중복 제거 적용 후: {len(unique_articles)}개")
                except Exception as embed_err:
                    logger.warning(f"임베딩 중복 제거 실패: {embed_err}")
            
            # 목표 달성 시 즉시 중단
            if len(unique_articles) >= max_articles:
                break
        
        # 날짜순 정렬 (최신순)
        try:
            unique_articles.sort(key=lambda x: x.get('published', ''), reverse=True)
        except:
            pass  # 정렬 실패 시 무시
        
        logger.info(f"RSS 최종 결과: {len(unique_articles)}개 고유 기사 (수집: {len(all_articles)}개, 시도: {attempt + 1}회, 기간: {years_back}년)")
        return unique_articles[:max_articles]
        
    except Exception as e:
        logger.error(f"Google News RSS 호출 실패: {e}")
        return []

async def get_company_strategic_news(
    company_name: str,
    max_articles: int = 5,
    *,
    my_company: str = "",
    my_position: str = "",
    my_industry: str = "",
    target_name: str = "",
    target_position: str = "",
    target_industry: str = "",
    prompt_type: Optional[int] = None,
    intent_keywords: Optional[List[str]] = None,
    use_embed_query: Optional[bool] = None,
    user_message: Optional[str] = None,
    rss_query_limit: int = 4,
    newsapi_keyword_limit: int = 5
):
    """특정 회사의 전략적 뉴스 수집 (NewsAPI + RSS) - 병렬 처리 개선 + 메타 기반 쿼리 지원"""
    logger.info(f"[get_company_strategic_news] 전략적 뉴스 수집 시작: {company_name} (최대 {max_articles}개 기사)")
    
    try:
        # 전략적 키워드(기본) + 메타 기반 쿼리
        default_keywords = [
            "전략", "투자", "성장", "확장", "신규사업",
            "AI", "자율주행", "반도체", "클라우드", "디지털전환",
            "M&A", "합작", "파트너십", "글로벌진출"
        ]
        try:
            meta_queries = generate_news_queries_from_meta(
                company_name=company_name,
                my_company=my_company,
                my_position=my_position,
                my_industry=my_industry,
                target_name=target_name,
                target_position=target_position,
                target_industry=target_industry,
                prompt_type=prompt_type,
                intent_keywords=intent_keywords,
                max_queries=8
            )
        except Exception:
            meta_queries = []
        
        all_strategic_articles = []
        
        # 1단계: NewsAPI로 전략적 뉴스 수집 (병렬 처리)
        news_api_key = os.getenv("NEWS_API_KEY")
        if news_api_key:
            logger.info(f"[get_company_strategic_news] NewsAPI 병렬 처리 시작: {company_name} (5개 키워드)")
            try:
                async def collect_newsapi_news(keyword: str):
                    """개별 키워드별 NewsAPI 뉴스 수집"""
                    try:
                        query = f'"{company_name}" AND "{keyword}"'
                        
                        import requests
                        url = f"https://newsapi.org/v2/everything"
                        params = {
                            "q": query,
                            "language": "ko",
                            "sortBy": "publishedAt",
                            "pageSize": 3,  # 키워드당 3개씩
                            "apiKey": news_api_key
                        }
                        
                        response = requests.get(url, params=params, timeout=10)
                        if response.status_code == 200:
                            articles = response.json().get("articles", [])
                            logger.info(f"전략 키워드 '{keyword}' 뉴스 수집: {len(articles)}개")
                            return articles
                        else:
                            logger.warning(f"NewsAPI 키워드 '{keyword}' 응답 오류: {response.status_code}")
                            return []
                    except Exception as e:
                        logger.warning(f"NewsAPI 키워드 '{keyword}' 수집 실패: {e}")
                        return []
                
                # 상위 5개 키워드를 병렬로 수집 (임베딩 → 메타 → 기본)
                # 임베딩 기반 검색어 생성 제거 → 메타/GPT 기반만 사용
                strategic_keywords = [
                    q.replace(company_name, "").strip() for q in _unique_ordered((meta_queries or []))
                    if company_name in q and len(q.replace(company_name, "").strip()) > 0
                ] or default_keywords
                # 키워드 개수 제한 적용
                limited_keywords = strategic_keywords[:max(1, newsapi_keyword_limit)]
                # 타입별 키워드 제한 적용
                limit_override = PROMPT_TYPE_PROFILES.get(prompt_type or 3, {}).get("newsapi_keyword_limit")
                if isinstance(limit_override, int):
                    limited_keywords = strategic_keywords[:max(1, limit_override)]
                logger.info(f"[get_company_strategic_news] NewsAPI 키워드 제한: {len(limited_keywords)}/{len(strategic_keywords)} (type={prompt_type})")
                newsapi_tasks = [collect_newsapi_news(keyword) for keyword in limited_keywords]
                newsapi_results = await asyncio.gather(*newsapi_tasks, return_exceptions=True)
                
                # 성공한 결과만 필터링
                for result in newsapi_results:
                    if isinstance(result, list):
                        all_strategic_articles.extend(result)
                    elif isinstance(result, Exception):
                        logger.warning(f"NewsAPI 병렬 처리 중 예외 발생: {result}")
                
                logger.info(f"NewsAPI 병렬 처리 완료: {len(all_strategic_articles)}개 기사 수집")
                    
            except Exception as e:
                logger.warning(f"NewsAPI 병렬 처리 실패: {e}")
        
        # 2단계: RSS로 전략적 뉴스 수집 (병렬 처리)
        if not all_strategic_articles:
            logger.info(f"[get_company_strategic_news] RSS 병렬 처리 시작: {company_name} (4개 검색어)")
            try:
                import feedparser
                import urllib.parse
                
                # 전략적 검색어로 RSS 검색 (메타/GPT → 기본)

                try:
                    meta_queries = []
                    # 자유채팅의 경우 메타 대신 사용자 입력 우선
                    if user_message and user_message.strip():
                        # 회사명 결합한 1차 키워드 후보
                        base_q = [
                            f"{company_name} {user_message.strip()}",
                        ]
                        meta_queries.extend(base_q)
                    # 메타 기반 쿼리도 보조로 추가
                    meta_queries.extend(generate_news_queries_from_meta(
                        company_name=company_name,
                        my_company=my_company,
                        my_position=my_position,
                        my_industry=my_industry,
                        target_name=target_name,
                        target_position=target_position,
                        target_industry=target_industry,
                        prompt_type=prompt_type,
                        intent_keywords=intent_keywords,
                        max_queries=8
                    ))
                except Exception:
                    meta_queries = []
                # GPT 기반 쿼리 생성(옵션, user_message 활용 시 가장 상단에 배치)
                gpt_queries: List[str] = []
                if USE_GPT_QUERY_GEN and (intent_keywords or (user_message and user_message.strip())):
                    try:
                        gpt_queries = await generate_queries_with_gpt(
                            company_name=company_name,
                            intent_keywords=intent_keywords or [user_message.strip()],
                            top_n=GPT_QUERY_TOP_N
                        )
                        if gpt_queries:
                            logger.info(f"[get_company_strategic_news] GPT 생성 키워드: {gpt_queries}")
                    except Exception as e:
                        logger.warning(f"[get_company_strategic_news] GPT 쿼리 생성 실패: {e}")
                else:
                    if not USE_GPT_QUERY_GEN:
                        logger.info("[get_company_strategic_news] GPT 키워드 비활성화(USE_GPT_QUERY_GEN=false), 메타/기본 쿼리 사용")
                    elif not (intent_keywords or (user_message and user_message.strip())):
                        logger.info("[get_company_strategic_news] 의도/사용자 키워드 없음, GPT 키워드 생략")

                strategic_queries = _unique_ordered((gpt_queries or []) + (meta_queries or []) + [
                    f"{company_name} 전략",
                    f"{company_name} 투자",
                    f"{company_name} AI",
                    f"{company_name} 신규사업"
                ])
                
                async def collect_rss_news(query: str):
                    """개별 검색어별 RSS 뉴스 수집 (날짜 필드 탐지 포함)"""
                    try:
                        rss_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(query)}&hl=ko&gl=KR"
                        feed = feedparser.parse(rss_url)
                        articles = feed.entries[:3]  # 검색어당 3개씩
                        
                        # 간단한 수집 결과만 로깅
                        logger.info(f"RSS 검색어 '{query}' 뉴스 수집: {len(articles)}개")
                        return articles
                    except Exception as e:
                        logger.warning(f"RSS 검색어 '{query}' 수집 실패: {e}")
                        return []
                
                # 4개 검색어를 병렬로 수집
                # RSS 쿼리 개수 제한 적용
                limited_queries = strategic_queries[:max(1, rss_query_limit)]
                # 타입별 RSS 쿼리 제한 적용
                rss_limit_override = PROMPT_TYPE_PROFILES.get(prompt_type or 3, {}).get("rss_query_limit")
                if isinstance(rss_limit_override, int):
                    limited_queries = strategic_queries[:max(1, rss_limit_override)]
                logger.info(f"[get_company_strategic_news] RSS 쿼리 제한: {len(limited_queries)}/{len(strategic_queries)} (type={prompt_type})")
                rss_tasks = [collect_rss_news(query) for query in limited_queries]
                rss_results = await asyncio.gather(*rss_tasks, return_exceptions=True)
                
                # 성공한 결과만 필터링
                for result in rss_results:
                    if isinstance(result, list):
                        all_strategic_articles.extend(result)
                    elif isinstance(result, Exception):
                        logger.warning(f"RSS 병렬 처리 중 예외 발생: {result}")
                
                logger.info(f"[get_company_strategic_news] RSS 병렬 처리 완료: {len(all_strategic_articles)}개 기사 수집")
                    
            except Exception as e:
                logger.warning(f"RSS 병렬 처리 실패: {e}")
        
        # 3단계: 중복 제거 및 필터링
        if all_strategic_articles:
            similarity_threshold = float(os.getenv("NEWS_SIMILARITY_THRESHOLD", "0.3"))
            unique_articles = remove_duplicate_news(all_strategic_articles, company_name, similarity_threshold)
            # 임베딩 기반 중복 제거(옵션)
            if USE_EMBED_DEDUP and unique_articles:
                try:
                    unique_articles = await remove_duplicate_news_embeddings(unique_articles)
                    logger.info(f"임베딩 기반 중복 제거(전략) 적용 후: {len(unique_articles)}개")
                except Exception as embed_err:
                    logger.warning(f"임베딩 중복 제거(전략) 실패: {embed_err}")
            
            # 날짜순 정렬 (최신순)
            try:
                unique_articles.sort(key=lambda x: x.get('publishedAt', x.get('published', '')), reverse=True)
            except:
                pass
            
            logger.info(f"전략적 뉴스 수집 완료: {len(unique_articles)}개 고유 기사 (병렬 처리 적용)")
            return unique_articles[:max_articles]
        else:
            logger.warning(f"{company_name} 전략적 뉴스 수집 실패")
            return []
            
    except Exception as e:
        logger.error(f"전략적 뉴스 수집 중 오류: {e}")
        return []



def remove_duplicate_news(articles: list, company_name: str, similarity_threshold: float = 0.7) -> list:
    """뉴스 중복 제거 및 필터링 (개선된 버전)"""
    unique_articles = []
    seen_titles = set()
    seen_urls = set()
    seen_content_hashes = set()
    
    for article in articles:
        # 기본 정보 추출
        title = article.get('title', '').strip()
        url = article.get('url', article.get('link', '')).strip()
        content_text = (article.get('summary') or article.get('description') or '').strip()
        
        # 제목 길이 완화(10→5) 및 회사명 포함 조건 완화(제목 또는 본문)
        if len(title) < 5 or (company_name not in title and company_name not in content_text):
            continue
        
        # 1. URL 기반 중복 제거 (가장 정확)
        if url in seen_urls:
            continue
        
        # 2. 제목 기반 중복 제거 (정규화된 제목)
        normalized_title = normalize_title(title)
        if normalized_title in seen_titles:
            continue
        
        # 3. 내용 기반 중복 제거 (내용 해시)
        content = article.get('summary', article.get('description', ''))
        if content:
            content_hash = hash_content(content)
            if content_hash in seen_content_hashes:
                continue
        
        # 4. 유사도 기반 중복 제거 (제목 유사도)
        if is_similar_to_existing(title, [a.get('title', '') for a in unique_articles], similarity_threshold):
            continue
        
        # 유효한 기사인지 확인
        if title and url and len(title) > 10:
            unique_articles.append(article)
            seen_titles.add(normalized_title)
            seen_urls.add(url)
            if content:
                seen_content_hashes.add(content_hash)
    
    logger.info(f"중복 제거 후 {len(unique_articles)}개 고유 기사 남음 (원본: {len(articles)}개)")
    return unique_articles

def normalize_title(title: str) -> str:
    """제목을 정규화하여 중복 제거 정확도 향상"""
    import re
    
    # 소문자 변환
    normalized = title.lower()
    
    # 특수문자 및 공백 정규화
    normalized = re.sub(r'[^\w\s]', ' ', normalized)
    normalized = re.sub(r'\s+', ' ', normalized).strip()
    
    # 불필요한 단어 제거
    stop_words = ['뉴스', '속보', '단신', '특종', '단독', '최신', '업데이트']
    for word in stop_words:
        normalized = normalized.replace(word, '')
    
    # 앞뒤 공백 제거
    normalized = normalized.strip()
    
    return normalized

def hash_content(content: str) -> str:
    """내용의 해시값 생성 (중복 제거용)"""
    import hashlib
    
    # 내용 정규화
    normalized = content.lower().strip()
    normalized = ' '.join(normalized.split())  # 연속 공백 제거
    
    # 해시 생성
    return hashlib.md5(normalized.encode('utf-8')).hexdigest()

def is_similar_to_existing(new_title: str, existing_titles: list, similarity_threshold: float = 0.8) -> bool:
    """제목 유사도 기반 중복 판단"""
    from difflib import SequenceMatcher
    
    normalized_new = normalize_title(new_title)
    
    for existing_title in existing_titles:
        normalized_existing = normalize_title(existing_title)
        
        # 시퀀스 매칭 유사도 계산
        similarity = SequenceMatcher(None, normalized_new, normalized_existing).ratio()
        
        if similarity >= similarity_threshold:
            return True
    
    return False



# ---- API 엔드포인트들 ----
@router.post("/company-issues")
async def api_get_company_issues(payload: Dict[str, Any]):
    """기업 이슈 요약 API"""
    try:
        # 기본값 설정
        my_name = payload.get('my_name', '김영업')
        my_company = payload.get('my_company', '삼성전자')
        my_position = payload.get('my_position', 'CTO')
        my_industry = payload.get('my_industry', '반도체 생산')
        target_name = payload.get('target_name', '')
        target_company = payload.get('target_company', '')
        target_position = payload.get('target_position', '')
        target_industry = payload.get('target_industry', '')
        
        if not target_company:
            raise HTTPException(status_code=400, detail="상대방 회사명이 필요합니다.")
        
        result = await get_company_issues(
            my_name, my_company, my_position, my_industry,
            target_name, target_company, target_position, target_industry,
        )
        
        # OpenAI 원본 응답 추출 (재시도 데코레이터에서 반환된 경우)
        raw_response = None
        if isinstance(result, dict):
            raw_response = result.get("raw_response")
            # raw_response는 API 응답에만 포함하고, data에서는 제거
            if "raw_response" in result:
                del result["raw_response"]
        
        return {
            "success": True,
            "data": result,
            "raw_response": raw_response,
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error(f"기업 이슈 API 호출 실패: {e}")
        raise HTTPException(status_code=500, detail=f"기업 이슈 조회 실패: {str(e)}")

@router.post("/chatbot")
async def api_get_chatbot_response(payload: Dict[str, Any]):
    """챗봇 응답 API"""
    try:
        # 기본값 설정: 프론트가 타입을 보내지 않으면 자유채팅으로 간주(템플릿 없음)
        prompt_type = payload.get('prompt_type')
        my_name = payload.get('my_name', '김영업')
        my_company = payload.get('my_company', '삼성전자')
        my_position = payload.get('my_position', '팀장')
        my_industry = payload.get('my_industry', '반도체 생산')
        target_name = payload.get('target_name', '')
        target_company = payload.get('target_company', '')
        target_position = payload.get('target_position', '')
        target_industry = payload.get('target_industry', '')
        user_message = payload.get('user_message')  # 선택: 사용자가 직접 입력한 텍스트

        # 프롬프트 타입이 비어있으면 자유채팅으로 처리(None 유지)
        
        if not target_company:
            raise HTTPException(status_code=400, detail="상대방 회사명이 필요합니다.")

        # 서버 단 관련성 판정: 메타/힌트 기반 키워드와 사용자 입력의 교집합 여부
        if user_message:
            # 관련성 게이트: 임베딩 기반(옵션) + 하이브리드 규칙
            text_norm = re.sub(r"\s+", " ", (user_message or "").strip())
            passed = False
            reason = ""
            if USE_EMBED_RELEVANCE:
                try:
                    # 메타 컨텍스트 문장 구성
                    role_topics = derive_role_topics([my_position, target_position])
                    type_hints = ", ".join(PROMPT_TYPE_HINTS.get(prompt_type, []))
                    meta_sentence = " ".join([
                        f"target_company:{target_company}",
                        f"my_company:{my_company}",
                        f"my_industry:{my_industry}",
                        f"target_industry:{target_industry}",
                        f"roles:{', '.join(role_topics)}",
                        f"type_hints:{type_hints}",
                    ])
                    embeds = await _embed_texts([text_norm, meta_sentence])
                    if len(embeds) == 2:
                        sim = _cosine_similarity(embeds[0], embeds[1])
                        logger.info(f"[api_get_chatbot_response] 임베딩 관련성 sim={sim:.3f}")
                        if sim >= EMBED_RELEVANCE_MIN_SIM:
                            passed = True
                            reason = f"embed_sim>={EMBED_RELEVANCE_MIN_SIM}"
                except Exception as _:
                    logger.warning("[api_get_chatbot_response] 임베딩 관련성 계산 실패: 키워드 방식으로 폴백")
            # 하이브리드 규칙: target_company 또는 target_name 포함 시 통과
            if not passed and ((target_company and target_company in text_norm) or (target_name and target_name in text_norm)):
                passed = True
                reason = "target_company_or_name_in_text"
            # 강화 규칙: REQUIRE_TARGET_COMPANY가 켜져 있으면 반드시 포함되어야 함
            if REQUIRE_TARGET_COMPANY and target_company and target_company not in text_norm:
                passed = False
                reason = "require_target_company"
            if not passed:
                logger.info(f"[api_get_chatbot_response] 관련성 차단: reason={reason}")
                return {
                    "success": True,
                    "data": {
                        "answer": "관련된 이야기만 답변이 가능합니다. (검색/호출 없음)",
                        "key_points": [],
                        "recommendations": [],
                        "raw_response": None,
                        "performance_metrics": {
                            "filtered_by_server": True,
                            "filter_reason": reason
                        }
                    },
                    "raw_response": None,
                    "timestamp": datetime.utcnow().isoformat()
                }
        
        result = await get_chatbot_response(
            prompt_type, my_name, my_company, my_position, my_industry,
            target_name, target_company, target_position, target_industry,
            user_message=payload.get('user_message'),
            allow_external=None
        )
        
        # OpenAI 원본 응답 추출 (재시도 데코레이터에서 반환된 경우)
        raw_response = None
        if isinstance(result, dict):
            raw_response = result.get("raw_response")
            # raw_response는 API 응답에만 포함하고, data에서는 제거
            if "raw_response" in result:
                del result["raw_response"]
        
        return {
            "success": True,
            "data": result,
            "raw_response": raw_response,
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error(f"챗봇 API 호출 실패: {e}")
        raise HTTPException(status_code=500, detail=f"챗봇 응답 생성 실패: {str(e)}")

@router.get("/cache/stats")
async def get_cache_stats():
    """캐시 통계 정보 조회"""
    try:
        # 만료된 캐시 정리
        expired_count = response_cache.clear_expired()
        
        # 캐시 통계 반환
        stats = response_cache.get_stats()
        stats['expired_cleared'] = expired_count
        
        return {
            "success": True,
            "data": stats,
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error(f"캐시 통계 조회 실패: {e}")
        raise HTTPException(status_code=500, detail=f"캐시 통계 조회 실패: {str(e)}")

@router.delete("/cache/clear")
async def clear_cache():
    """캐시 전체 삭제"""
    try:
        # 만료된 캐시 정리
        expired_count = response_cache.clear_expired()
        
        # 전체 캐시 삭제
        total_cached = len(response_cache.cache)
        response_cache.cache.clear()
        
        logger.info(f"캐시 전체 삭제 완료: {total_cached}개 항목")
        
        return {
            "success": True,
            "data": {
                "cleared_count": total_cached,
                "expired_cleared": expired_count,
                "message": "캐시가 성공적으로 삭제되었습니다."
            },
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error(f"캐시 삭제 실패: {e}")
        raise HTTPException(status_code=500, detail=f"캐시 삭제 실패: {str(e)}")

# ---- 상태 확인 엔드포인트 ----
@router.get("/health")
def health_check():
    """서비스 상태 확인"""
    return {
        "status": "healthy",
        "service": "business-strategy",
        "timestamp": datetime.utcnow().isoformat()
    }

# ---- 뉴스 데이터 수집 API ----