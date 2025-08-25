# router/ai_analytics/ai_analytics.py
"""
AI Analytics Router - 명함 기반 비즈니스 전략 분석 (GPT-4o-mini 최적화)

- /business-strategy/company-issues : 기업 이슈 요약 (명함 idx 기반)
- /business-strategy/chatbot/templated : 템플릿 챗봇 (명함 idx 기반)  
- /business-strategy/chatbot/free : 자유 챗봇 (명함 idx 기반)

성능 개선 사항:
1. 병렬 처리: 개별 기사 요약을 동시에 처리
2. 배치 요청: 통합 요약을 개별 요약과 함께 처리
3. 토큰 최적화: 적절한 max_tokens 설정으로 응답 속도 향상
4. 프롬프트 최적화: 간결한 프롬프트로 처리 시간 단축
5. 비동기 클라이언트: OpenAI API 호출 최적화

환경변수:
- OPENAI_API_KEY : OpenAI API 키 (필수)
- OPENAI_MODEL   : gpt-4o-mini (고정, 비용 효율적)
- NEWS_SIMILARITY_THRESHOLD : 유사도 임계값 (선택, 기본값: 0.3)
- NEWS_YEARS_BACK : 뉴스 수집 기간 (선택, 기본값: 3개월)

**중요**: 
1. GPT-4o-mini 모델만 사용하여 비용을 최적화합니다
2. 뉴스 수집은 RSS 피드로만 수행합니다 (NewsAPI 미사용)
3. 웹 검색 기능은 사용하지 않아 토큰을 절약합니다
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

from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel, Field
from openai import AsyncOpenAI
import numpy as np
import httpx
from rag.simple import (
    apply_token_budget,
)
from db.navi.ai_analytics.crud import get_biz_card_info
from db.navi.ai_analytics.crud import save_ai_analytics_result

# JWT 인증 모듈 import
from auth.jwt_decode import decode_jwt

# 로거 설정
logger = logging.getLogger(__name__)

# ---- 환경별 API 제한 유틸리티 ----
def check_production_environment():
    """프로덕션 환경에서만 API 호출 허용"""
    from config.settings import Settings
    settings = Settings()
    
    if settings.ENVIRONMENT not in ["production", "prd"]:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=400, 
            detail=f"이 API는 프로덕션 환경에서만 사용할 수 있습니다. 현재 환경: {settings.ENVIRONMENT}"
        )

# ---- JWT 인증 의존성 함수 ----
async def verify_api_key(user_api_key: str = Header(None, alias="User-Api-Key")) -> str:
    """
    User-Api-Key 헤더를 검증하고 userIdx를 반환하는 의존성 함수
    
    Args:
        user_api_key: User-Api-Key 헤더 값 (선택적)
        
    Returns:
        str: 검증된 userIdx 또는 기본값
        
    Raises:
        HTTPException: 인증 실패 시 (헤더가 제공된 경우에만)
    """
    try:
        # 헤더가 제공되지 않은 경우 기본값 반환 (실제 서비스용)
        if not user_api_key:
            return "default_user"  # 또는 실제 서비스에서 사용할 기본 사용자 ID
        
        # JWT 토큰 디코딩 (서명 검증 없이 디코딩)
        import jwt
        
        # JWT 토큰 디코딩
        decoded_token = jwt.decode(user_api_key, options={"verify_signature": False})
        
        # userIdx 값 추출
        user_idx = decoded_token.get("userIdx")
        if not user_idx:
            raise HTTPException(status_code=401, detail="JWT에 userIdx가 없습니다.")
        
        logger.info(f"API 키 인증 성공: userIdx={user_idx}")
        return str(user_idx)
        
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="JWT 토큰이 만료되었습니다.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="유효하지 않은 JWT 토큰입니다.")
    except Exception as e:
        logger.error(f"API 키 인증 실패: {e}")
        # 인증 실패 시에도 기본값 반환 (실제 서비스용)
        logger.warning("인증 실패로 기본 사용자 모드로 진행")
        return "default_user"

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
    """Log system resource snapshot."""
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
    
    # Format: CPU: 5.5%, MEM: 6.7% (123/1231 MB)
    parts = []
    if cpu is not None:
        parts.append(f"CPU: {cpu:.1f}%")
    if memp is not None:
        parts.append(f"MEM: {memp:.1f}% ({memu}/{memt} MB)")
    if gpuu is not None:
        parts.append(f"GPU: {gpuu:.1f}% ({gpum}/{gpumt} MB)")
    
    if parts:
        logger.info(f"System resources: {', '.join(parts)}")

# ---- 답변 캐싱 시스템 ----
class ResponseCache:
    """GPT 응답 캐싱 시스템 (1시간 TTL)"""
    
    def __init__(self, ttl_seconds: int = 3600):  # 기본값: 1시간
        self.cache = {}
        self.ttl_seconds = ttl_seconds
    
    def _generate_cache_key(self, function_name: str, **kwargs) -> str:
        """캐시 키 생성 (함수명 + 입력 파라미터들의 해시)"""
        # get_chatbot_response 함수에서 전달하는 cache_params만 사용
        # (이미 함수 내에서 prompt_type: 4에 대한 특별 처리가 완료됨)
        sorted_params = sorted(kwargs.items())
        
        param_string = f"{function_name}:{json.dumps(sorted_params, sort_keys=True)}"
        
        # SHA-256 해시 생성
        cache_key = hashlib.sha256(param_string.encode('utf-8')).hexdigest()
        
        # 디버깅을 위한 파라미터 요약 로그
        param_summary = {k: str(v)[:20] + "..." if len(str(v)) > 20 else str(v) for k, v in kwargs.items()}
        logger.debug(f"캐시 키 생성: {function_name}, 파라미터: {param_summary}, 키: {cache_key[:8]}...")
        
        return cache_key
    
    def get(self, function_name: str, **kwargs) -> Optional[Dict[str, Any]]:
        """캐시된 응답 조회"""
        cache_key = self._generate_cache_key(function_name, **kwargs)
        
        if cache_key in self.cache:
            cached_data = self.cache[cache_key]
            current_time = time.time()
            
            # TTL 확인
            if current_time - cached_data['timestamp'] < self.ttl_seconds:
                age_seconds = current_time - cached_data['timestamp']
                logger.info(f"캐시 히트: {function_name} (key: {cache_key[:8]}..., time: {age_seconds:.1f}초, TTL: {self.ttl_seconds}초)")
                return cached_data['response']
            else:
                # 만료된 캐시 삭제
                age_seconds = current_time - cached_data['timestamp']
                logger.info(f"캐시 만료: {function_name} (키: {cache_key[:8]}..., time: {age_seconds:.1f}초)")
                del self.cache[cache_key]
        
        logger.info(f"캐시 미스: {function_name} (키: {cache_key[:8]}...)")
        return None
    
    def set(self, function_name: str, response: Dict[str, Any], **kwargs) -> None:
        """응답을 캐시에 저장"""
        cache_key = self._generate_cache_key(function_name, **kwargs)
        
        self.cache[cache_key] = {
            'response': response,
            'timestamp': time.time()
        }
        
        # 캐시 크기 모니터링
        cache_size = len(self.cache)
        response_size = len(json.dumps(response).encode('utf-8')) / 1024  # KB
        
        logger.info(f"캐시 저장: {function_name} (키: {cache_key[:8]}..., 총 캐시: {cache_size}개, 응답 크기: {response_size:.1f}KB)")
        
        # 캐시 크기가 너무 커지면 경고
        if cache_size > 1000:
            logger.warning(f"캐시 크기가 너무 큽니다: {cache_size}개 항목")
    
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
            logger.info(f"만료된 캐시 {len(expired_keys)}개 정리 완료 (키: {[k[:8] + '...' for k in expired_keys[:5]]})")
        
        return len(expired_keys)
    
    def get_stats(self) -> Dict[str, Any]:
        """캐시 통계 정보 반환"""
        current_time = time.time()
        active_cache = {
            key: data for key, data in self.cache.items()
            if current_time - data['timestamp'] < self.ttl_seconds
        }
        
        # 함수별 캐시 통계
        function_stats = {}
        for key, data in active_cache.items():
            # 키에서 함수명 추출 (첫 번째 : 이전 부분)
            if ':' in key:
                func_name = key.split(':')[0]
                if func_name not in function_stats:
                    function_stats[func_name] = 0
                function_stats[func_name] += 1
        
        # 메모리 사용량 계산
        cache_size_mb = len(json.dumps(self.cache).encode('utf-8')) / (1024 * 1024)
        
        return {
            'total_cached': len(active_cache),
            'total_stored': len(self.cache),
            'ttl_seconds': self.ttl_seconds,
            'cache_size_mb': cache_size_mb,
            'function_stats': function_stats,
            'oldest_cache_age': min([current_time - data['timestamp'] for data in active_cache.values()]) if active_cache else 0,
            'newest_cache_age': max([current_time - data['timestamp'] for data in active_cache.values()]) if active_cache else 0
        }

# ---- RSS 단기 캐시 (외부 요청 절약) ----


# 전역 캐시 인스턴스
response_cache = ResponseCache(ttl_seconds=3600)  # 1시간 TTL

# 자동 캐시 정리를 위한 백그라운드 태스크
async def _auto_cache_cleanup():
    """백그라운드에서 주기적으로 만료된 캐시 정리"""
    while True:
        try:
            await asyncio.sleep(300)  # 5분마다 실행
            expired_count = response_cache.clear_expired()
            if expired_count > 0:
                logger.info(f"자동 캐시 정리: {expired_count}개 만료된 항목 제거")
        except Exception as e:
            logger.warning(f"자동 캐시 정리 실패: {e}")

# 백그라운드 태스크 시작
import asyncio
try:
    loop = asyncio.get_event_loop()
    if not loop.is_running():
        loop.create_task(_auto_cache_cleanup())
except Exception:
    pass  # 이미 실행 중인 경우 무시

# ---- Pydantic 모델 정의 ----
class BizCardRequest(BaseModel):
    """명함 기반 요청 모델"""
    my_biz_card_idx: int = Field(..., description="내 명함 인덱스", example=123, gt=0)
    target_biz_card_idx: int = Field(..., description="상대방 명함 인덱스", example=456, gt=0)

# ---- 메인 요청 모델 (명함 기반) ----

class CompanyIssuesBizCardRequest(BizCardRequest):
    """기업 이슈 분석 요청 모델 (명함 기반)"""
    
    class Config:
        json_schema_extra = {
            "example": {
                "my_biz_card_idx": 123,
                "target_biz_card_idx": 456
            }
        }



class ChatbotTemplatedBizCardRequest(BizCardRequest):
    """템플릿 챗봇 요청 모델 (명함 기반)"""
    prompt_type: int = Field(..., description="프롬프트 타입 (1: 관계구축, 2: 거래전략, 3: 전략분석, 4: 재무분석)", example=1)
    
    class Config:
        json_schema_extra = {
            "example": {
                "prompt_type": 1,
                "my_biz_card_idx": 123,
                "target_biz_card_idx": 456
            }
        }



class ChatbotFreeBizCardRequest(BizCardRequest):
    """자유 챗봇 요청 모델 (명함 기반)"""
    user_message: str = Field(..., description="자유 질문 메시지", example="SK하이닉스 최근 이슈 알려줘")
    
    class Config:
        json_schema_extra = {
            "example": {
                "my_biz_card_idx": 123,
                "target_biz_card_idx": 456,
                "user_message": "SK하이닉스 최근 이슈 알려줘"
            }
        }

# ---- 응답 모델 정의 ----
class IssueModel(BaseModel):
    """개별 이슈 모델"""
    title: str = Field(..., description="이슈 제목")
    summary: str = Field(..., description="이슈 요약")
    impact: str = Field(..., description="영향도 (높음/중간/낮음)")
    published_date: str = Field(..., description="발행일")
    business_opportunity: str = Field(..., description="비즈니스 기회")
    risk_assessment: str = Field(..., description="리스크 평가")
    source: str = Field(..., description="출처")
    url: str = Field(..., description="링크")

class CompanyIssuesResponse(BaseModel):
    """기업 이슈 분석 응답 모델"""
    success: bool = Field(..., description="성공 여부")
    data: dict = Field(..., description="분석 결과 데이터")
    timestamp: str = Field(..., description="응답 시간")

class ChatbotResponse(BaseModel):
    """챗봇 응답 모델"""
    success: bool = Field(..., description="성공 여부")
    data: dict = Field(..., description="챗봇 응답 데이터")
    timestamp: str = Field(..., description="응답 시간")

# 라우터 인스턴스
router = APIRouter(prefix="/business-strategy", tags=["business-strategy"])
# ---- 명함 기반 API 엔드포인트들 (메인) ----
@router.post("/chatbot/free", summary="자유 챗봇", description="명함 인덱스를 통해 사용자 질문에 대해 뉴스 기반으로 자유형 답변을 제공합니다.", response_model=ChatbotResponse)
async def api_get_chatbot_response_free(
    request: ChatbotFreeBizCardRequest,
    user_idx: str = Depends(verify_api_key)
) -> ChatbotResponse:
    """명함 기반 자유 챗봇 API"""
    try:
        # 프로덕션 환경에서만 API 호출 허용
        check_production_environment()
        
        # 명함 인덱스 필수값 검증
        if not request.my_biz_card_idx or not request.target_biz_card_idx:
            raise HTTPException(status_code=400, detail="명함 인덱스는 필수값입니다.")
        
        if request.my_biz_card_idx <= 0 or request.target_biz_card_idx <= 0:
            raise HTTPException(status_code=400, detail="유효하지 않은 명함 인덱스입니다.")
        
        # 명함 인덱스로부터 사용자 정보 추출
        my_user_info, target_user_info = convert_biz_card_request_to_user_info(
            request.my_biz_card_idx, 
            request.target_biz_card_idx
        )
        
        if not my_user_info.get("my_company") or not target_user_info.get("target_company"):
            raise HTTPException(status_code=400, detail="명함 정보를 찾을 수 없습니다.")

        # 사용자 ID 로깅 (디버깅용)
        if user_idx == "default_user":
            logger.info("기본 사용자 모드로 API 호출")
        else:
            logger.info(f"인증된 사용자 모드로 API 호출: userIdx={user_idx}")

        # 자유모드에서도 임베딩 기반 관련성 게이트 적용
        result = await get_free_mode_cached_answer(
            my_name=my_user_info["my_name"],
            my_company=my_user_info["my_company"],
            my_position=my_user_info["my_position"],
            my_industry=my_user_info["my_industry"],
            target_name=target_user_info["target_name"],
            target_company=target_user_info["target_company"],
            target_position=target_user_info["target_position"],
            target_industry=target_user_info["target_industry"],
            target_ceo_name=target_user_info.get("target_ceo_name", ""),
            user_message=request.user_message or "",
        )

        # DB에 AI 분석 결과 저장
        try:
            # 프롬프트 타입과 내용 구성
            prompt_type = "free_chatbot"
            
            # biz_card_info에서 ownerUserIdx 조회
            from db.navi.ai_analytics.crud import get_owner_user_idx_from_biz_card
            owner_user_idx = get_owner_user_idx_from_biz_card(request.my_biz_card_idx)
            
            if owner_user_idx:
                # 실제 GPT API에 전달되는 전체 프롬프트 구성
                system_prompt = "자유 채팅 어시스턴트. JSON만 응답: {\n  \"answer\": \"자유 형식 답변\",\n  \"key_points\": [\"핵심1\", \"핵심2\"],\n  \"recommendations\": [\"제안1\", \"제안2\"]\n}"
                user_prompt = f"자유 질문: {(request.user_message or '').strip()}\n\n상황 정보(요약):\n내: {my_user_info['my_name']}({my_user_info['my_company']}, {my_user_info['my_position']}, {my_user_info['my_industry']})\n상대: {target_user_info['target_name']}({target_user_info['target_company']}, {target_user_info['target_position']}, {target_user_info['target_industry']})\n\n질문에 자연스럽고 간결하게 답하세요."
                
                # 전체 프롬프트를 promptText에 저장
                prompt_text = f"System: {system_prompt}\n\nUser: {user_prompt}"
                
                # 캐시 히트 여부 확인 (result에서 확인)
                is_cache_hit = False
                if isinstance(result, dict) and "performance_metrics" in result:
                    # performance_metrics에 cache_hit 정보가 있으면 사용
                    is_cache_hit = result.get("performance_metrics", {}).get("cache_hit", False)
                
                # DB 저장 (비동기로 실행하여 응답 속도에 영향 없도록)
                import asyncio
                asyncio.create_task(
                    save_ai_analytics_result(
                        prompt_type=prompt_type,
                        prompt_text=prompt_text,
                        user_idx=owner_user_idx,
                        biz_card_idx=request.my_biz_card_idx,
                        is_cache_hit=is_cache_hit
                    )
                )
                logger.info(f"AI 분석 결과 DB 저장 작업 시작: promptType={prompt_type}, userIdx={owner_user_idx}, is_cache_hit={is_cache_hit}")
            else:
                logger.warning(f"ownerUserIdx를 찾을 수 없어 DB 저장을 건너뜁니다: bizCardIdx={request.my_biz_card_idx}")
        except Exception as db_error:
            logger.error(f"DB 저장 작업 시작 실패: {db_error}")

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
        logger.error(f"명함 기반 자유채팅 API 호출 실패: {e}")
        raise HTTPException(status_code=500, detail=f"자유채팅 응답 생성 실패: {str(e)}")




@router.post("/chatbot/templated", summary="템플릿 챗봇", description="명함 인덱스를 통해 프롬프트 타입에 따라 관계구축, 거래전략, 전략분석, 재무분석 답변을 제공합니다.", response_model=ChatbotResponse)
async def api_get_chatbot_response_templated(
    request: ChatbotTemplatedBizCardRequest,
    user_idx: str = Depends(verify_api_key)
) -> ChatbotResponse:
    """명함 기반 템플릿 챗봇 API"""
    try:
        # 프로덕션 환경에서만 API 호출 허용
        check_production_environment()
        
        # 명함 인덱스 필수값 검증
        if not request.my_biz_card_idx or not request.target_biz_card_idx:
            raise HTTPException(status_code=400, detail="명함 인덱스는 필수값입니다.")
        
        if request.my_biz_card_idx <= 0 or request.target_biz_card_idx <= 0:
            raise HTTPException(status_code=400, detail="유효하지 않은 명함 인덱스입니다.")
        
        # 명함 인덱스로부터 사용자 정보 추출
        my_user_info, target_user_info = convert_biz_card_request_to_user_info(
            request.my_biz_card_idx, 
            request.target_biz_card_idx
        )
        
        if not my_user_info.get("my_company") or not target_user_info.get("target_company"):
            raise HTTPException(status_code=400, detail="명함 정보를 찾을 수 없습니다.")

        # 사용자 ID 로깅 (디버깅용)
        if user_idx == "default_user":
            pass
        else:
            pass

        result = await get_chatbot_response(
            prompt_type=request.prompt_type,
            my_name=my_user_info["my_name"],
            my_company=my_user_info["my_company"],
            my_position=my_user_info["my_position"],
            my_industry=my_user_info["my_industry"],
            target_name=target_user_info["target_name"],
            target_company=target_user_info["target_company"],
            target_position=target_user_info["target_position"],
            target_industry=target_user_info["target_industry"],
            target_ceo_name=target_user_info.get("target_ceo_name"),  # 대표명 추가
            user_message=None,
            allow_external=TEMPLATED_ALLOW_EXTERNAL,
        )
        
        # 디버깅: result 내용 로그 출력
        logger.info(f"=== 템플릿 챗봇 API 디버깅 ===")
        logger.info(f"prompt_type: {request.prompt_type}")
        logger.info(f"result type: {type(result)}")
        if isinstance(result, dict):
            logger.info(f"result keys: {list(result.keys())}")
            if "prompt_info" in result:
                logger.info(f"prompt_info found: {result['prompt_info']}")
            else:
                logger.info("prompt_info NOT found in result")
        else:
            logger.info(f"result is not dict: {result}")

        # DB에 AI 분석 결과 저장
        try:
            # 프롬프트 타입과 내용 구성
            prompt_type = f"templated_chatbot_{request.prompt_type}"
            
            # biz_card_info에서 ownerUserIdx 조회
            from db.navi.ai_analytics.crud import get_owner_user_idx_from_biz_card
            owner_user_idx = get_owner_user_idx_from_biz_card(request.my_biz_card_idx)
            
            if owner_user_idx:
                # result에서 prompt_info 추출하여 전체 프롬프트 구성
                if isinstance(result, dict) and "prompt_info" in result:
                    prompt_info = result["prompt_info"]
                    system_prompt = prompt_info.get("system_prompt", "")
                    user_prompt = prompt_info.get("user_prompt", "")
                    prompt_text = f"System: {system_prompt}\n\nUser: {user_prompt}"
                else:
                    # fallback: 기본 프롬프트 정보
                    prompt_text = f"템플릿 챗봇 - 프롬프트 타입: {request.prompt_type}"
                
                # DB 저장 (비동기로 실행하여 응답 속도에 영향 없도록)
                import asyncio
                asyncio.create_task(
                    save_ai_analytics_result(
                        prompt_type=prompt_type,
                        prompt_text=prompt_text,
                        user_idx=owner_user_idx,
                        biz_card_idx=request.my_biz_card_idx
                    )
                )
                logger.info(f"AI 분석 결과 DB 저장 작업 시작: promptType={prompt_type}, userIdx={owner_user_idx}")
            else:
                logger.warning(f"ownerUserIdx를 찾을 수 없어 DB 저장을 건너뜁니다: bizCardIdx={request.my_biz_card_idx}")
        except Exception as db_error:
            logger.error(f"DB 저장 작업 시작 실패: {db_error}")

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
        logger.error(f"명함 기반 템플릿 챗봇 API 호출 실패: {e}")
        raise HTTPException(status_code=500, detail=f"템플릿 챗봇 응답 생성 실패: {str(e)}")



# ---- 명함 정보 조회 유틸리티 ----
def get_user_info_from_biz_card(biz_card_idx: int) -> dict:
    """명함 인덱스로부터 사용자 정보 추출"""
    # 하드코딩으로 고정 (임시)
    # return {
    #     "name": "홍길동",  # 하드코딩
    #     "company": "삼성전기 주식회사",  # 하드코딩
    #     "position": "팀장",  # 하드코딩
    #     "industry": "반도체 생산",  # 하드코딩
    #     "cmpIdx": "123"  # 하드코딩
    # }
    
    # 기존 코드 (주석 처리)
    try:
        biz_info = get_biz_card_info(biz_card_idx)
        if not biz_info:
            logger.warning(f"명함 정보를 찾을 수 없습니다: bizCardIdx={biz_card_idx}")
            return {}
        
        # 필수 필드 확인 (이름과 기업명은 필수, 직책과 업종은 선택)
        name = biz_info.get("name")
        company = biz_info.get("company")
        
        if not name or not company:
            logger.warning(f"필수 정보 누락: bizCardIdx={biz_card_idx}, name={name}, company={company}")
            return {}
        
        logger.info(f"명함 정보 조회 성공: bizCardIdx={biz_card_idx}, name={name}, company={company}, position={biz_info.get('position')}, industry={biz_info.get('industry')}")
        
        return {
            "name": name,
            "company": company,
            "position": biz_info.get("position", ""),  # 선택사항
            "industry": biz_info.get("industry", ""),  # 선택사항
            "cmpIdx": biz_info.get("cmpIdx", ""),
            "ceo_name": biz_info.get("ceo_name", "")  # 대표명 추가
        }
    except Exception as e:
        logger.error(f"명함 정보 조회 실패: bizCardIdx={biz_card_idx}, error={e}")
        return {}

def convert_biz_card_request_to_user_info(my_biz_card_idx: int, target_biz_card_idx: int) -> tuple[dict, dict]:
    """명함 인덱스를 기존 사용자 정보 형태로 변환"""
    # 하드코딩으로 고정 (임시)
    # my_user_info = {
    #     "my_name": "홍길동",  # 하드코딩
    #     "my_company": "셀트리온",  # 하드코딩
    #     "my_position": "팀장",  # 하드코딩
    #     "my_industry": "반도체 생산"  # 하드코딩
    # }
    
    # target_user_info = {
    #     "target_name": "김철수",  # 하드코딩
    #     "target_company": "삼성전기 주식회사 주식회사",  # 하드코딩
    #     "target_position": "과장",  # 하드코딩
    #     "target_industry": "반도체 생산"  # 하드코딩
    # }
    
    # return my_user_info, target_user_info
    
    # 기존 코드 (주석 처리)
    try:
        my_info = get_user_info_from_biz_card(my_biz_card_idx)
        target_info = get_user_info_from_biz_card(target_biz_card_idx)
        
        # 필수 정보가 없는 경우 빈 딕셔너리 반환
        if not my_info or not target_info:
            logger.error(f"필수 명함 정보 누락: my_biz_card_idx={my_biz_card_idx}, target_biz_card_idx={target_biz_card_idx}")
            return {}, {}
        
        my_user_info = {
            "my_name": my_info.get("name", ""),
            "my_company": my_info.get("company", ""),
            "my_position": my_info.get("position", ""),
            "my_industry": my_info.get("industry", "")
        }
        
        target_user_info = {
            "target_name": target_info.get("name", ""),
            "target_company": target_info.get("company", ""),
            "target_position": target_info.get("position", ""),
            "target_industry": target_info.get("industry", ""),
            "target_ceo_name": target_info.get("ceo_name", "")  # 대표명 추가
        }
        
        return my_user_info, target_user_info
    except Exception as e:
        logger.error(f"명함 정보 변환 실패: my_biz_card_idx={my_biz_card_idx}, target_biz_card_idx={target_biz_card_idx}, error={e}")
        return {}, {}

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

# 프롬프트 타입별 모델 설정 (환경변수로 오버라이드 가능)
PROMPT_TYPE_1_MODEL = os.getenv("PROMPT_TYPE_1_MODEL", OPENAI_MODEL)  # 관계 구축
PROMPT_TYPE_2_MODEL = os.getenv("PROMPT_TYPE_2_MODEL", OPENAI_MODEL)  # 거래 전략
PROMPT_TYPE_3_MODEL = os.getenv("PROMPT_TYPE_3_MODEL", OPENAI_MODEL)  # 전략 분석
PROMPT_TYPE_4_MODEL = os.getenv("PROMPT_TYPE_4_MODEL", "gpt-4o-mini")     # 재무 분석 (기본값: gpt-4o, GPT-5 사용 가능)

# ---- 기타 동작 플래그 ----

REQUIRE_TARGET_COMPANY = _env_bool("REQUIRE_TARGET_COMPANY", False)
USE_INTERNAL_SOURCES = _env_bool("USE_INTERNAL_SOURCES", False)
INTERNAL_SOURCE_TIMEOUT_MS = _env_int("INTERNAL_SOURCE_TIMEOUT_MS", 800)

USE_JSONL_RAG = _env_bool("USE_JSONL_RAG", False)
FREE_ALLOW_EXTERNAL = _env_bool("FREE_ALLOW_EXTERNAL", True)
TEMPLATED_ALLOW_EXTERNAL = _env_bool("TEMPLATED_ALLOW_EXTERNAL", True)

# === 설정 로깅 ===
logger.info(f"[설정] 내부 RAG: {'ON' if USE_INTERNAL_SOURCES else 'OFF'}")

logger.info(f"[설정] 관련성 체크: 임베딩 기반 추론 방식")

# 프롬프트 타입별 모델 설정 로깅
logger.info(f"[설정] 프롬프트 타입별 모델: 1번(관계구축)={PROMPT_TYPE_1_MODEL}, 2번(거래전략)={PROMPT_TYPE_2_MODEL}, 3번(전략분석)={PROMPT_TYPE_3_MODEL}, 4번(재무분석)={PROMPT_TYPE_4_MODEL}")

# 프롬프트 타입별 임베딩/쿼리 프로파일
PROMPT_TYPE_PROFILES: dict[int, dict[str, Any]] = {
    1: {  # 관계 구축
        "embed_top_n": 2,
        "embed_min_sim": 0.60,
        "rss_query_limit": 6,
        "newsapi_keyword_limit": 6,
        "extra_candidates": ["협력", "파트너십", "커뮤니케이션", "조직", "고객", "신뢰"],
        "model": PROMPT_TYPE_1_MODEL,  # 환경변수로 설정 가능
    },
    2: {  # 거래 전략
        "embed_top_n": 2,
        "embed_min_sim": 0.55,
        "rss_query_limit": 3,
        "newsapi_keyword_limit": 3,
        "extra_candidates": ["거래", "계약", "가격", "시장", "경쟁", "공급망"],
        "model": PROMPT_TYPE_2_MODEL,  # 환경변수로 설정 가능
    },
    3: {  # 전략 분석
        "embed_top_n": 3,
        "embed_min_sim": 0.50,
        "rss_query_limit": 3,
        "newsapi_keyword_limit": 3,
        "extra_candidates": ["전략", "투자", "신규사업", "AI", "M&A", "확장"],
        "model": PROMPT_TYPE_3_MODEL,  # 환경변수로 설정 가능
    },
    4: {  # 재무 분석 및 전망 (RSS 수집 없이 GPT 내장 지식만 활용)
        "embed_top_n": 0,  # RSS 수집 비활성화
        "embed_min_sim": 0.0,  # RSS 수집 비활성화
        "rss_query_limit": 0,  # RSS 수집 비활성화
        "newsapi_keyword_limit": 0,  # RSS 수집 비활성화
        "extra_candidates": ["재무", "매출", "손익", "투자", "전망", "분석"],
        "model": PROMPT_TYPE_4_MODEL,  # 환경변수로 설정 가능 (기본값: gpt-4o, GPT-5 사용 가능)
        "skip_rss_collection": True,  # RSS 수집 완전 건너뛰기
        "max_tokens": 1500,  # 재무 분석 전용 토큰 제한 (긴 답변 허용)
    },
}

def _get_openai_client():
    """OpenAI 클라이언트 반환 (비동기)"""
    # 환경변수에서 API 키 가져오기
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

async def remove_duplicate_news(articles: List[dict], company_name: str, similarity_threshold: float = 0.3) -> List[dict]:
    """
    기사 리스트에서 제목 기반으로 중복을 제거합니다.
    (1차 중복 제거용)
    """
    if not articles:
        return []
    
    logger.info(f"[remove_duplicate_news] 중복제거 시작: {len(articles)}개 기사")
    logger.info(f"[remove_duplicate_news] 유사도 임계값: {similarity_threshold}")
    
    seen_titles = set()
    unique_articles = []
    
    for article in articles:
        title = article.get('title', '')
        if title and title not in seen_titles:
            unique_articles.append(article)
            seen_titles.add(title)
    
    logger.info(f"[remove_duplicate_news] 중복제거 완료: {len(unique_articles)}개 기사")
    return unique_articles

async def check_business_relevance(
    user_message: str,
    company_context: str,
    my_name: str = "",
    my_company: str = "",
    my_position: str = "",
    my_industry: str = "",
    target_name: str = "",
    target_company: str = "",
    target_position: str = "",
    target_industry: str = "",
    target_ceo_name: str = "",
    relevance_threshold: float = 0.5
) -> Tuple[bool, float]:
    """사용자 질문이 비즈니스 맥락과 관련이 있는지 임베딩 기반으로 검사 + 포괄적 가산점 로직"""
    try:
        # 사용자 질문과 비즈니스 맥락을 임베딩
        texts = [user_message, company_context]
        embeddings = await _embed_texts(texts)
        
        if len(embeddings) != 2:
            return False, 0.0
        
        # 코사인 유사도 계산
        base_similarity = _cosine_similarity(embeddings[0], embeddings[1])
        
        # 임베딩 기반 가산점 로직 (명함 데이터 기반 강화)
        bonus_score = 0.0
        
        # 명함 정보들을 임베딩하여 사용자 질문과의 유사도 계산
        try:
            # 명함 정보들을 개별적으로 임베딩
            name_entities = []
            if target_name and target_name.strip():
                name_entities.append(f"이름: {target_name.strip()}")
            if my_name and my_name.strip():
                name_entities.append(f"내이름: {my_name.strip()}")
            if target_company and target_company.strip():
                name_entities.append(f"회사: {target_company.strip()}")
            if my_company and my_company.strip():
                name_entities.append(f"내회사: {my_company.strip()}")
            if target_ceo_name and target_ceo_name.strip():
                name_entities.append(f"CEO: {target_ceo_name.strip()}")
            if target_position and target_position.strip():
                name_entities.append(f"직책: {target_position.strip()}")
            if my_position and my_position.strip():
                name_entities.append(f"내직책: {my_position.strip()}")
            if target_industry and target_industry.strip():
                name_entities.append(f"업종: {target_industry.strip()}")
            if my_industry and my_industry.strip():
                name_entities.append(f"내업종: {my_industry.strip()}")
            
            if name_entities:
                # 사용자 질문과 각 명함 정보의 유사도 계산
                entity_texts = [user_message] + name_entities
                entity_embeddings = await _embed_texts(entity_texts)
                
                if len(entity_embeddings) > 1:
                    user_embedding = entity_embeddings[0]
                    
                    # 각 명함 정보와의 유사도 계산 및 가산점 부여
                    for i, entity in enumerate(name_entities, 1):
                        if i < len(entity_embeddings):
                            entity_embedding = entity_embeddings[i]
                            similarity = _cosine_similarity(user_embedding, entity_embedding)
                            
                            # 유사도가 높을수록 높은 가산점 부여
                            if similarity > 0.8:
                                if "이름:" in entity:
                                    bonus_score += 0.25  # 이름: 매우 높은 가산점
                                    logger.info(f"[check_business_relevance] 이름 유사도 {similarity:.3f}로 가산점 0.25 부여")
                                elif "회사:" in entity:
                                    bonus_score += 0.22  # 회사: 매우 높은 가산점
                                    logger.info(f"[check_business_relevance] 회사 유사도 {similarity:.3f}로 가산점 0.22 부여")
                                elif "CEO:" in entity:
                                    bonus_score += 0.20  # CEO: 높은 가산점
                                    logger.info(f"[check_business_relevance] CEO 유사도 {similarity:.3f}로 가산점 0.20 부여")
                                elif "직책:" in entity:
                                    bonus_score += 0.18  # 직책: 높은 가산점
                                    logger.info(f"[check_business_relevance] 직책 유사도 {similarity:.3f}로 가산점 0.18 부여")
                                elif "업종:" in entity:
                                    bonus_score += 0.12  # 업종: 중간 가산점
                                    logger.info(f"[check_business_relevance] 업종 유사도 {similarity:.3f}로 가산점 0.12 부여")
                            elif similarity > 0.6:
                                # 중간 유사도에도 가산점 부여 (절반)
                                if "이름:" in entity:
                                    bonus_score += 0.12
                                elif "회사:" in entity:
                                    bonus_score += 0.11
                                elif "CEO:" in entity:
                                    bonus_score += 0.10
                                elif "직책:" in entity:
                                    bonus_score += 0.09
                                elif "업종:" in entity:
                                    bonus_score += 0.06
                                logger.info(f"[check_business_relevance] 중간 유사도 {similarity:.3f}로 절반 가산점 부여")
                            elif similarity > 0.4:
                                # 낮은 유사도에도 소폭 가산점 부여 (1/4)
                                if "이름:" in entity:
                                    bonus_score += 0.06
                                elif "회사:" in entity:
                                    bonus_score += 0.05
                                elif "CEO:" in entity:
                                    bonus_score += 0.05
                                elif "직책:" in entity:
                                    bonus_score += 0.04
                                elif "업종:" in entity:
                                    bonus_score += 0.03
                                logger.info(f"[check_business_relevance] 낮은 유사도 {similarity:.3f}로 소폭 가산점 부여")
            
            # 명함 데이터 품질 보너스 (추가 가산점)
            data_quality_bonus = 0.0
            if target_name and target_company and target_position:
                data_quality_bonus += 0.05  # 핵심 정보 완성도 보너스
            if target_ceo_name:
                data_quality_bonus += 0.03  # CEO 정보 추가 보너스
            if my_name and my_company:
                data_quality_bonus += 0.03  # 내 정보 완성도 보너스
            
            if data_quality_bonus > 0:
                bonus_score += data_quality_bonus
                logger.info(f"[check_business_relevance] 명함 데이터 품질 보너스: {data_quality_bonus:.3f}")
                
        except Exception as e:
            logger.warning(f"[check_business_relevance] 임베딩 기반 가산점 계산 실패: {e}")
            # 임베딩 실패 시 기본 가산점 로직으로 폴백
            bonus_score = 0.1  # 기본 가산점
        
        # 최종 유사도 = 기본 유사도 + 가산점 (최대 1.0)
        final_similarity = min(1.0, base_similarity + bonus_score)
        
        logger.info(f"[check_business_relevance] 기본 유사도: {base_similarity:.3f}, 가산점: {bonus_score:.3f}, 최종 유사도: {final_similarity:.3f}, 임계값: {relevance_threshold}")
        
        return final_similarity >= relevance_threshold, final_similarity
        
    except Exception as e:
        logger.error(f"[check_business_relevance] 임베딩 검사 실패: {e}")
        return True, 0.0  # 에러 시 기본적으로 허용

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
    
    print(f"🔍 중복제거 시작: 총 {len(articles)}개 기사, max_items={max_items}, threshold={similarity_threshold}")
    
    capped = articles[:max_items]
    texts = [build_article_text_for_embedding(a) for a in capped]
    
    # 텍스트 디버깅
    for i, text in enumerate(texts):
        print(f"  기사 {i}: 텍스트 길이={len(text)}, 미리보기={text[:100]}...")
    
    embeds = await _embed_texts(texts)
    print(f"📊 임베딩 생성 완료: {len(embeds)}개")

    kept_indices: List[int] = []
    for idx, emb in enumerate(embeds):
        print(f"🔍 기사 {idx} 처리 중...")
        
        # 첫 번째 기사는 무조건 보존
        if idx == 0:
            print(f"    ✅ 첫 번째 기사이므로 무조건 보존")
            kept_indices.append(idx)
            continue
        
        is_duplicate = False
        
        for kept_idx in kept_indices:
            sim = _cosine_similarity(emb, embeds[kept_idx])
            print(f"    vs 기사 {kept_idx}: 유사도={sim:.3f}")
            if sim >= similarity_threshold:
                print(f"    ❌ 중복으로 판단 (유사도 {sim:.3f} >= {similarity_threshold})")
                is_duplicate = True
                break
        
        if not is_duplicate:
            print(f"    ✅ 보존 (중복 아님)")
            kept_indices.append(idx)
        else:
            print(f"    ❌ 제거 (중복)")

    print(f"📊 중복제거 결과: {len(kept_indices)}개 보존됨")
    
    # 순서 유지하며 보존된 기사만 반환 + max_items 이후 항목은 그대로 시도(보수적)
    deduped = [capped[i] for i in kept_indices]
    if len(articles) > max_items:
        deduped.extend(articles[max_items:])
        print(f"📊 max_items 이후 {len(articles) - max_items}개 추가: 총 {len(deduped)}개")
    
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





def generate_news_queries_from_meta(
    *,
    company_name: str,
    my_company: str,
    my_position: str,
    my_industry: str,
    target_name: str,
    target_position: str,
    target_industry: str,
    target_ceo_name: Optional[str] = None,
    prompt_type: Optional[int] = None,
    intent_keywords: Optional[List[str]] = None,
    max_queries: int = 6
) -> List[str]:
    """메타(입력 파라미터) 기반 뉴스 검색어 생성.

    - 회사명+직책/업종/의도키워드/프롬프트타입 힌트를 조합
    - UI에서 입력된 메타를 직접 반영
    - 대표이름이 있으면 검색어에 포함하여 정확도 향상
    - prompt_type: 1 (기업이슈 분석)일 때는 대표이름과 회사명만 사용
    """
    queries: List[str] = []
    
    # prompt_type: 1 (기업이슈 분석)일 때는 대표이름과 회사명만 사용
    # "회사명 뉴스", "회사명 최신" 같은 일반 키워드는 사용하지 않음
    if prompt_type == 1:
        queries = []
        
        # 대표이름이 있으면 검색어에 포함 (기업이슈 분석 정확도 향상)
        if target_ceo_name and target_ceo_name.strip():
            ceo_name = target_ceo_name.strip()
            queries.extend([
                f"{company_name} {ceo_name}",
                f"{ceo_name} {company_name}",
                f"{company_name} 대표 {ceo_name}",
                f"{ceo_name} 대표이사 {company_name}"
            ])
        else:
            # 대표이름이 없는 경우에만 회사명 단독 사용
            queries = [company_name]
        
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
    
    # 다른 프롬프트 타입들은 기존 로직 사용 (뉴스, 최신 등 일반 키워드 포함)
    base = [
        company_name,
        f"{company_name} 뉴스",
        f"{company_name} 최신",
    ]
    queries.extend(base)

    # 대표이름이 있으면 검색어에 포함 (기업이슈 분석 정확도 향상)
    if target_ceo_name and target_ceo_name.strip():
        ceo_name = target_ceo_name.strip()
        queries.extend([
            f"{company_name} {ceo_name}",
            f"{ceo_name} {company_name}",
            f"{company_name} 대표 {ceo_name}",
            f"{ceo_name} 대표이사 {company_name}"
        ])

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
    "presence_penalty": 0,
    "frequency_penalty": 0
}

# 고품질 응답을 위한 설정
QUALITY_RESPONSE_CONFIG = {
    "model": OPENAI_MODEL,   # settings에서 가져온 모델 사용
    "temperature": 0.3,      # 창의성과 정확성 균형
    "max_tokens": 600,       # 적절한 토큰 제한으로 빠른 응답
    "presence_penalty": 0,
    "frequency_penalty": 0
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
    target_industry: str,
    target_ceo_name: Optional[str] = None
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
        target_ceo_name=target_ceo_name
    )
    
    if cached_response:
        total_time = time.time() - total_start_time
        logger.info(f"캐시된 응답 반환: {target_company} 기업 이슈 (총 소요시간: {total_time:.2f}초)")
        
        # 캐시 히트 정보 추가
        if isinstance(cached_response, dict):
            if "performance_metrics" not in cached_response:
                cached_response["performance_metrics"] = {}
            cached_response["performance_metrics"]["cache_hit"] = True
            cached_response["performance_metrics"]["cache_response_time"] = f"{total_time:.2f}초"
        
        return cached_response

    """기업 이슈 요약 생성 (성능 개선 버전)
    
    구조:
    1. RSS로 상대 기업명 검색하여 최근 뉴스 3개 수집 (대표이름 포함 검색어로 정확도 향상)
    2. 병렬 처리로 개별 기사 요약 생성 (속도 향상)
    3. 배치 요청으로 통합 요약 생성 (API 호출 최소화)
    """
    
    
            # 1단계: RSS/전략 뉴스 수집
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

            # RSS/전략 뉴스 수집 (대표이름 포함 검색어로 정확도 향상)
            real_news: List[dict] = []
            strategic_news = await get_company_strategic_news(
                target_company,
                max_articles=8,
                my_company=my_company,
                my_position=my_position,
                my_industry=my_industry,
                target_name=target_name,
                target_position=target_position,
                target_industry=target_industry,
                target_ceo_name=target_ceo_name,
                prompt_type=1,
                intent_keywords=pre_intent_keywords,
                user_message=None,
                rss_query_limit=6,
                newsapi_keyword_limit=6
            )
            if strategic_news:
                for a in strategic_news:
                    a.setdefault('origin', 'external')
                real_news.extend(strategic_news)
                logger.info(f"[get_company_issues] RSS 기반 뉴스 수집: {len(strategic_news)}건 (대표이름 포함 검색어 사용)")
    except Exception as e:
        logger.info(f"[get_company_issues] 뉴스 수집 실패: {e}")
        real_news = []
    
    # 2단계: 수집된 RSS 뉴스 그대로 사용
    
    if real_news:
        # 의도 키워드 기반 리랭크/필터링(중복 제거 이후)
        try:
            intent_keywords = extract_intent_keywords(
                my_company=my_company,
                my_position=my_position,
                my_industry=my_industry,
                target_company=target_company,
                target_position=target_position,
                target_industry=target_industry,
                prompt_type=1,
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
        # 최종 최소 1개까지 허용(3개가 없으면 2개, 2개도 없으면 1개라도 반환)
        top = [a for _, a in scored[:3]]
        if len(top) < 2 and len(scored) >= 2:
            top = [scored[0][1], scored[1][1]]
        elif len(top) < 1 and len(scored) >= 1:
            top = [scored[0][1]]
        real_news = top
        # 실제 뉴스가 충분히 수집된 경우
        source_type = "rss"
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
        # 뉴스 컨텍스트 구성 (실제 GPT API에 전달되는 내용과 동일)
        news_context = ""
        for i, article in enumerate(detailed_issues):
            news_context += f"{i+1}. {article.get('title', '')}: {article.get('summary', '')[:100]}...\n"
        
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
                "raw_response": f"RSS에서 수집된 실제 뉴스: {len(real_news)}개 (소스: {source_type})"
            },
            "prompt_info": {
                "system_prompt": "뉴스 분석 전문가. 실제 내용만 바탕으로 분석. JSON 형식으로만 응답.",
                "user_prompt": f"{target_company} 뉴스 분석:\n{news_context}\n\nJSON 형식으로만 응답:\n{{\n    \"summary\": \"전체 요약 (80자 이내)\",\n    \"integrated_summary\": \"3개 이슈 통합 요약 (200자 이내)\",\n    \"market_trends\": [\"트렌드1\", \"트렌드2\", \"트렌드3\"],\n    \"recommended_actions\": [\"액션1\", \"액션2\", \"액션3\"]\n}}"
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
            target_ceo_name=target_ceo_name
        )
        
        # 총 소요시간 계산 및 로그 기록
        total_time = time.time() - total_start_time
        logger.info(f"[get_company_issues] 완료: {target_company} (총 소요시간: {total_time:.2f}초)")
        _log_system_resources("get_company_issues")
        
        return response_data
        
    # 3단계: RSS도 비어있는 경우 처리
    total_time = time.time() - total_start_time
    logger.warning(f"RSS로 해당 기업 최신 뉴스를 찾지 못했습니다 (총 소요시간: {total_time:.2f}초)")
    return {
        "summary": f"{target_company} 관련 최신 뉴스를 찾지 못했습니다",
        "issues": [],
        "integrated_summary": "RSS에서 최근 뉴스를 찾지 못했습니다. 검색어를 조정해 시도해 주세요.",
        "market_trends": [],
        "recommended_actions": [],
        "performance_metrics": {
            "error": "rss_empty",
            "total_time_seconds": total_time,
            "raw_response": "RSS 결과 없음"
        },
        "prompt_info": {
            "system_prompt": "뉴스 분석 전문가. 실제 내용만 바탕으로 분석. JSON 형식으로만 응답.",
            "user_prompt": f"{target_company} 뉴스 분석:\n\nRSS에서 최근 뉴스를 찾지 못했습니다. 검색어를 조정해 시도해 주세요.\n\nJSON 형식으로만 응답:\n{{\n    \"summary\": \"전체 요약 (80자 이내)\",\n    \"integrated_summary\": \"3개 이슈 통합 요약 (200자 이내)\",\n    \"market_trends\": [\"트렌드1\", \"트렌드2\", \"트렌드3\"],\n    \"recommended_actions\": [\"액션1\", \"액션2\", \"액션3\"]\n}}"
        }
    }

# ---- 챗봇 기능 (성능 개선 버전) ----

async def get_free_mode_cached_answer(
    my_name: str,
    my_company: str,
    my_position: str,
    my_industry: str,
    target_name: str,
    target_company: str,
    target_position: str,
    target_industry: str,
    target_ceo_name: str = "",
    user_message: str = ""
) -> Dict[str, Any]:
    """자유채팅 모드에서 사용자의 자유로운 질문에 답변하는 함수"""
    logger.info(f"API: /chatbot/free, Free mode chat")
    _log_system_resources("get_free_mode_cached_answer")
    
    # 전체 시작 시간 기록
    total_start_time = time.time()
    
    # 캐시 확인
    cache_params = {
        "my_name": my_name,
        "my_company": my_company,
        "my_position": my_position,
        "my_industry": my_industry,
        "target_name": target_name,
        "target_company": target_company,
        "target_position": target_position,
        "target_industry": target_industry,
        "user_message": user_message.strip()
    }
    
    cached_response = response_cache.get("get_free_mode_cached_answer", **cache_params)
    
    if cached_response:
        total_time = time.time() - total_start_time
        logger.info(f"Cache hit: free mode chat")
        
        # 캐시 히트 정보 추가
        if isinstance(cached_response, dict):
            if "performance_metrics" not in cached_response:
                cached_response["performance_metrics"] = {}
            cached_response["performance_metrics"]["cache_hit"] = True
            cached_response["performance_metrics"]["cache_response_time"] = f"{total_time:.2f}초"
        
        return cached_response
    
    # 비즈니스 관련성 검사 (포괄적 가산점 로직)
    company_context = f"{my_company} {my_position} {my_industry} {target_company} {target_position} {target_industry}"
    is_relevant, similarity_score = await check_business_relevance(
        user_message, 
        company_context, 
        my_name, 
        my_company, 
        my_position, 
        my_industry, 
        target_name, 
        target_company, 
        target_position, 
        target_industry, 
        target_ceo_name,
        relevance_threshold=0.5  # 임계값을 0.5로 설정
    )
    
    if not is_relevant:
        logger.info(f"[get_free_mode_cached_answer] 관련성 부족: 유사도 {similarity_score:.3f}")
        return {
            "answer": "죄송합니다. 질문이 비즈니스 맥락과 관련이 없어 답변을 제공할 수 없습니다. 비즈니스, 전략, 협력, 시장 등과 관련된 질문을 해주세요.",
            "performance_metrics": {
                "relevance_check": "failed",
                "similarity_score": similarity_score,
                "total_time_seconds": time.time() - total_start_time,
                "raw_response": "관련성 부족으로 차단"
            }
        }
    
    logger.info(f"[get_free_mode_cached_answer] 관련성 확인됨: 유사도 {similarity_score:.3f}")
    
    # news_store.json에서 관련 뉴스 검색
    relevant_news = []
    try:
        # 회사명 기반으로 관련 뉴스 검색
        search_companies = [target_company, my_company]
        for company in search_companies:
            if company and company.strip():
                company_news = load_cached_news(company.strip(), max_items=5)
                relevant_news.extend(company_news)
        
        # 중복 제거
        seen_urls = set()
        unique_news = []
        for news in relevant_news:
            url = news.get('link', '')
            if url and url not in seen_urls:
                seen_urls.add(url)
                unique_news.append(news)
        
        relevant_news = unique_news[:8]  # 최대 8개 기사
        logger.info(f"[get_free_mode_cached_answer] 관련 뉴스 {len(relevant_news)}개 검색됨")
        
    except Exception as e:
        logger.warning(f"[get_free_mode_cached_answer] 뉴스 검색 실패: {e}")
        relevant_news = []
    
    try:
        # OpenAI 클라이언트 생성
        client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        
        # 뉴스 컨텍스트 구성
        news_context = ""
        if relevant_news:
            news_items = []
            for i, news in enumerate(relevant_news[:5]):  # 상위 5개 기사만 사용
                title = news.get('title', '')[:100]
                summary = news.get('summary', '')[:150]
                news_items.append(f"{i+1}. {title}\n   {summary}")
            
            news_context = f"\n[관련 뉴스 정보]\n" + "\n\n".join(news_items)
            logger.info(f"[get_free_mode_cached_answer] 뉴스 컨텍스트 구성 완료: {len(news_items)}개 기사")
        
        # 자유채팅용 프롬프트 구성 (뉴스 컨텍스트 포함)
        system_prompt = f"""당신은 비즈니스 전략 분석 전문가입니다. 
