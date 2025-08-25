#!/usr/bin/env python3
"""
AI Analytics DB 저장 기능 테스트 스크립트
"""

import os
import sys
import asyncio
from datetime import datetime

# 프로젝트 루트 디렉토리를 Python 경로에 추가
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from db.navi.ai_analytics.crud import (
    save_ai_analytics_result,
    insert_ai_prompt,
    upsert_ai_user_usage,
    get_owner_user_idx_from_biz_card,
    get_cmp_cd_from_biz_card
)

async def test_ai_analytics_db():
    """AI 분석 DB 저장 기능 테스트"""
    print("🚀 AI Analytics DB 저장 기능 테스트 시작")
    print("=" * 50)
    
    # 테스트 데이터
    test_user_idx = "test_user_123"
    test_biz_card_idx = 123
    test_prompt_type = "test_prompt"
    test_prompt_text = "테스트 프롬프트 내용입니다."
    
    try:
        print(f"📝 테스트 데이터:")
        print(f"   - userIdx: {test_user_idx}")
        print(f"   - bizCardIdx: {test_biz_card_idx}")
        print(f"   - promptType: {test_prompt_type}")
        print(f"   - promptText: {test_prompt_text}")
        print()
        
        # 1. 개별 함수 테스트
        print("1️⃣ 개별 함수 테스트")
        print("-" * 30)
        
        # 프롬프트 저장 테스트
        print("📊 프롬프트 저장 테스트...")
        prompt_result = insert_ai_prompt(test_prompt_type, test_prompt_text, test_user_idx)
        print(f"   결과: {'✅ 성공' if prompt_result else '❌ 실패'}")
        
        # 사용량 정보 저장/업데이트 테스트
        print("📈 사용량 정보 저장/업데이트 테스트...")
        usage_result = upsert_ai_user_usage(test_user_idx, test_biz_card_idx)
        print(f"   결과: {'✅ 성공' if usage_result else '❌ 실패'}")
        
        # 2. 통합 함수 테스트
        print("\n2️⃣ 통합 함수 테스트")
        print("-" * 30)
        
        print("🔄 통합 저장 테스트...")
        integrated_result = save_ai_analytics_result(
            prompt_type=test_prompt_type,
            prompt_text=test_prompt_text,
            user_idx=test_user_idx,
            biz_card_idx=test_biz_card_idx
        )
        print(f"   결과: {'✅ 성공' if integrated_result else '❌ 실패'}")
        
        # 3. 조회 함수 테스트
        print("\n3️⃣ 조회 함수 테스트")
        print("-" * 30)
        
        print("👤 ownerUserIdx 조회 테스트...")
        owner_idx = get_owner_user_idx_from_biz_card(test_biz_card_idx)
        print(f"   결과: {owner_idx if owner_idx else '❌ 조회 실패'}")
        
        print("🏢 CMP_CD 조회 테스트...")
        cmp_cd = get_cmp_cd_from_biz_card(test_biz_card_idx)
        print(f"   결과: {cmp_cd if cmp_cd else '❌ 조회 실패'}")
        
        print("\n" + "=" * 50)
        print("🎉 테스트 완료!")
        
        if all([prompt_result, usage_result, integrated_result]):
            print("✅ 모든 테스트가 성공했습니다!")
        else:
            print("⚠️  일부 테스트가 실패했습니다. 로그를 확인해주세요.")
            
    except Exception as e:
        print(f"\n❌ 테스트 중 오류 발생: {e}")
        import traceback
        traceback.print_exc()

def main():
    """메인 함수"""
    print("🔧 환경 변수 확인...")
    
    required_env_vars = [
        "NICE_DB_HOST",
        "NICE_DB_USER", 
        "NICE_DB_PWD"
    ]
    
    missing_vars = []
    for var in required_env_vars:
        if not os.getenv(var):
            missing_vars.append(var)
    
    if missing_vars:
        print(f"❌ 필요한 환경 변수가 설정되지 않았습니다: {', '.join(missing_vars)}")
        print("   환경 변수를 설정한 후 다시 실행해주세요.")
        return
    
    print("✅ 환경 변수 설정 완료")
    print("📊 naviseo DB에 연결하여 new_nvs_dev와 company_info 스키마를 사용합니다.")
    print()
    
    # 비동기 테스트 실행
    asyncio.run(test_ai_analytics_db())

if __name__ == "__main__":
    main()
