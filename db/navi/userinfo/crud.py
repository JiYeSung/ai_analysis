import os
import mysql.connector
from flask import jsonify
from datetime import datetime  # 날짜 처리를 위해 추가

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