사용자의 질문에 대해 명함 정보와 제공된 뉴스 정보를 바탕으로 전문적이고 실용적인 답변을 제공하세요.

[명함 정보]
- 내 정보: {my_name} ({my_company}, {my_position}, {my_industry})
- 상대방 정보: {target_name} ({target_company}, {target_position}, {target_industry})

{news_context}

**중요**: 뉴스 정보가 제공된 경우, 해당 정보를 우선적으로 활용하여 구체적이고 정확한 답변을 제공하세요.
답변은 한국어로 작성하고, 구체적이고 실행 가능한 조언을 제공하세요."""

        user_prompt = f"사용자 질문: {user_message}"

        # GPT 응답 생성
        response = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            max_tokens=1000,
            temperature=0.7
        )

        answer = response.choices[0].message.content.strip()
        
        # 응답 구성
        result = {
            "answer": answer,
            "performance_metrics": {
                "relevance_check": "passed",
                "similarity_score": similarity_score,
                "news_articles_used": len(relevant_news),
                "total_time_seconds": time.time() - total_start_time,
                "raw_response": answer
            }
        }
        
        # 캐시에 저장
        response_cache.set("get_free_mode_cached_answer", result, **cache_params)
        
        return result
        
    except Exception as e:
        logger.error(f"자유채팅 응답 생성 실패: {e}")
        return {
            "answer": f"죄송합니다. 응답 생성 중 오류가 발생했습니다: {str(e)}",
            "performance_metrics": {
                "relevance_check": "error",
                "similarity_score": similarity_score if 'similarity_score' in locals() else None,
                "news_articles_used": len(relevant_news) if 'relevant_news' in locals() else 0,
                "error": str(e),
                "total_time_seconds": time.time() - total_start_time,
                "raw_response": "오류 발생"
            }
        }

@retry_on_invalid_json(max_retries=3)
async def get_chatbot_response(
    prompt_type: int,
    my_name: str,
    my_company: str,
    my_position: str,
    my_industry: str,
    target_name: str,
    target_position: str,
    target_industry: str,
    target_company: str ,
    target_ceo_name: Optional[str] = None,
    user_message: Optional[str] = None,
    allow_external: Optional[bool] = None
) -> Dict[str, Any]:
    
    # Chatbot: Generate type-specific responses within 10 seconds using lightweight collection/context
    logger.info(f"API: /chatbot/templated, Prompt type: {prompt_type}, Model: {PROMPT_TYPE_PROFILES.get(prompt_type, {}).get('model', 'default')}")
    _log_system_resources("get_chatbot_response")
    
    # 전체 시작 시간 기록
    total_start_time = time.time()
    
    # 캐시 확인 (prompt_type: 4는 회사명만으로 캐시)
    if prompt_type == 4:
        # Financial analysis: Cache by company name only
        cache_params = {
            "prompt_type": prompt_type,
            "target_company": target_company
        }
    else:
        # Other prompt types: Cache by all parameters
        cache_params = {
            "prompt_type": prompt_type,
            "my_name": my_name,
            "my_company": my_company,
            "my_position": my_position,
            "my_industry": my_industry,
            "target_name": target_name,
            "target_company": target_company,
            "target_position": target_position,
            "target_industry": target_industry,
            "user_message": (user_message or "").strip(),
            "allow_external": allow_external
        }
    
    cached_response = response_cache.get("get_chatbot_response", **cache_params)
    
    if cached_response:
        total_time = time.time() - total_start_time
        logger.info(f"Cache hit: prompt type {prompt_type}")
        
        # 캐시 히트 정보 추가
        if isinstance(cached_response, dict):
            if "performance_metrics" not in cached_response:
                cached_response["performance_metrics"] = {}
            cached_response["performance_metrics"]["cache_hit"] = True
            cached_response["performance_metrics"]["cache_response_time"] = f"{total_time:.2f}초"
        
        return cached_response

    """챗봇 응답 생성 - 뉴스 API 기반 최신 정보 활용 (성능 개선)
    - 무분별한 호출 방지: 서버에서 관련성 임베딩 게이트(옵션)
    """
    
            # 1단계: 프롬프트 타입별 RSS 수집 결정
    strategic_news: List[dict] = []
    news_collection_time = 0
    intent_query_hint = ''
    
    # Skip RSS collection for prompt_type: 4 (financial analysis)
    if prompt_type == 4:
        pass
    else:
        try:
            start_time = time.time()
            # Use cached news first
            cached_first = load_cached_news(target_company, max_items=3)
            if cached_first:
                for a in cached_first:
                    strategic_news.append(a)
        except Exception as e:
            strategic_news = []
            news_collection_time = 0
            logger.error(f"RSS news collection failed: {e}")
    
    # 2단계: 프롬프트 타입별 뉴스 컨텍스트 구성
    news_context = ""
    
    if prompt_type == 4:
        # Financial analysis: Use GPT internal knowledge only without RSS collection
        news_context = ""
    elif strategic_news:
        # 다른 프롬프트 타입: 기존 RSS 뉴스 컨텍스트 구성
        try:
            # JSONL 라우트에서 왔다면 summary 포함된 컨텍스트를 간결 예산으로 구성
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
            news_context += f"\n[Intent-based keywords] {intent_query_hint}"
    else:
        # No RSS news available
        news_context = "\n[Note] Unable to collect strategic news, using general industry knowledge for response."
        if intent_query_hint:
            news_context += f"\n[Intent-based keywords] {intent_query_hint}"
    
    # 3단계: 프롬프트 타입별 상세 프롬프트 정의 (속도 최적화 버전)
    prompt_templates = {
        1: {
            "title": "인간관계 구축 전략",
            "system_prompt": """비즈니스 관계 구축 전문가입니다. 한국어로만 답변합니다. 설명/코드펜스 없이 순수 JSON만 반환하세요. 증거(뉴스/컨텍스트)가 부족하면 불확실성을 명시하세요. key_points와 recommendations는 각각 정확히 3개 항목을 제공합니다.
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
            "system_prompt": """B2B 거래 전략 전문가입니다. 한국어로만 답변합니다. 설명/코드펜스 없이 순수 JSON만 반환하세요. 증거(뉴스/컨텍스트)가 부족하면 불확실성을 명시하세요. key_points와 recommendations는 각각 정확히 3개 항목을 제공합니다.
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
            "system_prompt": """기업 전략 분석 전문가입니다. 한국어로만 답변합니다. 설명/코드펜스 없이 순수 JSON만 반환하세요. 증거(뉴스/컨텍스트)가 부족하면 불확실성을 명시하세요. key_points와 recommendations는 각각 정확히 3개 항목을 제공합니다.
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
        },
        
        4: {
            "title": "재무 분석 및 전망",
            "system_prompt": """당신은 재무 분석 전문가입니다. 한국어로만 답변하세요.

**재무 분석 보고서 작성 지침:**

1. **회사 개요**: 회사명, 업종, 주요 사업 영역, 대표자 정보
2. **재무 현황 분석**: 
   - 최근 3년간 매출액, 영업이익, 당기순이익 동향
   - 성장률 및 수익성 지표 분석
   - 재무 건전성 평가
3. **경영진 분석**: 대표자의 경영 방향성과 재무 성과 간의 연관성
4. **시장 환경 분석**: 업계 동향, 경쟁사 현황, 시장 포지션
5. **향후 전망**: 
   - 1-2년 전망 (기본/낙관적/보수적 시나리오)
   - 주요 성장 동력 및 리스크 요인
6. **투자자 관점 제언**: 투자 가치, 리스크 관리 방안, 성장 전략

**중요사항:**
- 구체적인 수치와 근거를 포함하여 분석
- 객관적이고 전문적인 톤으로 작성
- 한국어로 자연스럽게 서술
- **대기업의 경우, 공개된 재무 정보를 최대한 활용하여 구체적인 분석 제공 (가능한 범위에서)**
- 대표자 정보가 제공된 경우, 이를 재무 분석에 연계하여 설명

**분석 우선순위:**
1. **대기업**: 공개된 재무 정보를 바탕으로 구체적인 수치 포함 (가능한 범위에서)
2. **중견기업**: 가능한 범위에서 구체적 정보 제공
3. **소규모/비상장기업**: 일반적인 업계 정보와 추정치로 분석

**절대 금지사항:**
- 임의의 추정치나 가상의 데이터를 생성하지 마세요
- 실제 재무 데이터가 없는 경우 "구체적인 재무 데이터가 부족합니다"라고 명시
- 정보가 부족한 경우에는 "정보 부족"이라고 명시할 수 있습니다 (대기업도 예외 없음)
- **절대로 추측하거나 가상의 수치를 만들어내지 마세요**
- **GPT가 확실히 알고 있는 정보만 사용하세요**
- **모르는 정보는 "정보 부족" 또는 "확실한 데이터가 없음"이라고 명시하세요**""",
            "user_prompt_template": """{target_company}의 재무 분석 및 향후 전망을 분석해주세요.

**분석 대상 기업 정보:**
- 회사명: {target_company}
- 대표자: {target_ceo_name}
- 분석 기간: 최근 3년간

**중요:** 
{target_ceo_name} 대표가 이끄는 {target_company}의 재무 성과를 분석해주세요.

**특별 지시사항:**
- **{target_company}에 대해 GPT가 알고 있는 공개 재무 정보를 최대한 활용하여 분석하세요**
- 매출액, 영업이익, 당기순이익 등의 구체적인 수치가 있다면 반드시 포함하세요
- 업계 평균과의 비교, 성장률 분석, 시장 점유율 등도 포함하세요
- **정보가 실제로 부족한 경우에는 "정보 부족"이라고 명시할 수 있습니다**

**분석 요구사항:**
1. 회사 개요 및 주요 사업 영역
2. 최근 3년간 재무 성과 (구체적 수치 포함)
3. 업계 내 경쟁력 및 시장 포지션
4. 향후 1-2년 전망 (기본/낙관적/보수적 시나리오)
5. 투자자 관점에서의 제언

**절대 금지사항:**
- **추측하거나 가상의 수치를 만들어내지 마세요**
- **GPT가 확실히 알고 있는 정보만 사용하세요**
- **모르는 정보는 "정보 부족" 또는 "확실한 데이터가 없음"이라고 명시하세요**
- **임의의 성장률이나 예측 수치를 생성하지 마세요**

위 회사의 재무 현황, 시장 환경, 향후 전망을 종합적으로 분석하여 재무 분석 보고서 형태로 작성해주세요. 구체적인 수치와 근거를 포함하여 전문적이고 객관적인 분석을 제공해주세요."""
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
            logger.error(f"Invalid prompt type: {prompt_type}")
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
        target_ceo_name=target_ceo_name or "정보 없음",
        news_context=news_context,
        user_prompt=user_prompt if prompt_type is None else ""
    )
    
    prompt_info = {
        "title": template["title"],
        "system_prompt": template["system_prompt"],
        "user_prompt": user_prompt
    }
    
    # 디버깅: prompt_type 4일 때 CEO 정보 로깅
    if prompt_type == 4:
        logger.info(f"Financial Analysis Prompt - Company: {target_company}, CEO: {target_ceo_name}")
        logger.info(f"User Prompt: {user_prompt}")
    
    try:
        # Step 5: GPT call with optimized settings
        
        # Model selection by prompt type
        model_config = FAST_RESPONSE_CONFIG.copy()
        if prompt_type and prompt_type in PROMPT_TYPE_PROFILES:
            profile = PROMPT_TYPE_PROFILES[prompt_type]
            if "model" in profile:
                model_config["model"] = profile["model"]
            # Apply max_tokens for type 4 (financial analysis)
            if prompt_type == 4 and "max_tokens" in profile:
                model_config["max_tokens"] = profile["max_tokens"]
        
        client = _get_openai_client()
        start_time = time.time()
        
        try:
            response = await client.chat.completions.create(
                messages=[
                    {"role": "system", "content": prompt_info["system_prompt"]},
                    {"role": "user", "content": prompt_info["user_prompt"]}
                ],
                **model_config  # 프롬프트 타입별 최적화된 설정 사용
            )
        except Exception as api_error:
            logger.error(f"OpenAI API call failed: prompt_type {prompt_type}, Error: {api_error}")
            raise api_error
        
        response_time = time.time() - start_time
        content = response.choices[0].message.content.strip()
        
        # 6단계: JSON 파싱 및 응답 구성 (강화된 파싱)
        try:
            # GPT 응답에서 JSON 추출 시도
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
                "news_collection": "캐시 전용",
                "response_time": "일관된 응답 시간"
            }
            parsed_data["raw_response"] = content
            parsed_data["prompt_info"] = prompt_info  # 프롬프트 정보 추가
            
            # prompt_type: 4 (재무 분석)의 경우 raw GPT 응답도 포함
            if prompt_type == 4:
                parsed_data["raw_gpt_response"] = content
            
            # 응답을 캐시에 저장 (prompt_type: 4는 회사명만으로 캐시)
            if prompt_type == 4:
                # Financial analysis: Cache by company name only
                cache_params = {
                    "prompt_type": prompt_type,
                    "target_company": target_company
                }
            else:
                # Other prompt types: Cache by all parameters
                cache_params = {
                    "prompt_type": prompt_type,
                    "my_name": my_name,
                    "my_company": my_company,
                    "my_position": my_position,
                    "my_industry": my_industry,
                    "target_name": target_name,
                    "target_company": target_company,
                    "target_position": target_position,
                    "target_industry": target_industry,
                    "user_message": (user_message or "").strip(),
                    "allow_external": allow_external
                }
            
            response_cache.set("get_chatbot_response", parsed_data, **cache_params)
            
            # Calculate total time and log
            total_time = time.time() - total_start_time
            logger.info(f"Total time: {total_time:.2f}s")
            _log_system_resources("get_chatbot_response")
            
            return parsed_data
            
        except json.JSONDecodeError as json_error:
            total_time = time.time() - total_start_time
            logger.error(f"JSON parsing failed: prompt_type {prompt_type}, Error: {json_error}, Response: {content[:200]}...")
            
            # Total time 로그 추가
            logger.info(f"Total time: {total_time:.2f}s")
            
            # prompt_type: 4 (재무 분석) 또는 자유채팅의 경우 안전한 폴백 응답
            if prompt_type == 4:  # 재무 분석: raw 응답 반환
                fallback_response = {
                    "answer": "GPT 응답을 JSON으로 파싱할 수 없습니다.",
                    "key_points": ["임시 폴백 응답", "JSON 파싱 실패"],
                    "recommendations": ["질문을 더 구체화해 주세요", "키워드를 2개 이상 포함해 주세요"],
                    "performance_metrics": {
                        "error": "JSON 파싱 실패",
                        "response_generation_time": f"{response_time:.2f}초",
                        "total_time_seconds": total_time
                    },
                    "raw_response": content,
                    "raw_gpt_response": content,  # 재무 분석용 raw 응답
                    "prompt_info": prompt_info  # 프롬프트 정보 추가
                }
                
                # JSON 파싱 실패 시에도 캐시에 저장 (prompt_type: 4)
                cache_params = {
                    "prompt_type": prompt_type,
                    "target_company": target_company
                }
                response_cache.set("get_chatbot_response", fallback_response, **cache_params)
                
                return fallback_response
            elif prompt_type is None:  # 자유채팅
                return {
                    "answer": f"내부 문서에서 찾은 정보를 바탕으로 답변드립니다: {content[:300]}...",
                    "key_points": ["내부 문서 기반 답변", "추가 확인 필요"],
                    "recommendations": ["추가 정보가 필요하시면 구체적으로 질문해주세요", "관련 키워드를 더 제공해 주세요"],
                    "performance_metrics": {
                        "note": "JSON 파싱 실패로 원문 응답",
                        "response_generation_time": f"{response_time:.2f}초",
                        "total_time_seconds": total_time
                    },
                    "raw_response": content,
                    "prompt_info": prompt_info  # 프롬프트 정보 추가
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
                    "raw_response": content,
                    "prompt_info": prompt_info  # 프롬프트 정보 추가
                }
            
    except Exception as e:
        total_time = time.time() - total_start_time
        logger.error(f"Chatbot response generation failed: prompt_type {prompt_type}, Error: {e}, Total time: {total_time:.2f}s")
        
        # prompt_info 구성 (예외 발생 시에도 프롬프트 정보 제공)
        fallback_prompt_info = {
            "system_prompt": "프롬프트 구성 실패",
            "user_prompt": f"프롬프트 타입: {prompt_type}, 오류: {e}"
        }
        
        return {
            "answer": f"API 호출 실패: {e}",
            "key_points": ["임시 폴백 응답", "API 호출 실패"],
            "recommendations": ["환경변수 OPENAI_API_KEY를 확인하세요", "잠시 후 다시 시도해 주세요"],
            "performance_metrics": {
                "error": str(e),
                "total_time_seconds": total_time
            },
            "raw_response": None,
            "prompt_info": fallback_prompt_info  # 프롬프트 정보 추가
        }

