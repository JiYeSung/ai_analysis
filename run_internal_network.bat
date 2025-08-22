@echo off
echo 🏢 내부 네트워크 테스트용 AI Analytics API 서비스 시작 중...

REM 현재 서버의 IP 주소 확인
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /C:"IPv4"') do (
    set SERVER_IP=%%a
    goto :found_ip
)
:found_ip
set SERVER_IP=%SERVER_IP: =%

echo 📍 서버 IP 주소: %SERVER_IP%

REM 도커 컴포즈로 서비스 시작
docker-compose up -d

echo ✅ 서비스가 시작되었습니다!
echo.
echo 📱 내부 네트워크 접속 정보:
echo    - 서버 IP: %SERVER_IP%
echo    - API 서버: http://%SERVER_IP%:8000
echo    - 스웨거 문서: http://%SERVER_IP%:8000/docs
echo    - ReDoc 문서: http://%SERVER_IP%:8000/redoc
echo    - 뷰 화면: http://%SERVER_IP%:8000/ai-analytics-view
echo    - 헬스체크: http://%SERVER_IP%:8000/health
echo.
echo 🔧 관리 명령어:
echo    - 로그 보기: docker-compose logs -f ai-analytics-api
echo    - 서비스 중지: docker-compose down
echo    - 서비스 재시작: docker-compose restart
echo    - 컨테이너 상태: docker-compose ps
echo.
echo 🌐 내부 네트워크 접속 테스트:
echo    - 다른 컴퓨터에서: http://%SERVER_IP%:8000/health
echo    - 모바일에서: http://%SERVER_IP%:8000/health
echo.
echo ⚠️  보안 주의사항:
echo    - 이 설정은 내부 네트워크에서만 사용하세요
echo    - 외부 인터넷에서는 접근할 수 없습니다
echo    - 방화벽 설정을 확인하세요
pause
