import os
import mysql.connector
from flask import jsonify
from datetime import datetime  # 날짜 처리를 위해 추가
import re  # 정규표현식을 위해 추가

# 기업명 정형화 함수
def normalize_company_name(company_name):
    """기업명에서 법인 형태 표기 등을 제거하고 정형화"""
    if not company_name:
        return ""
    
    # 법인 형태 표기 제거 (괄호 포함)
    patterns_to_remove = [
        r'\s*\(주\)', r'\s*\(유\)', r'\s*\(합\)', r'\s*\(협\)', r'\s*\(재\)',
        r'\s*㈜', r'\s*㈐', r'\s*㈑', r'\s*㈒', r'\s*㈓',
        r'\s*주식회사', r'\s*유한회사', r'\s*합자회사', r'\s*협회', r'\s*재단',
        r'\s*공사', r'\s*공단', r'\s*기관', r'\s*센터', r'\s*연구소'
    ]
    
    normalized = company_name
    for pattern in patterns_to_remove:
        normalized = re.sub(pattern, '', normalized, flags=re.IGNORECASE)
    
    # 앞뒤 공백 제거 및 연속 공백을 단일 공백으로
    normalized = re.sub(r'\s+', ' ', normalized.strip())
    
    return normalized

# DB 연결 함수
def connect_db():
    return mysql.connector.connect(
        host=os.getenv("NICE_DB_HOST"),
        user=os.getenv("NICE_DB_USER"),
        password=os.getenv("NICE_DB_PWD"),
        database=os.getenv("AINOTE_DB_DATABASE"),
        charset="utf8mb4",
        collation="utf8mb4_general_ci"
    )

def get_user_basic_info(user_idx):
    conn = connect_db()
    cursor = conn.cursor(dictionary=True)
    try:
        query = """
        SELECT userName, lunarSolar, ampm, hourBirth, minuteBirth, realName, birthday, gender, bloodType, sajuCount
        FROM user_info
        WHERE userIdx = %s AND userStatus = '1'
        """
        cursor.execute(query, (user_idx,))
        result = cursor.fetchone()
        return result  # dict 형태: {'userName': ..., 'realName': ...}
    except Exception as e:
        print(f"❌ 사용자 정보 조회 실패: {e}")
        return None
    finally:
        cursor.close()
        conn.close()

def update_user_saju_info(user_idx, saju_data):
    conn = connect_db()
    cursor = conn.cursor(dictionary=True)
    try:
        update_query = """
        UPDATE user_info SET
            lunarSolar = %s,
            ampm = %s,
            hourBirth = %s,
            minuteBirth = %s,
            realName = %s,
            birthday = %s,
            gender = %s,
            bloodType = %s,
            sajuCount = IF(sajuCount < 3, sajuCount + 1, 3),
            modifyDate = NOW()
        WHERE userIdx = %s AND userStatus = '1'
        """
        cursor.execute(update_query, (
            saju_data["lunarSolar"],
            saju_data["ampm"],
            saju_data["hourBirth"],
            saju_data["minuteBirth"],
            saju_data["realName"],
            saju_data["birthday"],
            saju_data["gender"],
            saju_data["bloodType"],
            user_idx
        ))
        conn.commit()
        return True
    except Exception as e:
        conn.rollback()
        print(f"❌ 사용자 사주 정보 업데이트 실패: {e}")
        return False
    finally:
        cursor.close()
        conn.close()

def get_biz_basic_info(biz_phone):
    conn = connect_db()
    cursor = conn.cursor(dictionary=True)
    try:
        query = """
        SELECT userName, lunarSolar, ampm, hourBirth, minuteBirth, realName, birthday, gender, bloodType, sajuCount
        FROM user_info
        WHERE userPhone = %s AND userStatus = '1'
        """
        cursor.execute(query, (biz_phone,))
        result = cursor.fetchone()
        return result  # dict 형태: {'userName': ..., 'realName': ...}
    except Exception as e:
        print(f"❌ 사용자 정보 조회 실패: {e}")
        return None
    finally:
        cursor.close()
        conn.close()