# ---- 날짜 처리 유틸리티 ----

def normalize_published_date(date_string: str) -> str:
    """
    다양한 형식의 날짜 문자열을 한국식 형식으로 정규화합니다.
    """
    try:
        # ISO 형식 (2023-12-25T10:30:00Z)
        if 'T' in date_string and ('Z' in date_string or '+' in date_string):
            from dateutil import parser
            parsed_date = parser.parse(date_string)
            return parsed_date.strftime("%Y년 %m월 %d일 %H시 %M분")
        
        # 일반적인 날짜 형식들
        date_patterns = [
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y-%m-%d",
            "%Y/%m/%d %H:%M:%S",
            "%Y/%m/%d %H:%M",
            "%Y/%m/%d",
            "%d/%m/%Y %H:%M:%S",
            "%d/%m/%Y %H:%M",
            "%d/%m/%Y"
        ]
        
        for pattern in date_patterns:
            try:
                from datetime import datetime
                parsed_date = datetime.strptime(date_string, pattern)
                return parsed_date.strftime("%Y년 %m월 %d일 %H시 %M분")
            except ValueError:
                continue
        
        # 파싱 실패 시 원본 반환
        return date_string
        
    except Exception:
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
    3: ['전략', '투자', '성장', '신사업', '포지셔닝', '시장', '파트너십', 'ai', '기술', '확장'],
    4: ['재무', 'IR', '실적', '매출', '영업이익', '순이익', '전망', '가이던스']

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

