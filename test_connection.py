#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
내부 네트워크 연결 테스트 스크립트
사원들이 서버에 연결할 수 있는지 테스트합니다.
"""

import requests
import sys
import time
from urllib.parse import urljoin

def test_connection(server_ip, port=8000):
    """서버 연결을 테스트합니다."""
    base_url = f"http://{server_ip}:{port}"
    
    print(f"🔍 서버 연결 테스트 중: {base_url}")
    print("=" * 50)
    
    # 1. 헬스체크 테스트
    print("1️⃣ 헬스체크 테스트...")
    try:
        response = requests.get(f"{base_url}/health", timeout=10)
        if response.status_code == 200:
            print(f"✅ 성공: {response.json()}")
        else:
            print(f"❌ 실패: HTTP {response.status_code}")
            return False
    except Exception as e:
        print(f"❌ 연결 실패: {e}")
        return False
    
    # 2. 루트 엔드포인트 테스트
    print("\n2️⃣ 루트 엔드포인트 테스트...")
    try:
        response = requests.get(base_url, timeout=10)
        if response.status_code == 200:
            print(f"✅ 성공: {response.json()}")
        else:
            print(f"❌ 실패: HTTP {response.status_code}")
    except Exception as e:
        print(f"❌ 연결 실패: {e}")
    
    # 3. 스웨거 문서 접근 테스트
    print("\n3️⃣ 스웨거 문서 접근 테스트...")
    try:
        response = requests.get(f"{base_url}/docs", timeout=10)
        if response.status_code == 200:
            print("✅ 성공: 스웨거 문서에 접근 가능")
        else:
            print(f"❌ 실패: HTTP {response.status_code}")
    except Exception as e:
        print(f"❌ 연결 실패: {e}")
    
    # 4. 뷰 화면 접근 테스트
    print("\n4️⃣ 뷰 화면 접근 테스트...")
    try:
        response = requests.get(f"{base_url}/ai-analytics-view", timeout=10)
        if response.status_code == 200:
            print("✅ 성공: 뷰 화면에 접근 가능")
        else:
            print(f"❌ 실패: HTTP {response.status_code}")
    except Exception as e:
        print(f"❌ 연결 실패: {e}")
    
    print("\n" + "=" * 50)
    print("🎉 모든 테스트가 완료되었습니다!")
    return True

def main():
    """메인 함수"""
    print("🏢 AI Analytics API - 내부 네트워크 연결 테스트")
    print("=" * 50)
    
    if len(sys.argv) != 2:
        print("사용법: python test_connection.py <서버IP>")
        print("예시: python test_connection.py 192.168.1.100")
        sys.exit(1)
    
    server_ip = sys.argv[1]
    
    # IP 주소 형식 검증 (간단한 검증)
    if not server_ip.replace('.', '').isdigit():
        print("❌ 잘못된 IP 주소 형식입니다.")
        sys.exit(1)
    
    print(f"📍 테스트 대상 서버: {server_ip}")
    print(f"⏰ 테스트 시작 시간: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print()
    
    # 연결 테스트 실행
    success = test_connection(server_ip)
    
    if success:
        print("\n🎯 테스트 결과: 서버에 정상적으로 연결되었습니다!")
        print(f"📱 이제 브라우저에서 다음 URL로 접속할 수 있습니다:")
        print(f"   - 뷰 화면: http://{server_ip}:8000/ai-analytics-view")
        print(f"   - 스웨거: http://{server_ip}:8000/docs")
        print(f"   - API: http://{server_ip}:8000")
    else:
        print("\n❌ 테스트 결과: 서버 연결에 실패했습니다.")
        print("🔍 다음 사항을 확인해주세요:")
        print("   1. 서버 IP 주소가 올바른지 확인")
        print("   2. 서버에서 도커 서비스가 실행 중인지 확인")
        print("   3. 8000번 포트가 열려있는지 확인")
        print("   4. 같은 네트워크에 연결되어 있는지 확인")
        sys.exit(1)

if __name__ == "__main__":
    main()
