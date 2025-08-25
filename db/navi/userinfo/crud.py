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
        database="new_nvs",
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