def _build_company_alias_text(company_name: str) -> str:
    """회사명에 대한 간단한 별칭 모음 문자열을 생성한다."""
    try:
        name = (company_name or '').strip()
        if not name:
            return ''
        aliases: set[str] = set()
        aliases.add(name)
        aliases.add(name.replace(' ', ''))
        aliases.add(name.lower())
        # 자주 쓰는 변형 예시: SK하이닉스
        if '하이닉스' in name:
            aliases.update({'하이닉스', '에스케이하이닉스', 'sk hynix', 'skhynix'})
        if name.startswith('SK') or ' SK' in name or 'SK ' in name:
            aliases.add(name.replace('SK', '에스케이'))
        return ' '.join(sorted(aliases))
    except Exception:
        return company_name or ''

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

# ---- RSS 비동기 수집 유틸 ----
async def _fetch_rss_entries(url: str) -> list:
    """HTTP 비동기로 RSS를 가져와 파싱(스레드)하여 entries 리스트 반환."""
    try:
        import feedparser  # lazy import
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
            "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8",
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        }
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True, headers=headers) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            content = resp.content
        parsed = await asyncio.to_thread(feedparser.parse, content)
        return getattr(parsed, 'entries', []) or []
    except Exception as e:
        logger.warning(f"_fetch_rss_entries 실패: {e}")
        return []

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
              'published': str,  # 한국식 형식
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

