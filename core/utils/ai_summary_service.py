# -*- coding: utf-8 -*-
from flask import request, jsonify
import os
from dotenv import load_dotenv
from module import get_compress_gpt4o_response
import logging
import psutil  # 상단 import에 추가
import jwt
from collections.abc import Iterable

# 현재 파일의 디렉토리를 기준으로 최상위 경로 추가
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
import redis
# 로그 관리
from log_helper import get_logger
# Redis 연결
redis_conn = redis.StrictRedis(host="localhost", port=6379, db=0, decode_responses=True)
# 로깅 설정
logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)
handler = logging.FileHandler('indexer.log', encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger.addHandler(handler)
# 운영 환경 여부 확인
flask_env = os.getenv("FLASK_ENV", "development")  # 기본값은 'development'
load_dotenv()
open_key = os.getenv("OPENAI_API_KEY")
swagger_id = os.getenv("SWAGGER_ID")
swagger_pwd = os.getenv("SWAGGER_PWD")
nomal_secret_key = os.getenv("NOMAL_SECRET_KEY")

# log 관리
stt_success_logger = get_logger("stt_success.log")
stt_error_logger = get_logger("stt_error.log")
gpt_json_error_logger = get_logger("gpt_json_error.log")
gpt_timeover_logger = get_logger("gpt_timeover_issue.log")  # ⏱️ 시간 초과 전용
def safe_to_list(obj):
    # 문자열 또는 바이트는 리스트로 감싸기
    if isinstance(obj, (str, bytes)):
        return [obj]
    
    # 이미 리스트면 그대로 반환
    if isinstance(obj, list):
        return obj

    # 그 외 iterable이면 list로 감싸기 (dict 제외)
    if isinstance(obj, Iterable) and not isinstance(obj, dict):
        return list(obj)
    
    # 나머지는 그냥 리스트로 감싸기
    return [obj]
# ✅ 서버가 안정적인지 판단하는 함수
def is_server_stable(cpu_threshold=85, memory_threshold=85):
    cpu = psutil.cpu_percent(interval=0.5)
    print("cpu", cpu)
    mem = psutil.virtual_memory().percent
    return cpu < cpu_threshold and mem < memory_threshold
import time
def overload_action(payload):
  
    redis_conn.rpush("talk_queue", payload)
    logger.info(f"🚀 리소스 과부하 → Redis에 저장: {payload}")

    # 최대 30초 동안 대기하면서 안정되면 직접 꺼내서 처리
    for _ in range(30):  # 30초간 시도
        if is_server_stable():
            # queue 순서를 지키기 위해 처음부터 끝까지 스캔
            queue_items = redis_conn.lrange("talk_queue", 0, -1)
            for i, item in enumerate(queue_items):
                if item == payload:
                    popped = redis_conn.lindex("talk_queue", i)
                    redis_conn.lrem("talk_queue", 1, popped)
                    uid, q = popped.split("||", 1)

                    # ✅ 리소스 여유 → 즉시 처리
                    response = get_compress_gpt4o_response("long", q, open_key)
                    logger.debug(f"📢 GPT 요약 응답 (long): {response}")

                    if isinstance(response, dict) and "error" in response:
                        return jsonify({"error": response["error"]}), 500  # GPT 요약 실패 시 처리
                    # keyword = get_compress_gpt4o_response("keyword", q, open_key)
                    # logger.debug(f"📢 GPT 키워드 추출 응답: {keyword}")

                    # if isinstance(keyword, dict) and "error" in keyword:
                    #     return jsonify({"error": keyword["error"]}), 500  # 키워드 추출 실패 시 처리

                    return jsonify({
                        "status": "yes",
                        "result": safe_to_list(response)
                    }), 200
        time.sleep(1)
    redis_conn.lrem("talk_queue", 1, payload)  # 🔥 해당 payload 삭제
    # 30초 기다렸지만 안정화 안 되었을 경우
    return jsonify({
        "status": "overload",
        "message": "서버가 여전히 과부하 상태입니다. 잠시 후 다시 시도해주세요."
    }), 429   
# ✅ STT 요청 처리 라우트
def summarize_transcript(text: str, trans_result_lang: str, user_id: str = "test_user") -> dict:
    """
    내부에서 직접 호출 가능한 순수 요약 함수.
    Flask request 객체를 사용하지 않음.
    """
    import time
    start_time = time.time()
    print("text", text)
    # 유효한 사용자 ID 확인
    if not text:
        return [{
                "섹션": [{"내용": [], "제목": ""}],
                "제목": ""
            }]

    # if len(text) < 1000:
    #     stt_success_logger.info(f"[SHORT_INPUT] user_id={user_id} | preview={text[:50]}...")
    #     return [{
    #             "섹션": [{"내용": [], "제목": ""}],
    #             "제목": ""
    #         }]

    cpu = psutil.cpu_percent(interval=0.5)
    mem = psutil.virtual_memory().percent
    logger.debug(f"📢 CPU: {cpu}% | 메모리: {mem}%")

    if cpu > 90 or mem > 90:
        # 내부 로직에서 overload일 경우 summary skip or placeholder 반환
        logger.warning(f"[OVERLOAD] CPU: {cpu}% | MEM: {mem}% → 요약 생략")
        return {
            "status": "overload",
            "keyword": [],
            "result": []
        }

    # GPT 요약
    response = get_compress_gpt4o_response("long", text, trans_result_lang, open_key)
    if isinstance(response, dict) and "error" in response:
        raise RuntimeError(f"GPT 요약 실패: {response['error']}")
    logger.debug(f"📢response 추출 응답: {response}")

    elapsed = round(time.time() - start_time, 2)
    if elapsed > 30:
        gpt_timeover_logger.warning(f"[TIMEOVER] user_id={user_id} | elapsed={elapsed}s")

    stt_success_logger.info(f"[SUMMARY_SUCCESS] user_id={user_id} | elapsed={elapsed}s")

    return safe_to_list(response)
