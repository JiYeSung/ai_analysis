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

def create_saju(user_idx, query, ai_script):
    """노트 생성 후 삽입된 aiIdx 반환 및 fileName 업데이트 (트랜잭션 적용)"""
    print(user_idx, query, ai_script)
    conn = connect_db()
    cursor = conn.cursor(dictionary=True)

    try:
        print("이부분 시도하는 지 확인")
        conn.start_transaction()  # ✅ 트랜잭션 시작

        # 현재 날짜를 YYYYMMDD 형식으로 변환하여 기본 fileName 생성
        base_file_name = datetime.now().strftime("%Y%m%d")

        # ✅ 1. 데이터 추가 (INSERT INTO) - 임시 fileName 사용
        insert_query = """
        INSERT INTO ainote (userIdx, fileName, aiSummary, aiScript, regDate)
        VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP)
        """
        cursor.execute(insert_query, (user_idx, base_file_name, ai_script, ai_script))
        aiIdx = cursor.lastrowid  # 삽입된 데이터의 PK (aiIdx) 가져오기

        # ✅ 2. aiIdx를 포함한 fileName 생성 (`YYYYMMDD_aiIdx`)
        final_file_name = f"{base_file_name}_{aiIdx}"

        # ✅ 3. fileName 업데이트
        update_query = "UPDATE ainote SET fileName = %s WHERE aiIdx = %s"
        cursor.execute(update_query, (final_file_name, aiIdx))

        conn.commit()  # ✅ 모든 작업을 안전하게 저장 (트랜잭션 커밋)
        return aiIdx  # ✅ aiIdx 반환

    except Exception as e:
        conn.rollback()  # ❌ 오류 발생 시 전체 작업 롤백
        return None

    finally:
        cursor.close()
        conn.close()

import json

def update_saju(aiIdx, aiSummary):
    """JSON 데이터를 TEXT 형태로 변환하여 aiSummary와 docProgress를 함께 업데이트"""
    conn = connect_db()
    cursor = conn.cursor(dictionary=True)

    try:
        json_summary = json.dumps(aiSummary, ensure_ascii=False)  # JSON을 문자열로 변환

        # ✅ aiSummary와 docProgress(=1) 동시에 업데이트
        update_query = """
        UPDATE ainote 
        SET aiSummary = %s, docProgress = '1' 
        WHERE aiIdx = %s
        """
        cursor.execute(update_query, (json_summary, aiIdx))
        conn.commit()
        return True  # ✅ 업데이트 성공

    except Exception as e:
        conn.rollback()  # ❌ 오류 발생 시 롤백
        return False  # ❌ 업데이트 실패

    finally:
        cursor.close()
        conn.close()
from datetime import datetime

def get_or_update_saju_post(user_idx, saju_type, birth, saju_text):
    try:
        conn = connect_db()
        cursor = conn.cursor(dictionary=True)

        if saju_type == "D":
            today_str = datetime.now().strftime('%Y%m%d')  # "20250512" 형식
        elif saju_type == "M":
            today_str = datetime.now().strftime('%Y%m')
        elif saju_type == "Y":
            today_str = datetime.now().strftime('%Y')
        else:
            today_str = birth
        
        # 1. 존재 여부 확인
        select_query = """
        SELECT sajuIdx
        FROM ai_saju
        WHERE userIdx = %s AND sajuType = %s
        """
        cursor.execute(select_query, (user_idx, saju_type))
        result = cursor.fetchone()

        if result:
            # 2. UPDATE
            update_query = """
            UPDATE ai_saju
            SET sajuText = %s, regDate = NOW(), sajuDate = %s
            WHERE sajuIdx = %s
            """
            cursor.execute(update_query, (
                json.dumps(saju_text, ensure_ascii=False),
                today_str,
                result["sajuIdx"]
            ))
            message = "업데이트 완료"
        else:
            # 3. INSERT
            insert_query = """
            INSERT INTO ai_saju (userIdx, sajuType, sajuText, regDate, sajuDate)
            VALUES (%s, %s, %s, NOW(), %s)
            """
            cursor.execute(insert_query, (
                user_idx,
                saju_type,
                json.dumps(saju_text, ensure_ascii=False),
                today_str
            ))
            message = "신규 저장 완료"

        conn.commit()
        return {"status": "yes", "message": message}, 200

    except Exception as e:
        conn.rollback()
        return {"status": "error", "message": str(e)}, 500

    finally:
        cursor.close()
        conn.close()

__all__ = ["create_saju", "update_saju", "get_saju_post"]