# ---- RSS 뉴스 수집 ----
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
    target_ceo_name: Optional[str] = None,
    prompt_type: Optional[int] = None,
    intent_keywords: Optional[List[str]] = None
):
    """Google News RSS에서 실제 뉴스 기사 수집 (무료) - 점진적 수집

    메타(내/상대 회사, 직책, 업종, 프롬프트 타입, 의도 키워드, 대표이름)를 활용해 검색어를 특화합니다.
    """
    logger.info(f"[get_real_news_from_rss] RSS 피드 실행 시작: {company_name} (최대 {max_articles}개 기사)")
    
    try:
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
                target_ceo_name=target_ceo_name,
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
            entries = await _fetch_rss_entries(rss_url)
            new_articles = entries[:batch_size]
            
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
            unique_articles = await remove_duplicate_news(all_articles, company_name, similarity_threshold)
            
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
    target_ceo_name: Optional[str] = None,
    prompt_type: Optional[int] = None,
    intent_keywords: Optional[List[str]] = None,
    use_embed_query: Optional[bool] = None,
    user_message: Optional[str] = None,
    rss_query_limit: int = 4,
    newsapi_keyword_limit: int = 5
):
    """특정 회사의 전략적 뉴스 수집 (RSS 전용) - 병렬 처리 개선 + 메타 기반 쿼리 지원 + 대표이름 검색어 포함"""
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
                target_ceo_name=target_ceo_name,
                prompt_type=prompt_type,
                intent_keywords=intent_keywords,
                max_queries=8
            )
        except Exception:
            meta_queries = []
        
        all_strategic_articles = []
        
        # RSS만 사용
        
        # 2단계: RSS로 전략적 뉴스 수집 (병렬 처리)
        if not all_strategic_articles:
            logger.info(f"[get_company_strategic_news] RSS 병렬 처리 시작: {company_name} (4개 검색어)")
            try:
                import urllib.parse
                
                # 전략적 검색어로 RSS 검색 (메타/GPT → 기본)

                try:
                    meta_queries = []
                    # 자유채팅의 경우 사용자 입력을 우선 고려하되, 무의미/비관련 텍스트는 제외
                    if user_message and user_message.strip():
                        try:
                            text_norm = re.sub(r"\s+", " ", user_message.strip())
                            use_user_message = True
                            # 무의미 텍스트(짧음/자모/반복) 차단
                            if len(text_norm) < 3 or re.fullmatch(r"[\u3131-\u318E\u314F-\u3163]+", text_norm):
                                use_user_message = False

                        except Exception:
                            use_user_message = False
                        # 회사명 결합한 1차 키워드 후보(조건 통과 시에만 적용)
                        if use_user_message:
                            meta_queries.append(f"{company_name} {text_norm}")
                    # 메타 기반 쿼리도 보조로 추가
                    meta_queries.extend(generate_news_queries_from_meta(
                        company_name=company_name,
                        my_company=my_company,
                        my_position=my_position,
                        my_industry=my_industry,
                        target_name=target_name,
                        target_position=target_position,
                        target_industry=target_industry,
                        target_ceo_name=target_ceo_name,
                        prompt_type=prompt_type,
                        intent_keywords=intent_keywords,
                        max_queries=8
                    ))
                except Exception:
                    meta_queries = []
                # prompt_type: 1 (기업이슈 분석)일 때는 전략적 키워드 제외
                if prompt_type == 1:
                    strategic_queries = _unique_ordered(meta_queries or [])
                    logger.info(f"[get_company_strategic_news] 기업이슈 분석 모드: 전략적 키워드 제외, 메타 쿼리만 사용")
                else:
                    # 메타/기본 키워드만 사용
                    strategic_queries = _unique_ordered((meta_queries or []) + [
                        f"{company_name} 전략",
                        f"{company_name} 투자",
                        f"{company_name} AI",
                        f"{company_name} 신규사업"
                    ])
                
                logger.info(f"[get_company_strategic_news] 검색어 생성 완료: {len(strategic_queries)}개")
                for i, query in enumerate(strategic_queries):
                    logger.info(f"  검색어 {i+1}: {query}")
                
                async def collect_rss_news(query: str):
                    """개별 검색어별 RSS 뉴스 수집 (날짜 필드 탐지 포함)"""
                    try:
                        rss_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(query)}&hl=ko&gl=KR&ceid=KR:ko"
                        logger.info(f"[collect_rss_news] RSS URL 요청: {rss_url}")
                        entries = await _fetch_rss_entries(rss_url)
                        logger.info(f"[collect_rss_news] RSS 응답: {len(entries)}개 항목")
                        articles = entries[:3]
                        logger.info(f"RSS 검색어 '{query}' 뉴스 수집: {len(articles)}개")
                        
                        # 각 기사의 기본 정보 로깅
                        for i, article in enumerate(articles):
                            title = getattr(article, 'title', 'N/A') or 'N/A'
                            url = getattr(article, 'link', 'N/A') or 'N/A'
                            published = getattr(article, 'published', 'N/A') or 'N/A'
                            logger.info(f"  기사 {i+1}: 제목='{title[:50]}...', URL={url[:50]}..., 발행일={published}")
                        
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
                
                # 실제 사용할 쿼리들 로깅
                for i, query in enumerate(limited_queries):
                    logger.info(f"  실제 사용 쿼리 {i+1}: {query}")
                
                rss_tasks = [collect_rss_news(query) for query in limited_queries]
                rss_results = await asyncio.gather(*rss_tasks, return_exceptions=True)
                
                # 성공한 결과만 필터링
                for i, result in enumerate(rss_results):
                    if isinstance(result, list):
                        logger.info(f"[get_company_strategic_news] 쿼리 {i+1} 결과: {len(result)}개 기사")
                        all_strategic_articles.extend(result)
                    elif isinstance(result, Exception):
                        logger.warning(f"RSS 병렬 처리 중 예외 발생 (쿼리 {i+1}): {result}")
                
                logger.info(f"[get_company_strategic_news] RSS 병렬 처리 완료: {len(all_strategic_articles)}개 기사 수집")
                
                # 수집된 기사들의 상세 정보 로깅
                if all_strategic_articles:
                    logger.info(f"[get_company_strategic_news] 수집된 기사 상세:")
                    for i, article in enumerate(all_strategic_articles):
                        title = getattr(article, 'title', 'N/A') or 'N/A'
                        url = getattr(article, 'link', 'N/A') or 'N/A'
                        published = getattr(article, 'published', 'N/A') or 'N/A'
                        logger.info(f"  수집기사 {i+1}: 제목='{title[:50]}...', URL={url[:50]}..., 발행일={published}")
                else:
                    logger.warning(f"[get_company_strategic_news] RSS에서 기사를 전혀 수집하지 못했습니다!")

                
            except Exception as e:
                logger.warning(f"RSS 병렬 처리 실패: {e}")
        
        # 3단계: 중복 제거 및 필터링
        if all_strategic_articles:
            logger.info(f"[get_company_strategic_news] 중복제거 시작: {len(all_strategic_articles)}개 기사")
            similarity_threshold = float(os.getenv("NEWS_SIMILARITY_THRESHOLD", "0.3"))
            logger.info(f"[get_company_strategic_news] 유사도 임계값: {similarity_threshold}")
            
            # 1차 중복제거 전 기사 정보 로깅
            logger.info(f"[get_company_strategic_news] 1차 중복제거 전 기사들:")
            for i, article in enumerate(all_strategic_articles):
                title = getattr(article, 'title', 'N/A') or 'N/A'
                logger.info(f"  1차전 기사 {i+1}: {title[:50]}...")
            
            unique_articles = await remove_duplicate_news(all_strategic_articles, company_name, similarity_threshold)
            logger.info(f"[get_company_strategic_news] 1차 중복제거 후: {len(unique_articles)}개 기사")
            
            # 1차 중복제거 후 기사 정보 로깅
            if unique_articles:
                logger.info(f"[get_company_strategic_news] 1차 중복제거 후 기사들:")
                for i, article in enumerate(unique_articles):
                    title = getattr(article, 'title', 'N/A') or 'N/A'
                    logger.info(f"  1차후 기사 {i+1}: {title[:50]}...")
            else:
                logger.warning(f"[get_company_strategic_news] 1차 중복제거에서 모든 기사가 제거되었습니다!")
            
            # 임베딩 기반 중복 제거(옵션)
            if USE_EMBED_DEDUP and unique_articles:
                try:
                    logger.info(f"[get_company_strategic_news] 2차 임베딩 중복제거 시작: {len(unique_articles)}개 기사")
                    unique_articles = await remove_duplicate_news_embeddings(unique_articles)
                    logger.info(f"임베딩 기반 중복 제거(전략) 적용 후: {len(unique_articles)}개")
                    
                    # 2차 중복제거 후 기사 정보 로깅
                    if unique_articles:
                        logger.info(f"[get_company_strategic_news] 2차 중복제거 후 기사들:")
                        for i, article in enumerate(unique_articles):
                            title = getattr(article, 'title', 'N/A') or 'N/A'
                            logger.info(f"  2차후 기사 {i+1}: {title[:50]}...")
                    else:
                        logger.warning(f"[get_company_strategic_news] 2차 중복제거에서 모든 기사가 제거되었습니다!")
                        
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
            logger.warning(f"[get_company_strategic_news] RSS에서 기사를 수집하지 못했습니다: {company_name}")
            return []
            
    except Exception as e:
        logger.error(f"전략적 뉴스 수집 중 오류: {e}")
        return []









