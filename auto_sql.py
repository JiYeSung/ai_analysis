from dotenv import load_dotenv
import mysql.connector
import requests
import os
import logging
import time
import json
import re
from flask import Flask, request, jsonify, Response
from module import get_sql_gpt4o_response
# 로깅 설정
logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)
handler = logging.FileHandler('indexer.log', encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger.addHandler(handler)

# 환경 변수 로드
env_path = "C:/Users/junhe/smart_market_service_demo/.env"  # .env 파일의 절대 경로 확인
load_dotenv(dotenv_path=env_path)

# OpenAI API 키 가져오기
open_key = os.getenv("OPENAI_API_KEY")

# Flask 앱 생성
app = Flask(__name__)

# MySQL 데이터베이스 연결 함수
def connect_db():
    return mysql.connector.connect(
        host=os.getenv("COMPANY_DB_HOST"),
        user=os.getenv("COMPANY_DB_USER"),
        password=os.getenv("COMPANY_DB_PWD"),
        database=os.getenv("COMPANY_DB_DATABASE"),
        charset="utf8mb4",
        collation="utf8mb4_general_ci"
    )

# 🔹 질문을 받아서 SQL 실행 후 응답
@app.route("/ask", methods=["POST"])
def ask():
    try:
        # 사용자의 질문 받기
        data = request.get_json()
        user_question = data.get("question", "")

        if not user_question:
            return jsonify({"error": "질문을 입력하세요"}), 400

        # AI를 이용해 SQL 쿼리 생성
        sql_query = get_sql_gpt4o_response(user_question, open_key)
        logger.info(f"Generated SQL: {sql_query}")

        # MySQL 연결 및 쿼리 실행
        conn = connect_db()
        cursor = conn.cursor()
        cursor.execute(sql_query)
        result = cursor.fetchall()

        # JSON 형태로 응답
        return jsonify({"question": user_question, "sql_query": sql_query, "result": result})

    except Exception as e:
        logger.error(f"Error: {str(e)}")
        return jsonify({"error": str(e)}), 500

    finally:
        cursor.close()
        conn.close()

# 서버 실행
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
