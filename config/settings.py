from pydantic_settings import BaseSettings
from typing import Optional, List
from functools import lru_cache
import os


class Settings(BaseSettings):
    """환경별 설정을 자동으로 선택하는 간단한 설정 클래스"""
    
    # 환경 설정 (하나의 .env 파일에서 관리)
    ENVIRONMENT: str = "development"
    
    # === 포트 설정 ===
    DEV_PORT: int = 8000
    PROD_PORT: int = 80
    
    @property
    def PORT(self) -> int:
        """현재 환경에 따른 포트 반환"""
        if self.ENVIRONMENT == "production":
            return self.PROD_PORT
        else:
            return self.DEV_PORT
    
    # === API 키들 ===
    OPENAI_API_KEY: Optional[str] = None
    DAGLO_API_TOKEN: Optional[str] = None
    HUGGINGFACE_API_TOKEN: Optional[str] = None
    UPSTAGE_API_KEY: Optional[str] = None
    
    # === 데이터베이스 설정 - NICE ===
    NICE_DB_HOST: Optional[str] = None
    NICE_DB_USER: Optional[str] = None
    NICE_DB_PWD: Optional[str] = None
    NICE_DB_DATABASE: Optional[str] = None
    
    # === 데이터베이스 설정 - AINOTE ===
    AINOTE_DB_DATABASE: Optional[str] = None
    
    # === 데이터베이스 설정 - SEZIA ===
    SEZIA_DB_HOST: Optional[str] = None
    SEZIA_DB_PORT: int = 15432
    SEZIA_DB_USER: Optional[str] = None
    SEZIA_DB_PASSWORD: Optional[str] = None  # .env에는 SEZIA_DASSWORD로 되어있음
    SEZIA_DB_DATABASE: Optional[str] = None
    
    # === 데이터베이스 설정 - COMPANY ===
    COMPANY_DB_HOST: Optional[str] = None
    COMPANY_DB_USER: Optional[str] = None
    COMPANY_DB_PWD: Optional[str] = None
    COMPANY_DB_DATABASE: Optional[str] = None
    
    # === AWS 설정 ===
    AWS_ACCESS_KEY: Optional[str] = None
    AWS_SECRET_KEY: Optional[str] = None
    
    # === Google Cloud 설정 ===
    GOOGLE_VISION_ROOT: Optional[str] = None
    GOOGLE_APPLICATION_CREDENTIALS: Optional[str] = None
    
    # === DeepSeek 설정 ===
    DEEPSEEK_CONNECT_ROOT: Optional[str] = None
    
    # === 보안 설정 ===
    SECRET_KEY: Optional[str] = None
    SWAGGER_ID: Optional[str] = None
    SWAGGER_PWD: Optional[str] = None
    NOMAL_SECRET_KEY: Optional[str] = None
    
    # === Redis 설정 ===
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0
    
    # === OpenAI 설정 ===
    OPENAI_MODEL: str = "gpt-4o-mini"
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    
    # === 내부 RAG 설정 ===
    USE_INTERNAL_SOURCES: bool = False
    INTERNAL_SOURCE_TIMEOUT_MS: int = 800
    
    # === 관련성 검증 설정 ===
    USE_EMBED_RELEVANCE: bool = False
    EMBED_RELEVANCE_MIN_SIM: float = 0.6
    REQUIRE_TARGET_COMPANY: bool = False
    
    # === GPT 키워드 생성 설정 ===
    USE_GPT_QUERY_GEN: bool = True
    GPT_QUERY_TOP_N: int = 3
    
    # === 뉴스 수집 설정 ===
    RSS_QUERY_LIMIT: int = 3
    NEWSAPI_KEYWORD_LIMIT: int = 2
    MAX_ARTICLES_PER_QUERY: int = 2
    NEWS_YEARS_BACK: float = 0.25
    NEWS_SIMILARITY_THRESHOLD: float = 0.3
    
    # === 임베딩 설정 ===
    EMBEDDING_TOP_N: int = 5
    
    # === 뉴스 중복 제거 설정 ===
    USE_EMBED_DEDUP: bool = False
    DEFAULT_EMBED_DEDUP_THRESHOLD: float = 0.85
    
    # === 검색 엔진 설정 ===
    SEARCH_ENGINE_ID: Optional[str] = None
    
    # === 로깅 설정 ===
    LOG_LEVEL_DEV: str = "DEBUG"
    LOG_LEVEL_PROD: str = "WARNING"
    
    @property
    def LOG_LEVEL(self) -> str:
        """현재 환경에 따른 로그 레벨 반환"""
        if self.ENVIRONMENT == "production":
            return self.LOG_LEVEL_PROD
        else:
            return self.LOG_LEVEL_DEV
    
    @property
    def LOG_FILE(self) -> str:
        """현재 환경에 따른 로그 파일명 반환"""
        if self.ENVIRONMENT == "production":
            return "prod_app.log"
        else:
            return "dev_app.log"
    
    # === CORS 설정 ===
    CORS_ORIGINS_DEV: str = "*"
    CORS_ORIGINS_PROD: str = "https://agentaiplatform.store,https://mindhaven.co.kr,https://nabs.kr,https://mice.bizq.kr"
    
    @property
    def ALLOWED_ORIGINS(self) -> List[str]:
        """현재 환경에 따른 CORS 허용 origin 반환"""
        if self.ENVIRONMENT == "production":
            return self.CORS_ORIGINS_PROD.split(",")
        else:
            return ["*"]
    
    # === 편의 속성들 ===
    @property
    def DEBUG(self) -> bool:
        """현재 환경이 개발 환경인지 확인"""
        return self.ENVIRONMENT == "development"
    
    @property
    def IS_PRODUCTION(self) -> bool:
        """현재 환경이 운영 환경인지 확인"""
        return self.ENVIRONMENT == "production"
    
    model_config = {
        "env_file": ".env",
        "case_sensitive": False,
        "extra": "ignore"  # .env에 있는 추가 변수들을 무시
    }


@lru_cache()
def get_settings() -> Settings:
    """환경별 설정을 반환하는 함수 (캐싱 적용)"""
    return Settings()


# 전역 설정 인스턴스
settings = get_settings()
