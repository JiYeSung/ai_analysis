import os
import psycopg2
from dotenv import load_dotenv
# 환경 변수 로드
load_dotenv()
def connect_db():
    return psycopg2.connect(
        host=os.getenv("SEZIA_DB_HOST"),
        port=os.getenv("SEZIA_DB_PORT", 15432),
        user=os.getenv("SEZIA_DB_USER"),
        password=os.getenv("SEZIA_DB_PASSWORD"),
        dbname=os.getenv("SEZIA_DB_DATABASE")
    )

try:
    conn = connect_db()
    cursor = conn.cursor()
    cursor.execute("SELECT version();")  # PostgreSQL 버전 확인
    version = cursor.fetchone()
    print("✅ PostgreSQL 연결 성공:", version[0])

    cursor.execute("SELECT NOW();")  # 현재 시간도 확인
    now = cursor.fetchone()
    print("🕒 현재 시간:", now[0])

    cursor.close()
    conn.close()

except Exception as e:
    print("❌ PostgreSQL 연결 실패:", e)
