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
def get_compat_result(user_idx, bizcard_idx):
    conn = connect_db()
    cursor = conn.cursor(dictionary=True)
    try:
        query = """
        SELECT answer, sajuSource
        FROM ai_compat
        WHERE userIdx = %s AND bizcardIdx = %s
        ORDER BY regDate DESC
        LIMIT 1
        """
        cursor.execute(query, (user_idx, bizcard_idx))
        result = cursor.fetchone()
        return result  # dict 또는 None
    except Exception as e:
        print(f"❌ 궁합 결과 조회 실패: {e}")
        return None
    finally:
        cursor.close()
        conn.close()

def upsert_ai_compat(data):
    conn = connect_db()
    cursor = conn.cursor(dictionary=True)
    try:
        # 존재 여부 확인
        select_query = """
        SELECT compatIdx FROM ai_compat
        WHERE userIdx = %s AND bizcardIdx = %s AND gyear = %s
        """
        cursor.execute(select_query, (
            data["userIdx"], data["bizcardIdx"], data["gyear"]
        ))
        existing = cursor.fetchone()

        if existing:
            # UPDATE
            update_query = """
            UPDATE ai_compat
            SET question = %s, answer = %s, regDate = NOW(), sajuSource = %s
            WHERE compatIdx = %s
            """
            cursor.execute(update_query, (
                data["question"], data["answer"], data["sajuSource"], existing["compatIdx"]
            ))
        else:
            # INSERT
            insert_query = """
            INSERT INTO ai_compat (
                userIdx, bizcardIdx, question, answer, regDate, gyear, sajuSource
            ) VALUES (%s, %s, %s, %s, NOW(), %s, %s)
            """
            cursor.execute(insert_query, (
                data["userIdx"], data["bizcardIdx"], data["question"],
                data["answer"], data["gyear"], data["sajuSource"]
            ))

        conn.commit()
        return True
    except Exception as e:
        conn.rollback()
        print(f"❌ ai_compat 저장 실패: {e}")
        return False
    finally:
        cursor.close()
        conn.close()