# ---- 명함 기반 API 엔드포인트들 (메인) ----
# ---- 명함 기반 API 엔드포인트들 (메인) ----
@router.post("/company-issues", summary="기업 이슈 분석", description="명함 인덱스를 통해 상대방 회사의 최신 이슈를 분석하여 미팅 준비용 정보를 제공합니다.", response_model=CompanyIssuesResponse)
async def api_get_company_issues(
    request: CompanyIssuesBizCardRequest,
    user_idx: str = Depends(verify_api_key)
) -> CompanyIssuesResponse:
    """명함 기반 기업 이슈 요약 API"""
    try:
        # 프로덕션 환경에서만 API 호출 허용
        check_production_environment()
        
        # 명함 인덱스 필수값 검증
        if not request.my_biz_card_idx or not request.target_biz_card_idx:
            raise HTTPException(status_code=400, detail="명함 인덱스는 필수값입니다.")
        
        if request.my_biz_card_idx <= 0 or request.target_biz_card_idx <= 0:
            raise HTTPException(status_code=400, detail="유효하지 않은 명함 인덱스입니다.")
        
        # 명함 인덱스로부터 사용자 정보 추출
        my_user_info, target_user_info = convert_biz_card_request_to_user_info(
            request.my_biz_card_idx, 
            request.target_biz_card_idx
        )
        
        # 필수 정보 검증 (이름과 기업명만 필수, 직책과 업종은 선택)
        if not my_user_info or not target_user_info:
            raise HTTPException(status_code=400, detail="명함 정보를 찾을 수 없습니다.")
        
        if not my_user_info.get("my_name") or not my_user_info.get("my_company"):
            raise HTTPException(status_code=400, detail="내 명함 정보가 불완전합니다. 이름과 기업명이 필요합니다.")
        
        if not target_user_info.get("target_name") or not target_user_info.get("target_company"):
            raise HTTPException(status_code=400, detail="상대방 명함 정보가 불완전합니다. 이름과 기업명이 필요합니다.")
        
        # 사용자 ID 로깅 (디버깅용)
        if user_idx == "default_user":
            logger.info("기본 사용자 모드로 기업 이슈 API 호출")
        else:
            logger.info(f"인증된 사용자 모드로 기업 이슈 API 호출: userIdx={user_idx}")
        
        # 직책과 업종이 없는 경우 빈 문자열로 처리
        my_position = my_user_info.get("my_position", "")
        my_industry = my_user_info.get("my_industry", "")
        target_position = target_user_info.get("target_position", "")
        target_industry = target_user_info.get("target_industry", "")
        
        result = await get_company_issues(
            my_user_info["my_name"], my_user_info["my_company"], my_position, my_industry,
            target_user_info["target_name"], target_user_info["target_company"], target_position, target_industry,
            target_ceo_name=target_user_info.get("target_ceo_name")
        )
        
        # DB에 AI 분석 결과 저장
        try:
            # 프롬프트 타입과 내용 구성
            prompt_type = "company_issues_analysis"
            
            # biz_card_info에서 ownerUserIdx 조회
            from db.navi.ai_analytics.crud import get_owner_user_idx_from_biz_card
            owner_user_idx = get_owner_user_idx_from_biz_card(request.my_biz_card_idx)
            
            if owner_user_idx:
                # result에서 프롬프트 정보 추출하여 전체 프롬프트 구성
                if isinstance(result, dict) and "prompt_info" in result:
                    prompt_info = result["prompt_info"]
                    system_prompt = prompt_info.get("system_prompt", "")
                    user_prompt = prompt_info.get("user_prompt", "")
                    prompt_text = f"System: {system_prompt}\n\nUser: {user_prompt}"
                else:
                    # fallback: 기본 프롬프트 정보
                    prompt_text = f"기업 이슈 분석 - 내 회사: {my_user_info['my_company']}, 상대방 회사: {target_user_info['target_company']}"
                
                # 캐시 히트 여부 확인 (result에서 확인)
                is_cache_hit = False
                if isinstance(result, dict) and "performance_metrics" in result:
                    # performance_metrics에 cache_hit 정보가 있으면 사용
                    is_cache_hit = result.get("performance_metrics", {}).get("cache_hit", False)
                
                # DB 저장 (비동기로 실행하여 응답 속도에 영향 없도록)
                import asyncio
                asyncio.create_task(
                    save_ai_analytics_result(
                        prompt_type=prompt_type,
                        prompt_text=prompt_text,
                        user_idx=owner_user_idx,
                        biz_card_idx=request.my_biz_card_idx,
                        is_cache_hit=is_cache_hit
                    )
                )
                logger.info(f"AI 분석 결과 DB 저장 작업 시작: promptType={prompt_type}, userIdx={owner_user_idx}, is_cache_hit={is_cache_hit}")
            else:
                logger.warning(f"ownerUserIdx를 찾을 수 없어 DB 저장을 건너뜁니다: bizCardIdx={request.my_biz_card_idx}")
        except Exception as db_error:
            logger.error(f"DB 저장 작업 시작 실패: {db_error}")
        
        # OpenAI 원본 응답 추출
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
        logger.error(f"명함 기반 기업 이슈 API 호출 실패: {e}")
        raise HTTPException(status_code=500, detail=f"기업 이슈 조회 실패: {str(e)}")



