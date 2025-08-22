# FastAPI 스웨거 인증 시스템

## 개요

FastAPI AI Analytics 서버에 스웨거 UI 인증 기능이 추가되었습니다. 이제 무분별한 스웨거 접근을 방지하고, 인증된 사용자만 API 문서를 볼 수 있습니다.

## 🔐 인증 방식

### 1. Basic Authentication
- **사용자명**: 환경변수 `SWAGGER_ID`에서 설정
- **비밀번호**: 환경변수 `SWAGGER_PWD`에서 설정
- **기본값**: `admin` / `admin123`

### 2. JWT Token Authentication (API 엔드포인트)
- API 호출 시 `User-Api-Key` 헤더에 JWT 토큰 필요
- 토큰 만료 시간: 4시간

## 🚀 서버 시작

```bash
python fastapi_ai_analytics_server.py
```

서버 시작 시 다음과 같은 정보가 출력됩니다:

```
============================================================
🚀 FastAPI AI Analytics Server 시작
============================================================
📖 스웨거 UI: http://127.0.0.1:8002/docs
📋 OpenAPI 스키마: http://127.0.0.1:8002/openapi.json
🔐 인증 상태 확인: http://127.0.0.1:8002/swagger-auth-status
============================================================
👤 스웨거 사용자명: admin
🔑 스웨거 비밀번호: 설정됨
============================================================
💡 .env 파일에서 SWAGGER_ID와 SWAGGER_PWD를 설정하세요
============================================================
```

## ⚙️ 환경변수 설정

프로젝트 루트에 `.env` 파일을 생성하고 다음 내용을 추가하세요:

```bash
# OpenAI API 키
OPENAI_API_KEY=your_openai_api_key_here

# 스웨거 인증 설정
SWAGGER_ID=your_swagger_username
SWAGGER_PWD=your_swagger_password

# 서버 포트 설정
DEV_PORT=8002

# JWT 설정
JWT_SECRET_KEY=your_jwt_secret_key_here
JWT_ALGORITHM=HS256
JWT_EXPIRATION_HOURS=4
```

## 📖 스웨거 UI 사용법

### 1. 스웨거 UI 접근
- URL: `http://localhost:8002/docs`
- 브라우저에서 Basic Auth 팝업이 나타납니다

### 2. 인증 정보 입력
- **사용자명**: `.env` 파일의 `SWAGGER_ID` 값
- **비밀번호**: `.env` 파일의 `SWAGGER_PWD` 값

### 3. API 테스트
- 인증 완료 후 JWT 토큰을 `User-Api-Key` 헤더에 설정
- 모든 보호된 API 엔드포인트를 테스트할 수 있습니다

## 🔍 API 엔드포인트

### 인증이 필요한 엔드포인트
- `POST /business-strategy/company-issues` - 기업 이슈 분석
- `POST /business-strategy/chatbot/templated` - 템플릿 챗봇
- `POST /business-strategy/chatbot/free` - 자유 챗봇
- `GET /business-strategy/cache/stats` - 캐시 통계
- `DELETE /business-strategy/cache/clear` - 캐시 삭제
- `GET /business-strategy/test/biz-card/{biz_card_idx}` - 명함 정보 테스트

### 인증이 필요 없는 엔드포인트
- `GET /` - 루트 경로
- `GET /health` - 서비스 상태 확인
- `GET /swagger-auth-status` - 스웨거 인증 상태 확인

## 🛡️ 보안 특징

1. **스웨거 UI 보호**: Basic Auth로 스웨거 접근 제한
2. **API 엔드포인트 보호**: JWT 토큰으로 API 호출 제한
3. **환경변수 관리**: 민감한 정보를 코드에 하드코딩하지 않음
4. **로깅**: 인증 성공/실패 로그 기록

## 🧪 테스트 방법

### 1. JWT 토큰 생성
```bash
python generate_test_jwt.py
```

### 2. 스웨거 UI 접근
- `http://localhost:8002/docs` 접근
- Basic Auth 팝업에서 인증 정보 입력

### 3. API 테스트
- `Authorize` 버튼 클릭
- `User-Api-Key` 필드에 JWT 토큰 입력
- API 엔드포인트 테스트

## ⚠️ 주의사항

1. **환경변수 설정**: `.env` 파일을 반드시 생성하고 설정하세요
2. **보안**: 프로덕션 환경에서는 강력한 비밀번호를 사용하세요
3. **토큰 만료**: JWT 토큰은 4시간 후 만료됩니다
4. **CORS**: 현재 모든 origin을 허용하고 있습니다 (운영 환경에서는 제한 필요)

## 🔧 문제 해결

### 스웨거 UI가 로드되지 않는 경우
1. `.env` 파일이 올바르게 설정되었는지 확인
2. 서버가 정상적으로 시작되었는지 확인
3. 브라우저 캐시를 지우고 새로고침

### 인증 오류가 발생하는 경우
1. `SWAGGER_ID`와 `SWAGGER_PWD` 값이 올바른지 확인
2. `.env` 파일이 프로젝트 루트에 있는지 확인
3. 서버를 재시작하여 환경변수를 다시 로드

### JWT 토큰 오류가 발생하는 경우
1. 토큰이 만료되었는지 확인 (4시간)
2. 새로운 JWT 토큰을 생성
3. `User-Api-Key` 헤더가 올바르게 설정되었는지 확인
