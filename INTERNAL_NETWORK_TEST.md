# 🏢 내부 네트워크 테스트 가이드

## 📋 개요
이 가이드는 회사 내부 사원들이 같은 네트워크(와이파이/랜선)에서 AI Analytics API를 테스트할 수 있도록 설정하는 방법을 설명합니다.

## 🚀 빠른 시작

### 1. 서버 실행 (관리자)

**Linux/Mac:**
```bash
chmod +x run_internal_network.sh
./run_internal_network.sh
```

**Windows:**
```cmd
run_internal_network.bat
```

### 2. 서버 IP 주소 확인
스크립트 실행 후 표시되는 서버 IP 주소를 메모해두세요.
예: `192.168.1.100`

## 🌐 내부 네트워크 접속 방법

### 사원들의 접속 방법

#### 1. 웹 브라우저에서 접속
- **API 서버**: `http://[서버IP]:8000`
- **스웨거 문서**: `http://[서버IP]:8000/docs`
- **뷰 화면**: `http://[서버IP]:8000/ai-analytics-view`
- **헬스체크**: `http://[서버IP]:8000/health`

#### 2. 모바일 기기에서 접속
- 같은 와이파이 네트워크에 연결
- 브라우저에서 `http://[서버IP]:8000/health` 접속

#### 3. 다른 컴퓨터에서 접속
- 같은 랜선 네트워크에 연결
- 브라우저에서 `http://[서버IP]:8000/health` 접속

## 🔧 네트워크 설정 확인

### Windows 방화벽 설정
```cmd
# 8000번 포트 허용
netsh advfirewall firewall add rule name="AI Analytics API Internal" dir=in action=allow protocol=TCP localport=8000

# 방화벽 규칙 확인
netsh advfirewall firewall show rule name="AI Analytics API Internal"
```

### Linux 방화벽 설정
```bash
# UFW 사용 시
sudo ufw allow 8000

# iptables 사용 시
sudo iptables -A INPUT -p tcp --dport 8000 -j ACCEPT
```

## 📱 테스트 시나리오

### 시나리오 1: 기본 연결 테스트
1. 서버에서 서비스 시작
2. 다른 컴퓨터에서 `http://[서버IP]:8000/health` 접속
3. `{"status": "ok"}` 응답 확인

### 시나리오 2: API 기능 테스트
1. 스웨거 문서 접속: `http://[서버IP]:8000/docs`
2. API 엔드포인트 테스트
3. 응답 확인

### 시나리오 3: 뷰 화면 테스트
1. 뷰 화면 접속: `http://[서버IP]:8000/ai-analytics-view`
2. 기업 이슈 분석 기능 테스트
3. 챗봇 기능 테스트

## 🔍 문제 해결

### 문제 1: 연결이 안 됨
**확인사항:**
- 서버 IP 주소가 올바른지 확인
- 8000번 포트가 열려있는지 확인
- 같은 네트워크에 연결되어 있는지 확인

**해결방법:**
```bash
# 서버에서 포트 리스닝 확인
netstat -an | grep 8000

# 클라이언트에서 연결 테스트
telnet [서버IP] 8000
```

### 문제 2: 방화벽 차단
**해결방법:**
```cmd
# Windows
netsh advfirewall firewall add rule name="AI Analytics API Internal" dir=in action=allow protocol=TCP localport=8000

# Linux
sudo ufw allow 8000
```

### 문제 3: 도커 컨테이너 문제
**해결방법:**
```bash
# 컨테이너 상태 확인
docker-compose ps

# 로그 확인
docker-compose logs -f ai-analytics-api

# 컨테이너 재시작
docker-compose restart ai-analytics-api
```

## 📊 네트워크 진단 도구

### 서버에서 확인
```bash
# 네트워크 인터페이스 확인
ip addr show

# 포트 리스닝 확인
netstat -tulpn | grep 8000

# 방화벽 상태 확인
ufw status  # Linux
netsh advfirewall show allprofiles  # Windows
```

### 클라이언트에서 확인
```bash
# 서버 연결 테스트
ping [서버IP]
telnet [서버IP] 8000

# 네트워크 경로 확인
traceroute [서버IP]  # Linux
tracert [서버IP]     # Windows
```

## 🛡️ 보안 고려사항

### 내부 네트워크 보안
- ✅ 내부 네트워크에서만 접근 가능
- ✅ 외부 인터넷에서는 접근 불가
- ✅ 회사 방화벽 정책 준수

### 추가 보안 설정 (선택사항)
```yaml
# docker-compose.yml에 추가
environment:
  - ALLOWED_HOSTS=192.168.1.0/24,10.0.0.0/8
```

## 📋 체크리스트

- [ ] 서버에서 도커 서비스 시작
- [ ] 서버 IP 주소 확인
- [ ] 8000번 포트 방화벽 허용
- [ ] 다른 컴퓨터에서 연결 테스트
- [ ] 모바일 기기에서 연결 테스트
- [ ] API 기능 테스트
- [ ] 뷰 화면 테스트

## 🆘 지원

문제가 발생하면 다음을 확인하세요:

1. **네트워크 연결**: 같은 네트워크에 연결되어 있는지
2. **IP 주소**: 올바른 서버 IP를 사용하고 있는지
3. **포트**: 8000번 포트가 열려있는지
4. **도커**: 컨테이너가 정상 실행 중인지
5. **로그**: 오류 메시지 확인

## 🔄 다음 단계

내부 네트워크 테스트가 완료되면:

1. **외부 접속 설정**: 필요시 외부 인터넷 접속 허용
2. **로드 밸런싱**: 여러 서버로 확장
3. **모니터링**: 서비스 상태 모니터링 도구 추가
4. **백업**: 정기적인 백업 설정
