import os
import mysql.connector
from flask import Flask, request, jsonify

app = Flask(__name__)

# DB 연결 함수
def connect_db():
    return mysql.connector.connect(
        host=os.getenv("NICE_DB_HOST"),
        user=os.getenv("NICE_DB_USER"),
        password=os.getenv("NICE_DB_PWD"),
        database=os.getenv("NICE_DB_DATABASE"),
        charset="utf8mb4",
        collation="utf8mb4_general_ci"
    )

def search_company(target):
    conn = connect_db()  # DB 연결
    cursor = conn.cursor(dictionary=True)  # 결과를 딕셔너리 형태로 반환

    try:
        # ✅ LIKE 검색 적용 (부분 문자열 검색 가능)
        query = "SELECT * FROM nice_company WHERE CMP_NM LIKE %s"
        like_pattern = f"%{target}%"  # LIKE 패턴 생성
        cursor.execute(query, (like_pattern,))  # 바인딩된 변수 전달
        
        companies = cursor.fetchall()  # 여러 개의 결과 가져오기

        if companies:
            return jsonify(companies)  # JSON 응답
        else:
            return jsonify({"message": "Company not found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        cursor.close()
        conn.close()  # 연결 닫기

__all__ = ["search_company"]