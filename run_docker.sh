#!/bin/bash

echo "🚀 AI Analytics API 도커 서비스 시작 중..."

# 도커 컴포즈로 서비스 시작
docker-compose up -d

echo "✅ 서비스가 시작되었습니다!"
echo ""
echo "📱 접속 정보:"
echo "   - API 서버: http://localhost:8000"
echo "   - 스웨거 문서: http://localhost:8000/docs"
echo "   - ReDoc 문서: http://localhost:8000/redoc"
echo "   - 뷰 화면: http://localhost:8000/ai-analytics-view"
echo "   - 헬스체크: http://localhost:8000/health"
echo ""
echo "🔧 관리 명령어:"
echo "   - 로그 보기: docker-compose logs -f ai-analytics-api"
echo "   - 서비스 중지: docker-compose down"
echo "   - 서비스 재시작: docker-compose restart"
echo "   - 컨테이너 상태: docker-compose ps"
echo ""
echo "🌐 외부 접속을 위해서는 방화벽에서 8000번 포트를 열어주세요."
