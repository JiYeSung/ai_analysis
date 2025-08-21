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
def get_saju_count_or_zero(bizCardIdx):
    conn = connect_db()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("SELECT sajuCount FROM biz_card_saju WHERE bizCardIdx = %s", (bizCardIdx,))
        result = cursor.fetchone()
        return result["sajuCount"] if result else 0

    except Exception as e:
        print(f"DB 조회 에러: {e}")
        return 0  # 오류 발생 시도 0으로 반환 (안정성 강화)

    finally:
        cursor.close()
        conn.close()

def upsert_biz_card_saju(user_data):
    conn = connect_db()
    cursor = conn.cursor(dictionary=True)
    try:
        # 데이터 존재 여부 확인
        cursor.execute("SELECT bizCardIdx FROM biz_card_saju WHERE bizCardIdx = %s", (user_data["bizCardIdx"],))
        existing = cursor.fetchone()

        if existing:
            # UPDATE
            cursor.execute("""
                UPDATE biz_card_saju SET
                    birthday = %s,
                    lunarSolar = %s,
                    ampm = %s,
                    hourBirth = %s,
                    minuteBirth = %s,
                    realName = %s,
                    gender = %s,
                    bloodType = %s,
                    sajuCount = IF(sajuCount < 3, sajuCount + 1, 3),
                    regDate = NOW()
                WHERE bizCardIdx = %s
            """, (
                user_data["birthday"], user_data["lunarSolar"], user_data["ampm"],
                user_data["hourBirth"], user_data["minuteBirth"], user_data["realName"],
                user_data["gender"], user_data["bloodType"], user_data["bizCardIdx"]
            ))

        else:
            # INSERT
            cursor.execute("""
                INSERT INTO biz_card_saju (
                    bizCardIdx, birthday, lunarSolar, ampm, hourBirth, minuteBirth,
                    realName, gender, bloodType, sajuCount, regDate
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 1, NOW())
            """, (
                user_data["bizCardIdx"], user_data["birthday"], user_data["lunarSolar"], user_data["ampm"],
                user_data["hourBirth"], user_data["minuteBirth"], user_data["realName"],
                user_data["gender"], user_data["bloodType"]
            ))

        conn.commit()
        return True
    except Exception as e:
        conn.rollback()
        print(f"❌ DB 저장 실패: {e}")
        return False
    finally:
        cursor.close()
        conn.close()
