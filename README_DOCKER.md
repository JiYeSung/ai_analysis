# 🐳 AI Analytics API - Docker 실행 가이드

## 📋 사전 요구사항

- Docker Desktop 설치
- Docker Compose 설치
- OpenAI API 키

## 🚀 빠른 시작

### 1. 환경변수 설정
`.env` 파일을 생성하고 OpenAI API 키를 설정하세요:

```bash
OPENAI_API_KEY=your_openai_api_key_here
OPENAI_MODEL=gpt-4o-mini
EMBEDDING_MODEL=text-embedding-3-small
```

### 2. 도커 서비스 시작

**Linux/Mac:**
```bash
chmod +x run_docker.sh
./run_docker.sh
```

**Windows:**
```cmd
run_docker.bat
```

**수동 실행:**
```bash
docker-compose up -d
```

## 📱 접속 정보

- **API 서버**: http://localhost:8000
- **스웨거 문서**: http://localhost:8000/docs
- **ReDoc 문서**: http://localhost:8000/redoc
- **뷰 화면**: http://localhost:8000/ai-analytics-view
- **헬스체크**: http://localhost:8000/health

## 🔧 관리 명령어

```bash
# 서비스 상태 확인
docker-compose ps

# 로그 보기
docker-compose logs -f ai-analytics-api

# 서비스 재시작
docker-compose restart

# 서비스 중지
docker-compose down

# 서비스 중지 및 볼륨 삭제
docker-compose down -v
```

## 🌐 외부 접속 설정

### 방화벽 설정
외부에서 접속하려면 8000번 포트를 열어주세요:

**Windows:**
```cmd
netsh advfirewall firewall add rule name="AI Analytics API" dir=in action=allow protocol=TCP localport=8000
```

**Linux:**
```bash
sudo ufw allow 8000
```

### 포트 변경
다른 포트를 사용하려면 `docker-compose.yml`의 ports 섹션을 수정하세요:

```yaml
ports:
  - "8080:8000"  # 호스트의 8080번 포트로 접속
```

## 📊 API 엔드포인트

### 기업 이슈 분석
```
POST /business-strategy/company-issues
```

### 템플릿 챗봇
```
POST /business-strategy/chatbot/templated
```

### 자유 모드 챗봇
```
POST /business-strategy/chatbot/free
```

### 캐시 통계
```
GET /cache/stats
```

## 🔍 문제 해결

### 로그 확인
```bash
docker-compose logs -f ai-analytics-api
```

### 컨테이너 재시작
```bash
docker-compose restart ai-analytics-api
```

### 완전 재빌드
```bash
docker-compose down
docker-compose build --no-cache
docker-compose up -d
```

### 포트 충돌
8000번 포트가 이미 사용 중인 경우:
```bash
# 사용 중인 프로세스 확인
netstat -ano | findstr :8000

# 프로세스 종료
taskkill /PID <PID> /F
```

## 📁 파일 구조

```
├── Dockerfile.fastapi          # FastAPI 도커 이미지
├── docker-compose.yml          # 도커 컴포즈 설정
├── .dockerignore              # 도커 빌드 제외 파일
├── run_docker.sh              # Linux/Mac 실행 스크립트
├── run_docker.bat             # Windows 실행 스크립트
├── requirements.txt            # Python 의존성
└── fastapi_ai_analytics_server.py  # 메인 서버 파일
```

## 🆘 지원

문제가 발생하면 다음을 확인하세요:

1. Docker Desktop이 실행 중인지 확인
2. `.env` 파일에 올바른 API 키가 설정되었는지 확인
3. 8000번 포트가 사용 가능한지 확인
4. 로그에서 오류 메시지 확인

## 🔄 업데이트

코드를 수정한 후:

```bash
docker-compose down
docker-compose build --no-cache
docker-compose up -d
```
