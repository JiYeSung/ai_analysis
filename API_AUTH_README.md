# AI Analytics API 인증 시스템

## 개요

`ai_analytics.py`의 모든 API 엔드포인트에 JWT 기반 인증이 추가되었습니다. 이제 무분별한 Swagger 테스트를 방지하고, 인증된 사용자만 API를 사용할 수 있습니다.

## 보호된 API 엔드포인트

다음 API들은 모두 인증이 필요합니다:

- `POST /business-strategy/company-issues` - 기업 이슈 분석
- `POST /business-strategy/chatbot/templated` - 템플릿 챗봇
- `POST /business-strategy/chatbot/free` - 자유 챗봇
- `GET /business-strategy/cache/stats` - 캐시 통계
- `DELETE /business-strategy/cache/clear` - 캐시 삭제
- `GET /business-strategy/test/biz-card/{biz_card_idx}` - 명함 정보 테스트

## 인증이 필요 없는 엔드포인트

- `GET /business-strategy/health` - 서비스 상태 확인

## JWT 토큰 생성

### 1. 테스트용 JWT 토큰 생성

```bash
python generate_test_jwt.py
```

또는 사용자 ID와 비밀키를 지정하여 생성:

```bash
python generate_test_jwt.py --user-id "my_user_456" --secret "my_secret_key"
```

### 2. JWT 토큰 구조

```json
{
  "userIdx": "test_user_123",
  "iat": "2025-01-20T10:00:00Z",
  "exp": "2025-01-20T14:00:00Z",
  "iss": "test_issuer",
  "aud": "test_audience"
}
```

## Swagger UI에서 사용하기

### 1. Authorize 버튼 클릭
Swagger UI 상단의 `Authorize` 버튼을 클릭합니다.

### 2. JWT 토큰 입력
`User-Api-Key` 필드에 생성된 JWT 토큰을 입력합니다.

### 3. 인증 완료
`Authorize` 버튼을 클릭하여 인증을 완료합니다.

### 4. API 테스트
이제 모든 보호된 API를 테스트할 수 있습니다.

## HTTP 헤더로 직접 사용

```bash
curl -X POST "http://localhost:8000/business-strategy/company-issues" \
  -H "Content-Type: application/json" \
  -H "User-Api-Key: eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9..." \
  -d '{
    "my_biz_card_idx": 123,
    "target_biz_card_idx": 456
  }'
```

## 인증 실패 시 응답

인증이 실패하면 다음과 같은 응답을 받습니다:

```json
{
  "detail": "User-Api-Key 헤더가 필요합니다."
}
```

또는

```json
{
  "detail": "유효하지 않은 JWT 토큰입니다."
}
```

## 보안 고려사항

1. **JWT 서명 검증**: 현재는 `verify_signature=False`로 설정되어 있어 서명 검증을 하지 않습니다. 프로덕션 환경에서는 반드시 서명 검증을 활성화해야 합니다.

2. **토큰 만료**: JWT 토큰은 4시간 후 만료됩니다.

3. **비밀키 관리**: 프로덕션 환경에서는 안전한 비밀키를 사용하고 환경변수로 관리해야 합니다.

## 환경변수 설정

프로덕션 환경에서는 다음 환경변수를 설정하는 것을 권장합니다:

```bash
export JWT_SECRET_KEY="your_secure_secret_key"
export JWT_ALGORITHM="HS256"
export JWT_EXPIRATION_HOURS="4"
```

## 문제 해결

### JWT 토큰이 만료된 경우
새로운 JWT 토큰을 생성하여 사용하세요.

### 인증 오류가 발생하는 경우
1. JWT 토큰이 올바르게 생성되었는지 확인
2. `User-Api-Key` 헤더가 올바르게 설정되었는지 확인
3. JWT 토큰의 형식이 올바른지 확인

### Swagger UI에서 인증이 작동하지 않는 경우
1. 브라우저 캐시를 지우고 페이지를 새로고침
2. `Authorize` 버튼을 다시 클릭하여 토큰 재입력
3. JWT 토큰이 유효한지 확인
