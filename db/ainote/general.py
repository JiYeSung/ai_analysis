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

def create_note(user_idx, query, ai_script):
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

def update_note_summary(aiIdx, aiSummary):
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
def get_all_info(user_idx):
    try:
        conn = connect_db()  # DB 연결
        cursor = conn.cursor(dictionary=True)

        # ✅ `userIdx`를 기준으로 데이터 조회
        select_query = """
        SELECT docProgress, fileName 
        FROM ainote 
        WHERE userIdx = %s
        """
        cursor.execute(select_query, (user_idx,))  # ✅ 튜플로 전달
        notes = cursor.fetchall()  # 여러 개의 결과 가져오기

        if not notes:
            return {"status": "no", "message": "해당 userIdx에 대한 데이터가 없습니다."}, 404

        return {"status": "yes", "result": notes}, 200

    except Exception as e:
        conn.rollback()  # ❌ 오류 발생 시 전체 작업 롤백
        return {"error": str(e)}, 500

    finally:
        cursor.close()
        conn.close()

def get_notes_post(user_idx, file_name):
    try:
        conn = connect_db()  # DB 연결
        cursor = conn.cursor(dictionary=True)

        # ✅ `userIdx`와 `fileName`을 기준으로 데이터 조회
        select_query = """
        SELECT aiSummary, aiScript 
        FROM ainote 
        WHERE userIdx = %s AND fileName = %s
        """
        cursor.execute(select_query, (user_idx, file_name))
        notes = cursor.fetchall()  # 여러 개의 결과 가져오기

        if not notes:
            return {"status": "no", "message": "해당 userIdx 및 fileName에 대한 데이터가 없습니다."}, 404

        # ✅ `aiSummary` 필드를 JSON 배열로 변환
        for note in notes:
            if isinstance(note["aiSummary"], str):  # 문자열인 경우
                try:
                    note["aiSummary"] = json.loads(note["aiSummary"])  # JSON 변환
                except json.JSONDecodeError:
                    note["aiSummary"] = []  # 변환 실패 시 빈 리스트 반환

        return {"status": "yes", "result": notes}, 200

    except Exception as e:
        conn.rollback()  # ❌ 오류 발생 시 전체 작업 롤백
        return {"error": str(e)}, 500

    finally:
        cursor.close()
        conn.close()

__all__ = ["create_note", "update_note_summary", "get_notes_post"]
