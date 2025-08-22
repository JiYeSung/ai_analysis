#!/usr/bin/env python3
"""
테스트용 JWT 토큰 생성 스크립트

이 스크립트는 ai_analytics.py API를 테스트하기 위한 JWT 토큰을 생성합니다.
"""

import jwt
import datetime
import argparse

def generate_test_jwt(user_idx: str = "test_user_123", secret_key: str = "test_secret_key"):
    """
    테스트용 JWT 토큰 생성
    
    Args:
        user_idx: 사용자 ID
        secret_key: JWT 서명용 비밀키
        
    Returns:
        str: 생성된 JWT 토큰
    """
    # 현재 시간
    now = datetime.datetime.utcnow()
    
    # JWT 페이로드
    payload = {
        "userIdx": user_idx,
        "iat": now,  # 발급 시간
                        "exp": now + datetime.timedelta(hours=4),  # 만료 시간 (4시간 후)
        "iss": "test_issuer",  # 발급자
        "aud": "test_audience"  # 대상
    }
    
    # JWT 토큰 생성
    token = jwt.encode(payload, secret_key, algorithm="HS256")
    
    return token

def main():
    parser = argparse.ArgumentParser(description="테스트용 JWT 토큰 생성")
    parser.add_argument("--user-id", default="test_user_123", help="사용자 ID (기본값: test_user_123)")
    parser.add_argument("--secret", default="test_secret_key", help="JWT 서명용 비밀키 (기본값: test_secret_key)")
    
    args = parser.parse_args()
    
    # JWT 토큰 생성
    token = generate_test_jwt(args.user_id, args.secret)
    
    print("=" * 60)
    print("테스트용 JWT 토큰이 생성되었습니다!")
    print("=" * 60)
    print(f"User ID: {args.user_id}")
    print(f"Secret Key: {args.secret}")
    print(f"JWT Token: {token}")
    print("=" * 60)
    print("\n사용 방법:")
    print("1. Swagger UI에서 'Authorize' 버튼 클릭")
    print("2. User-Api-Key 필드에 위 JWT 토큰 입력")
    print("3. 'Authorize' 클릭하여 인증 완료")
    print("4. 이제 API 테스트 가능")
    print("\n또는 HTTP 헤더에 직접 추가:")
    print(f"User-Api-Key: {token}")
    print("=" * 60)

if __name__ == "__main__":
    main()