@router.get("/cache/stats")
async def get_cache_stats(user_idx: str = Depends(verify_api_key)):
    """캐시 통계 정보 조회"""
    try:
        # 사용자 ID 로깅 (디버깅용)
        if user_idx == "default_user":
            logger.info("기본 사용자 모드로 캐시 통계 API 호출")
        else:
            logger.info(f"인증된 사용자 모드로 캐시 통계 API 호출: userIdx={user_idx}")
        
        # 만료된 캐시 정리
        expired_count = response_cache.clear_expired()
        
        # 캐시 통계 반환
        stats = response_cache.get_stats()
        stats['expired_cleared'] = expired_count
        
        # 추가 디버깅 정보
        stats['debug_info'] = {
            'cache_keys_sample': list(response_cache.cache.keys())[:5] if response_cache.cache else [],
            'current_time': time.time(),
            'auto_cleanup_active': True
        }
        
        return {
            "success": True,
            "data": stats,
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error(f"캐시 통계 조회 실패: {e}")
        raise HTTPException(status_code=500, detail=f"캐시 통계 조회 실패: {str(e)}")

@router.delete("/cache/clear")
async def clear_cache(user_idx: str = Depends(verify_api_key)):
    """캐시 전체 삭제"""
    try:
        # 사용자 ID 로깅 (디버깅용)
        if user_idx == "default_user":
            logger.info("기본 사용자 모드로 캐시 삭제 API 호출")
        else:
            logger.info(f"인증된 사용자 모드로 캐시 삭제 API 호출: userIdx={user_idx}")
        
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

# ---- 테스트용 엔드포인트 ----
@router.get("/test/biz-card/{biz_card_idx}")
async def test_biz_card_info(
    biz_card_idx: int,
    user_idx: str = Depends(verify_api_key)
):
    """명함 정보 조회 테스트"""
    try:
        # 사용자 ID 로깅 (디버깅용)
        if user_idx == "default_user":
            logger.info("기본 사용자 모드로 명함 정보 테스트 API 호출")
        else:
            logger.info(f"인증된 사용자 모드로 명함 정보 테스트 API 호출: userIdx={user_idx}")
        
        if biz_card_idx <= 0:
            raise HTTPException(status_code=400, detail="유효하지 않은 명함 인덱스입니다.")
        
        biz_info = get_user_info_from_biz_card(biz_card_idx)
        
        if not biz_info:
            raise HTTPException(status_code=404, detail="명함 정보를 찾을 수 없습니다.")
        
        return {
            "success": True,
            "biz_card_idx": biz_card_idx,
            "data": biz_info,
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"명함 정보 테스트 실패: {e}")
        raise HTTPException(status_code=500, detail=f"명함 정보 조회 실패: {str(e)}")

# ---- 뉴스 데이터 수집 API ----

# ---- 명함 기반 API 엔드포인트들 (메인) ----

