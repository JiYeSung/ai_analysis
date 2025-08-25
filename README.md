# smart_market_service_demo
smart market service demo

## 환경변수 설정

### 프롬프트 타입별 GPT 모델 설정

각 프롬프트 타입에 대해 다른 GPT 모델을 사용할 수 있습니다:

```bash
# .env 파일에 추가
PROMPT_TYPE_1_MODEL=gpt-4o        # 관계 구축 (기본값: OPENAI_MODEL)
PROMPT_TYPE_2_MODEL=gpt-4o        # 거래 전략 (기본값: OPENAI_MODEL)
PROMPT_TYPE_3_MODEL=gpt-4o        # 전략 분석 (기본값: OPENAI_MODEL)
PROMPT_TYPE_4_MODEL=gpt-5         # 재무 분석 (기본값: gpt-4o, GPT-5 사용 가능)
```

### 프롬프트 타입 4번 (재무 분석) 특징

- **RSS 수집 없음**: 회사명만으로 GPT의 내장 지식을 활용
- **빠른 응답**: 뉴스 수집 대기 시간 없음
- **정확한 정보**: GPT의 최신 내장 지식 활용
- **비용 효율적**: RSS API 호출 비용 절약

### 사용 예시

```bash
curl -X POST "http://localhost:8000/chatbot/templated" \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt_type": 4,
    "target_company": "삼성전자"
  }'
```
