# AI Analytics DB 저장 기능 구현

## 개요
GPT API에 전달된 프롬프트와 리턴받은 답변을 DB에 저장하고, 유저별 호출 횟수를 관리하는 기능을 구현했습니다.

## 구현된 기능

### 1. DB 테이블 구조
- **`ai_prompts` 테이블**: 프롬프트 정보 저장
  - `promptType`: 프롬프트 타입 (예: free_chatbot, templated_chatbot_relationship, company_issues_analysis)
  - `promptText`: 실제 프롬프트 내용
  - `userIdx`: biz_card_info 테이블의 ownerUserIdx
  - `regDate`: 등록 일시

- **`ai_user_usage` 테이블**: 사용자별 호출 횟수 관리
  - `userIdx`: biz_card_info 테이블의 ownerUserIdx
  - `bizCardIdx`: 명함 호출시 받았던 my_biz_card_idx
  - `regDate`: 최초 호출 일자 (호출 건수가 0일때 최초 1회)
  - `gptCallCount`: 호출 건수 (마지막 건수에 +1)
  - `cmpCd`: 회사 코드 (biz_card_info → company_info.cmp_info를 통해 CMP_CD 조회)

### 2. 주요 함수들

#### `save_ai_analytics_result()`
- AI 분석 결과를 DB에 저장하는 통합 함수
- 프롬프트 정보와 사용량 정보를 동시에 저장/업데이트

#### `insert_ai_prompt()`
- ai_prompts 테이블에 프롬프트 정보 저장

#### `upsert_ai_user_usage()`
- ai_user_usage 테이블에 사용량 정보 저장/업데이트
- 최초 호출시 INSERT, 이후 호출시 UPDATE

#### `get_owner_user_idx_from_biz_card()`
- biz_card_info 테이블에서 ownerUserIdx 조회

#### `get_cmp_cd_from_biz_card()`
- biz_card_info → company_info.cmp_info를 통해 CMP_CD 조회

### 3. API 엔드포인트별 DB 저장

#### 자유 챗봇 API (`/chatbot/free`)
- 프롬프트 타입: `free_chatbot`
- 프롬프트 내용: 사용자 질문 메시지

#### 템플릿 챗봇 API (`/chatbot/templated`)
- 프롬프트 타입: `templated_chatbot_{prompt_type}`
- 프롬프트 내용: 템플릿 챗봇 프롬프트 타입

#### 기업 이슈 분석 API (`/company-issues`)
- 프롬프트 타입: `company_issues_analysis`
- 프롬프트 내용: 내 회사와 상대방 회사 정보

## 파일 구조

```
db/navi/ai_analytics/
├── __init__.py          # 모듈 초기화
└── crud.py             # CRUD 함수들

router/ai_analytics/
└── ai_analytics.py     # API 라우터 (DB 저장 로직 통합)

test_ai_analytics_db.py # 테스트 스크립트
```

## 사용법

### 1. 환경 변수 설정
```bash
export NICE_DB_HOST="your_db_host"
export NICE_DB_USER="your_db_user"
export NICE_DB_PWD="your_db_password"
```

**참고**: `naviseo` DB에 연결하여 `new_nvs_dev`와 `company_info` 스키마를 사용합니다.

### 2. API 호출
API를 호출하면 자동으로 DB에 저장됩니다:

```python
# 자유 챗봇 API 호출 예시
response = await client.post("/business-strategy/chatbot/free", json={
    "my_biz_card_idx": 123,
    "target_biz_card_idx": 456,
    "user_message": "SK하이닉스 최근 이슈 알려줘"
})
```

### 3. 테스트 실행
```bash
python test_ai_analytics_db.py
```

## 주요 특징

### 1. 비동기 처리
- DB 저장 작업을 `asyncio.create_task()`로 비동기 실행
- API 응답 속도에 영향 없음

### 2. 에러 처리
- DB 저장 실패시에도 API 응답은 정상 반환
- 모든 DB 오류는 로그에 기록

### 3. 자동 사용량 관리
- 최초 호출시 자동으로 레코드 생성
- 이후 호출시 자동으로 카운트 증가

### 4. 회사 코드 자동 조회
- biz_card_info → company_info.cmp_info를 통해 CMP_CD 자동 조회
- 복잡한 JOIN 로직을 함수로 캡슐화

## 주의사항

### 1. DB 연결
- `naviseo` DB에 연결하여 `new_nvs_dev`와 `company_info` 스키마 사용
- `naviseo` DB 연결 정보가 올바르게 설정되어야 함

### 2. 테이블 존재 여부
- `ai_prompts`와 `ai_user_usage` 테이블이 미리 생성되어 있어야 함
- 테이블 스키마가 위의 구조와 일치해야 함

### 3. 권한
- DB 사용자가 해당 테이블에 대한 INSERT, UPDATE 권한을 가져야 함

## 향후 개선 사항

### 1. 배치 처리
- 여러 API 호출을 배치로 처리하여 DB 부하 감소

### 2. 캐싱
- 자주 조회되는 ownerUserIdx, CMP_CD 등을 캐싱

### 3. 모니터링
- DB 저장 성공/실패율 모니터링
- 성능 지표 수집

### 4. 백업
- AI 분석 결과의 백업 및 복구 전략

## 문제 해결

### 1. DB 연결 실패
- 환경 변수 확인
- DB 서버 상태 확인
- 네트워크 연결 확인

### 2. 테이블 조회 실패
- 테이블 존재 여부 확인
- 스키마 일치 여부 확인
- 권한 확인

### 3. 성능 이슈
- DB 인덱스 확인
- 쿼리 최적화
- 연결 풀 설정 확인
