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

import json

def create_ainote(user_idx, title, summeryStatus, audioPath, startTime=None, keywords=None):
    """ai_note 테이블에 새로운 노트를 생성하고 recordIdx 반환"""
    conn = connect_db()
    cursor = conn.cursor(dictionary=True)

    try:
        conn.start_transaction()

        if isinstance(keywords, list):
            keywords = json.dumps(keywords, ensure_ascii=False)

        insert_query = """
        INSERT INTO ai_note (
            userIdx, startTime, title, summeryStatus, audioPath, regDate, createUser, updateUser, keywordList
        ) VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP, %s, %s, %s)
        """
        cursor.execute(insert_query, (
            user_idx,
            startTime,
            title,
            summeryStatus,
            audioPath,
            user_idx,
            user_idx,
            keywords
        ))

        record_idx = cursor.lastrowid
        conn.commit()
        return record_idx

    except Exception as e:
        conn.rollback()
        print(f"[❌ create_ainote error] {e}")
        return None

    finally:
        cursor.close()
        conn.close()
def update_ainote_summary(record_idx, summary_results, status='1', end_time=None):
    """
    ai_note 테이블의 summeryResults 컬럼에 요약 결과 저장,
    summeryStatus를 '1'(완료)로 업데이트.
    """
    conn = connect_db()
    cursor = conn.cursor()

    try:
        conn.start_transaction()

        # dict/list → JSON 문자열로 변환
        if isinstance(summary_results, (dict, list)):
            summary_json = json.dumps(summary_results, ensure_ascii=False)
        else:
            summary_json = summary_results  # 문자열이면 그대로

        update_query = """
        UPDATE ai_note
        SET summeryResults = %s,
            summeryStatus  = %s,
            endTime        = %s,
            modifyDate     = CURRENT_TIMESTAMP
        WHERE recordIdx = %s
        """
        cursor.execute(update_query, (
            summary_json,
            status,
            end_time,
            record_idx
        ))
        conn.commit()

    except Exception as e:
        conn.rollback()
        print(f"[❌ update_ainote_summary error] {e}")
        raise

    finally:
        cursor.close()
        conn.close()

__all__ = ["create_ainote", "update_ainote_summary"]