def get_biz_card_info(biz_card_idx):
    """bizCardIdx로 명함 정보 조회 (회사명, 직책, 업종, 이름 등) - linkBizCardIdx fallback 포함"""
    conn = connect_db()
    cursor = conn.cursor(dictionary=True)
    try:
        # 1차 조회: 직접 bizCardIdx로 조회 (linkBizCardIdx도 함께 가져옴)
        query = """
        SELECT 
            bci.bizCardIdx,
            bci.bizCardName as name,
            bci.bizCardCmpName as company,
            bci.bizCardLevel as position,
            ci.KSIC10_BZC_NM as industry,
            bci.cmpIdx,
            bci.linkBizCardIdx,
            ci.mgr_nm as ceo_name
        FROM biz_card_info bci
        LEFT JOIN company_info.cmp_info ci ON bci.cmpIdx = ci.cmpIdx
        WHERE bci.bizCardIdx = %s
        """
        cursor.execute(query, (biz_card_idx,))
        result = cursor.fetchone()
        
        # 1차 조회에서 데이터가 없고 linkBizCardIdx가 있다면 2차 조회
        if (not result or (result and (not result.get('name') or not result.get('company')))) and biz_card_idx:
            print(f"⚠️ 1차 조회 실패 또는 필수 정보 누락: bizCardIdx={biz_card_idx}, linkBizCardIdx로 2차 조회 시도")
            
            # 먼저 해당 bizCardIdx 행에서 linkBizCardIdx 값만 조회
            find_link_query = """
            SELECT linkBizCardIdx 
            FROM biz_card_info 
            WHERE bizCardIdx = %s AND linkBizCardIdx IS NOT NULL
            """
            cursor.execute(find_link_query, (biz_card_idx,))
            link_result = cursor.fetchone()
            
            if link_result and link_result.get('linkBizCardIdx'):
                link_biz_card_idx = link_result['linkBizCardIdx']
                print(f"🔗 linkBizCardIdx 발견: {link_biz_card_idx}")
                
                # linkBizCardIdx 값으로 다른 행 조회
                link_query = """
                SELECT 
                    bci.bizCardIdx,
                    bci.bizCardName as name,
                    bci.bizCardCmpName as company,
                    bci.bizCardLevel as position,
                    ci.KSIC10_BZC_NM as industry,
                    bci.cmpIdx,
                    bci.linkBizCardIdx,
                    ci.mgr_nm as ceo_name
                FROM biz_card_info bci
                LEFT JOIN company_info.cmp_info ci ON bci.cmpIdx = ci.cmpIdx
                WHERE bci.bizCardIdx = %s
                """
                cursor.execute(link_query, (link_biz_card_idx,))
                result = cursor.fetchone()
                
                if result:
                    print(f"✅ 2차 조회 성공: linkBizCardIdx={link_biz_card_idx}")
                    result['is_linked'] = True  # 연결된 명함임을 표시
                    result['original_biz_card_idx'] = biz_card_idx  # 원본 bizCardIdx 보존
                    result['linked_from_biz_card_idx'] = link_biz_card_idx  # 연결된 명함의 bizCardIdx
                else:
                    print(f"❌ 2차 조회도 실패: linkBizCardIdx={link_biz_card_idx}")
            else:
                print(f"❌ linkBizCardIdx가 없음: bizCardIdx={biz_card_idx}")
        
        if result:
            # 기업명 정형화
            if result.get('company'):
                result['company'] = normalize_company_name(result['company'])
                result['company_original'] = result.get('company')  # 원본 기업명 보존
            
            # 디버깅을 위한 로그
            if result.get('is_linked'):
                print(f"✅ 명함 정보 조회 성공 (연결된 명함): bizCardIdx={biz_card_idx} → linkBizCardIdx={result.get('linked_from_biz_card_idx')}")
            else:
                print(f"✅ 명함 정보 조회 성공: bizCardIdx={biz_card_idx}")
            
            print(f"   - 이름: {result.get('name')}")
            print(f"   - 기업명(원본): {result.get('company_original', 'N/A')}")
            print(f"   - 기업명(정형화): {result.get('company')}")
            print(f"   - 직책: {result.get('position')}")
            print(f"   - 업종: {result.get('industry')}")
            print(f"   - CEO: {result.get('ceo_name', 'N/A')}")
            if result.get('is_linked'):
                print(f"   - 연결된 명함: {result.get('is_linked')}")
                print(f"   - 원본 bizCardIdx: {result.get('original_biz_card_idx')}")
                print(f"   - 연결된 bizCardIdx: {result.get('linked_from_biz_card_idx')}")
        
        return result  # dict 형태: {'name': ..., 'company': ..., 'position': ..., 'industry': ...}
    except Exception as e:
        print(f"❌ 명함 정보 조회 실패: {e}")
        return None
    finally:
        cursor.close()
        conn.close()




