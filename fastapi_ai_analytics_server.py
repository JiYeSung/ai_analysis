# fastapi_ai_analytics_server.py
import subprocess
import sys
import os

def install_requirements():
    """requirements.txt의 패키지들을 자동으로 설치 (누락된 패키지만)"""
    requirements_file = "requirements.txt"
    if not os.path.exists(requirements_file):
        print(f"[WARN] {requirements_file} 파일을 찾을 수 없습니다.")
        return
    
    print(f"[INFO] {requirements_file} 파일을 찾았습니다. 의존성을 확인합니다...")
    
    # 필수 패키지들 체크 (패키지명 -> 실제 모듈명 매핑)
    required_packages = {
        'fastapi': 'fastapi',
        'uvicorn': 'uvicorn', 
        'python-dotenv': 'dotenv'
    }
    missing_packages = []
    
    for package_name, module_name in required_packages.items():
        try:
            __import__(module_name)
        except ImportError:
            missing_packages.append(package_name)
    
    if missing_packages:
        print(f"[INFO] 누락된 패키지 발견: {', '.join(missing_packages)}")
        print("[INFO] requirements.txt의 모든 의존성을 설치합니다...")
        try:
            subprocess.check_call([
                sys.executable, "-m", "pip", "install", "-r", requirements_file
            ])
            print("[INFO] 모든 의존성이 성공적으로 설치되었습니다.")
        except subprocess.CalledProcessError as e:
            print(f"[ERROR] 의존성 설치 중 오류가 발생했습니다: {e}")
            sys.exit(1)
    else:
        print("[INFO] 모든 필수 의존성이 이미 설치되어 있습니다.")

# 의존성 자동 설치 실행
install_requirements()

from fastapi import FastAPI, Request, Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from dotenv import load_dotenv
import secrets
import logging

# --- 로깅 설정 ---
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- env 로드 (최대한 이른 시점) ---
load_dotenv(override=True)
if not os.getenv("OPENAI_API_KEY"):
    print("[WARN] OPENAI_API_KEY가 설정되지 않았습니다. .env를 확인하세요..")

# --- 라우터 임포트 ---
from router.ai_analytics.ai_analytics import router as business_strategy_router

# --- 앱 메타정보 ---
APP_TITLE = "AI Analytics API"
APP_VERSION = "0.1.0"

# --- 보안 설정 ---
security = HTTPBasic()
SWAGGER_USERNAME = os.getenv("SWAGGER_ID", "admin")
SWAGGER_PASSWORD = os.getenv("SWAGGER_PWD", "admin123")

def verify_swagger_credentials(credentials: HTTPBasicCredentials = Depends(security)):
    """스웨거 UI 접근을 위한 Basic Auth 검증"""
    is_username_correct = secrets.compare_digest(credentials.username, SWAGGER_USERNAME)
    is_password_correct = secrets.compare_digest(credentials.password, SWAGGER_PASSWORD)
    
    if not (is_username_correct and is_password_correct):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Basic"},
        )
    
    logger.info(f"스웨거 인증 성공: {credentials.username}")
    return credentials.username

# --- 앱 생성 ---
app = FastAPI(
    title=APP_TITLE, 
    version=APP_VERSION,
    # 스웨거 UI 비활성화 (커스텀 인증 적용)
    docs_url=None,
    redoc_url=None
)

# --- CORS (프론트에서 호출한다면 필요) ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],           # TODO: 운영 배포 시 허용 도메인으로 제한
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- 정적 파일 및 템플릿 설정 ---
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# --- 라우터 등록 ---
app.include_router(business_strategy_router)   # /business-strategy/* (라우터 내부에서 이미 prefix 설정됨)

# --- 커스텀 스웨거 UI (인증 필요) ---
@app.get("/docs", include_in_schema=False)
async def custom_swagger_ui_html(username: str = Depends(verify_swagger_credentials)):
    """인증이 필요한 커스텀 스웨거 UI"""
    return get_swagger_ui_html(
        openapi_url=app.openapi_url,
        title=f"{app.title} - Swagger UI",
        oauth2_redirect_url=app.swagger_ui_oauth2_redirect_url,
        swagger_js_url="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js",
        swagger_css_url="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui.css",
        swagger_ui_parameters={
            "defaultModelsExpandDepth": -1,
            "defaultModelExpandDepth": 3,
            "displayRequestDuration": True,
            "docExpansion": "list",
            "showExtensions": True,
            "showCommonExtensions": True
        }
    )

@app.get("/openapi.json", include_in_schema=False)
async def get_openapi_endpoint(username: str = Depends(verify_swagger_credentials)):
    """인증이 필요한 OpenAPI 스키마"""
    return get_openapi(
        title=app.title,
        version=app.version,
        openapi_version=app.openapi_version,
        description="AI Analytics API with JWT Authentication",
        routes=app.routes,
    )

# --- HTML 뷰 라우트 ---
@app.get("/ai-analytics-view")
def ai_analytics_view(request: Request):
    return templates.TemplateResponse("business_strategy_view.html", {"request": request})

# --- 기본 라우트 ---
@app.get("/")
def root():
    return {"name": APP_TITLE, "version": APP_VERSION}

@app.get("/health")
def health():
    return {"status": "ok"}

# --- 스웨거 인증 상태 확인 ---
@app.get("/swagger-auth-status")
def swagger_auth_status():
    """스웨거 인증 설정 상태 확인"""
    return {
        "swagger_username": SWAGGER_USERNAME,
        "swagger_password_set": bool(SWAGGER_PASSWORD),
        "docs_url": "/docs",
        "openapi_url": "/openapi.json"
    }

# --- 개발용 실행 ---
if __name__ == "__main__":
    import uvicorn
    import os
    
    # 환경변수에서 포트 가져오기 (기본값: 8002)
    dev_port = int(os.getenv("DEV_PORT", "8002"))
    
    print("=" * 60)
    print("🚀 FastAPI AI Analytics Server 시작")
    print("=" * 60)
    print(f"📖 스웨거 UI: http://127.0.0.1:{dev_port}/docs")
    print(f"📋 OpenAPI 스키마: http://127.0.0.1:{dev_port}/openapi.json")
    print(f"🔐 인증 상태 확인: http://127.0.0.1:{dev_port}/swagger-auth-status")
    print("=" * 60)
    print(f"👤 스웨거 사용자명: {SWAGGER_USERNAME}")
    print(f"🔑 스웨거 비밀번호: {'설정됨' if SWAGGER_PASSWORD else '설정되지 않음'}")
    print("=" * 60)
    print("💡 .env 파일에서 SWAGGER_ID와 SWAGGER_PWD를 설정하세요")
    print("=" * 60)
    
    uvicorn.run(
        "fastapi_ai_analytics_server:app",
        host="127.0.0.1",
        port=dev_port,  # 환경변수로 포트 설정
        reload=True,
    )
