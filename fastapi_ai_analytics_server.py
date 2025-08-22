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
    
    # 필수 패키지들 체크
    required_packages = ['fastapi', 'uvicorn', 'python-dotenv']
    missing_packages = []
    
    for package in required_packages:
        try:
            __import__(package.replace('-', '_'))
        except ImportError:
            missing_packages.append(package)
    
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

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from dotenv import load_dotenv

# --- env 로드 (최대한 이른 시점) ---
load_dotenv(override=True)
if not os.getenv("OPENAI_API_KEY"):
    print("[WARN] OPENAI_API_KEY가 설정되지 않았습니다. .env를 확인하세요..")

# --- 라우터 임포트 ---
from router.ai_analytics.ai_analytics import router as business_strategy_router

# --- 앱 메타정보 ---
APP_TITLE = "AI Analytics API"
APP_VERSION = "0.1.0"

# --- 앱 생성 ---
app = FastAPI(title=APP_TITLE, version=APP_VERSION)

# (이미 상단에서 로드됨)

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
app.include_router(business_strategy_router)   # /ai-analytics/*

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

# --- 개발용 실행 ---
if __name__ == "__main__":
    import uvicorn
    import os
    
    # 환경변수에서 포트 가져오기 (기본값: 8002)
    dev_port = int(os.getenv("DEV_PORT", "8002"))
    
    uvicorn.run(
        "fastapi_ai_analytics_server:app",
        host="127.0.0.1",
        port=dev_port,  # 환경변수로 포트 설정
        reload=True,
    )
