# -*- coding: utf-8 -*-
from flask import Flask, request, jsonify, Response, send_from_directory, render_template, session, redirect, url_for
import os
from dotenv import load_dotenv
from module import get_compress_gpt4o_response, get_keyword_gpt4o_response, get_fortune_telling_response, get_business_compatibility_response, get_fortune_telling_detail_response
import logging
from flask_swagger_ui import get_swaggerui_blueprint
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from nice_sql import search_company
import sys
import psutil  # 상단 import에 추가
import jwt
from collections.abc import Iterable
#리스트 폼 체크 포맷
from core.utils.check_list_formatter import safe_to_furtune_list, safe_to_furtune_detail_list

# 현재 파일의 디렉토리를 기준으로 최상위 경로 추가
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
from router.ainote.crud import navi_bp  # routes.py에서 Blueprint 가져오기
from router.mindhaven.ai_print import mind_bp  # routes.py에서 Blueprint 가져오기
from router.mindhaven.excel_management import mindexcel_bp  # routes.py에서 Blueprint 가져오기
from router.mindhaven.stt_mangement import mindstt_bp  # routes.py에서 Blueprint 가져오기
from router.daglo.stt_management import dagloctr_bp  # routes.py에서 Blueprint 가져오기
from router.navi.userinfo_management import naviuserinfo_bp  # routes.py에서 Blueprint 가져오기
from router.navi.aicompat_management import naviaicompat_bp  # routes.py에서 Blueprint 가져오기
from router.bexco.excel_management import bexcoexcel_bp  # routes.py에서 Blueprint 가져오기
import redis
import uuid  # 고유 ID 생성용
from flask_cors import CORS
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
# Flask 앱 생성 및 환경 변수 로드
app = Flask(__name__)
if flask_env == "development":
    CORS(app, resources={
        r"/*": {
            "origins": "*",
            "methods": ["GET", "POST", "PUT", "DELETE"],
            "allow_headers": ["Content-Type", "Authorization"],
            "supports_credentials": True,
        }
    })
else:
    CORS(app, resources={
        r"/*": {
            "origins": [
                "https://agentaiplatform.store",
                "http://localhost:3003",
                "http://3.35.200.253:3003",
                "http://localhost:18080",
                "https://mindhaven.co.kr",
                "https://nabs.kr",
                "http://43.200.217.239:3003",
                "https://mice.bizq.kr",
                "null"
            ],
            "methods": ["GET", "POST"],
            "allow_headers": ["Content-Type", "Authorization"],
            "supports_credentials": True,
        }
    })
    change_host = "wss://agentaiplatform.store"

load_dotenv()
# Blueprint 등록
app.register_blueprint(navi_bp)
app.register_blueprint(mind_bp)
app.register_blueprint(mindstt_bp)
app.register_blueprint(dagloctr_bp)
#마인드헤븐 엑셀 관리 
app.register_blueprint(mindexcel_bp)
# 나비서 유저정보 관리
app.register_blueprint(naviuserinfo_bp)
#AI 궁합 관리
app.register_blueprint(naviaicompat_bp)
#벡스코 엑셀 관리
app.register_blueprint(bexcoexcel_bp)
open_key = os.getenv("OPENAI_API_KEY")
swagger_id = os.getenv("SWAGGER_ID")
swagger_pwd = os.getenv("SWAGGER_PWD")
nomal_secret_key = os.getenv("NOMAL_SECRET_KEY")

# log 관리
stt_success_logger = get_logger("stt_success.log")
stt_error_logger = get_logger("stt_error.log")
gpt_json_error_logger = get_logger("gpt_json_error.log")
gpt_timeover_logger = get_logger("gpt_timeover_issue.log")  # ⏱️ 시간 초과 전용
# 📌 Swagger UI 설정
SWAGGER_URL = "/swagger"
API_URL = "/static/swagger.json"  # Swagger 문서 파일 경로

swagger_ui_blueprint = get_swaggerui_blueprint(
    SWAGGER_URL,
    API_URL,
    config={"app_name": "테스트 API"}
)
app.register_blueprint(swagger_ui_blueprint, url_prefix=SWAGGER_URL)

# 📌 Basic Auth 설정 (ID/PW 설정)
USERNAME = swagger_id  # 원하는 ID
PASSWORD = swagger_pwd  # 원하는 비밀번호

# 📌 Flask-Limiter 설정 (IP 기준으로 분당 30회 제한)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["30 per minute"]  # 기본 요청 제한
)
app.secret_key =nomal_secret_key

# 로그인 페이지 렌더링
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")

        if username == USERNAME and password == PASSWORD:
            session["authenticated"] = True
            return redirect("/index")
        else:
            return render_template("login.html", error="로그인 실패. 다시 시도해주세요.")

    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")

@app.route("/index")
def protected_index():
    if not session.get("authenticated"):
        return redirect("/login")
    return send_from_directory(os.path.join(app.root_path, "templates"), "index.html")
@app.route('/ai/diagnosis-modal')
def diagnosis_modal():
    counsel_id = request.args.get('counsel_id', '')
    print("counsel_id", counsel_id)
    return render_template(
      'ai_diagnosis_modal_page.html',
      counsel_id=counsel_id
    )
@app.before_request
def restrict_index_access():
    protected_paths = ["/index", "/templates/index.html"]
    if request.path in protected_paths and not session.get("authenticated"):
        return redirect("/login")

#리소스 사용량 체크에 따른 제한
@app.route("/system/status", methods=["GET"])
def system_status():
    memory = psutil.virtual_memory()
    cpu = psutil.cpu_percent(interval=0.5)

    return jsonify({
        "memory_percent": memory.percent,
        "cpu_percent": cpu
    }), 200
@app.route("/system/check_header", methods=["GET"])
def extract_user_id_from_header():
    token = request.headers.get("User-Api-Key")
    if not token:
        return jsonify({"error": "User-Api-Key 없음"}), 400
    try:
        decoded = jwt.decode(token, options={"verify_signature": False})  # 서명 무시
        user_id = decoded.get("userIdx")
        return jsonify({"user_id": user_id}), 200
    except Exception as e:
        print("JWT 파싱 오류:", e)
        return jsonify({"error": "JWT 파싱 실패"}), 400

def restrict_swagger():
    """Swagger에 접근할 때 ID/PW 인증 요구"""
    if request.path.startswith(SWAGGER_URL):  # Swagger UI 경로일 경우
        auth = request.authorization  # 인증 정보 가져오기
        if not auth or auth.username != USERNAME or auth.password != PASSWORD:
            return Response(
                "Swagger 접근 불가", 401,
                {"WWW-Authenticate": 'Basic realm="Login Required"'}
            )
@app.route("/rg/process-queued-task", methods=["GET"])
def process_one_from_queue():
    try:
        item = redis_conn.rpop("talk_queue")
        print("item", item)
        if not item:
            return jsonify({"message": "처리할 항목이 없습니다."}), 200
        # ✅ str 타입이 아닐 경우 처리
        if isinstance(item, bytes):
            item = item.decode("utf-8")

        user_id, query = item.split("||", 1)
        response = get_compress_gpt4o_response("long", query, "ko-KR", open_key)
        keyword = get_compress_gpt4o_response("keyword", query,  "ko-KR", open_key)

        return jsonify({
            "status": "processed",
            "user_id": user_id,
            "result": safe_to_list(response),
            "keyword": safe_to_list(keyword)
        }), 200

    except Exception as e:
        return jsonify({"error": f"처리 중 오류: {str(e)}"}), 500


@app.route("/rg/test-talk-stt", methods=["POST"])
@limiter.limit("30 per minute")  # ✅ IP당 분당 30회 제한
def test_talk_stt():
    try:
        print("📌 요청 헤더:", request.headers)
        data = request.get_json()
        query = data.get("text", "")
        if not query:
            return jsonify({"error": "질문을 입력하세요"}), 400

        response = get_compress_gpt4o_response("long",query, "ko-KR", open_key)
        logger.debug(f"📢 GPT 요약 응답: {response}")

        if isinstance(response, dict) and "error" in response:
            return jsonify({"error": response["error"]}), 500  # GPT 요약 실패 시 처리

        #keyword = get_compress_gpt4o_response("keyword" ,response, "ko-KR", open_key)

        # if isinstance(keyword, dict) and "error" in keyword:
        #     return jsonify({"error": keyword["error"]}), 500  # 키워드 추출 실패 시 처리

        return jsonify({
            "status": "yes",
            "result": response,
            #"keyword": keyword  # ✅ `keyowrd` → `keyword` 오타 수정
        }), 200

    except Exception as e:
        logger.error(f"❌ 요약 처리 중 오류 발생: {e}")
        return jsonify({"error": f"요청 처리 중 오류가 발생했습니다: {str(e)}"}), 500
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
                    response = get_compress_gpt4o_response("long", q, "ko-KR", open_key)
                    logger.debug(f"📢 GPT 요약 응답 (long): {response}")

                    if isinstance(response, dict) and "error" in response:
                        return jsonify({"error": response["error"]}), 500  # GPT 요약 실패 시 처리
                    # keyword = get_compress_gpt4o_response("keyword", q, "ko-KR", open_key)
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
@app.route("/rg/total-talk-stt", methods=["POST"])
@limiter.limit("30 per minute")
def redis_total_stt():
    start_time = time.time()
    try:
        cpu = psutil.cpu_percent(interval=0.5)
        mem = psutil.virtual_memory().percent
        data = request.get_json()
        query = data.get("text", "")
        token = request.headers.get("User-Api-Key")
        user_id = "test_user"

        if token:
            try:
                decoded = jwt.decode(token, options={"verify_signature": False}, algorithms=["HS256"])
                user_id = decoded.get("userIdx", "test_user")
            except Exception as e:
                logger.warning(f"JWT 파싱 실패: {e}")

        if not query:
            stt_error_logger.warning(f"[NO_QUERY] user_id={user_id}")
            return jsonify({"error": "질문을 입력하세요"}), 400
        # ✅ 1000자 이하일 경우, 고정된 빈 구조 반환
        if len(query) < 1000:
            stt_success_logger.info(f"[SHORT_INPUT] user_id={user_id} | query_preview={query[:50]}...")
            return jsonify({
                "status": "yes",
                "keyword": [{"내용": [], "제목": ""}],
                "result": [{
                    "섹션": [{"내용": [], "제목": ""}],
                    "제목": ""
                }]
            }), 200
        logger.debug(f"📢 CPU: {cpu}% | 메모리: {mem}%")

        payload = f"{user_id}||{query}"
        if cpu > 90 or mem > 90:
            return overload_action(payload)
        
        # ✅ 리소스 여유 → 즉시 처리
        response = get_compress_gpt4o_response("long", query, "ko-KR", open_key)
        logger.debug(f"📢 GPT 요약 응답 (long): {response}")

        if isinstance(response, dict) and "error" in response:
            stt_error_logger.error(f"[GPT_ERROR] user_id={user_id} | error={response['error']} | query={query[:100]}...")
            return jsonify({"error": response["error"]}), 500  # GPT 요약 실패 시 처리
        keyword = get_compress_gpt4o_response("keyword", query, "ko-KR", open_key)
        logger.debug(f"📢 GPT 키워드 추출 응답: {keyword}")

        if isinstance(keyword, dict) and "error" in keyword:
            return jsonify({"error": keyword["error"]}), 500  # 키워드 추출 실패 시 처리
        elapsed = round(time.time() - start_time, 2)

        if elapsed > 30:
            gpt_timeover_logger.warning(f"[TIMEOVER] user_id={user_id} | elapsed={elapsed}s | query={query[:100]}...")
        else:
            stt_success_logger.info(f"[SUCCESS] user_id={user_id} | elapsed={elapsed}s | result_preview={str(response)[:100]}")
        return jsonify({
            "status": "yes",
            "keyword": safe_to_list(keyword),
            "result": safe_to_list(response)
        }), 200

    except Exception as e:
        stt_error_logger.exception(f"[EXCEPTION] user_id={user_id} | error={str(e)}")
        return jsonify({"error": f"요청 처리 중 오류: {str(e)}"}), 500
from db.navi.aisaju.crud import get_or_update_saju_post # ✅ 추가된 함수 import
@app.route("/fortune-telling-response", methods=["POST"])
@limiter.limit("30 per minute")
def furtune_telling_result():
    start_time = time.time()
    try:
        cpu = psutil.cpu_percent(interval=0.5)
        mem = psutil.virtual_memory().percent
        data = request.get_json()
        birth = data.get("birthday", "")           # ex: "19910916"
        logger.debug(f"birth: {birth}")
        birth_type = data.get("lunarSolar", "")  # ex: "양력"
        logger.debug(f"birth_type: {birth_type}")
        am_pm = data.get("ampm", "")  # ex: "양력"
        logger.debug(f"am_pm: {am_pm}")
        hour_birth = data.get("hourBirth", "")  # ex: "1530" → 시간 해석 필요
        logger.debug(f"hour_birth: {hour_birth}")
        minute_birth = data.get("minuteBirth", "")  # ex: "30" → 분 해석 필요
        logger.debug(f"minute_birth: {minute_birth}")

        gender = data.get("gender", "")
        logger.debug(f"gender: {gender}")
        name = data.get("realName", "")
        logger.debug(f"name: {name}")
        fortune_type = data.get("type", "")     # 운세 종류
        logger.debug(f"fortune_type: {fortune_type}")
        blood_type = data.get("bloodType", "")
        logger.debug(f"blood_type: {blood_type}")
        token = request.headers.get("User-Api-Key")
        user_id = "test_user"

        if token:
            try:
                decoded = jwt.decode(token, options={"verify_signature": False}, algorithms=["HS256"])
                print("decoded", decoded)
                user_id = decoded.get("userIdx", "test_user")
            except Exception as e:
                logger.warning(f"JWT 파싱 실패: {e}")
        # 운세 종류에 따라 saju_type 설정
        if fortune_type == "오늘의 운세":
            saju_type = "D"
        elif fortune_type == "이달의 운세":
            saju_type = "M"
        elif fortune_type == "올해의 운세":
            saju_type = "Y"
        else:
            saju_type = "L"

        # 양력 음력 설정
        if birth_type == "1":
            birth_type_result = "양력"
        elif birth_type == "2": 
            birth_type_result = "음력"
        
        # 오전 오후 설정
        if am_pm == "A":
            am_pm_result = "오전"
        elif am_pm == "P":
            am_pm_result = "오후"
        logger.debug(f"gender===============================: {gender}")
        if gender == "M":
            gender_result = "남성"
        elif gender == "W":
            gender_result = "여성"
        print("saju_type", saju_type)
        print("birth_type_result", birth_type_result)
        
        # ✅ 날짜 변환: YYYYMMDD → YYYY-MM-DD
        if len(birth) == 8:
            result_birth = f"{birth[:4]}-{birth[4:6]}-{birth[6:]}"
        else:
            return jsonify({
                "status": 400,
                "result": ""
            }), 200


        birth_time_text = am_pm_result+" "+hour_birth+"시 "+minute_birth+"분"
        print("birth_time_text", birth_time_text)
        # ✅ 텍스트로 변환
        query = (
            f"생년월일: {result_birth}\n"
            f"양력/음력: {birth_type_result}\n"
            f"태어난 시각: {birth_time_text}\n"
            f"성별: {gender_result}\n"
            f"이름: {name}\n"
            f"운세 종류: {fortune_type}\n"
            f"혈액형: {blood_type}\n"
            f"운세 기준 날짜: {datetime.now().strftime('%Y-%m-%d')}"
        )
        logger.debug(f"query: {query}")
        logger.debug(f"📢 CPU: {cpu}% | 메모리: {mem}%")

        payload = f"{user_id}||{query}"
        if cpu > 90 or mem > 90:
            return overload_action(payload)
        # ✅ 리소스 여유 → 즉시 처리
        response = get_fortune_telling_response(saju_type, query, open_key)
        elapsed = round(time.time() - start_time, 2)
        logger.debug(f"📢 GPT 요약 응답 (long): {response}")
        
        if isinstance(response, dict) and "error" in response:
            stt_error_logger.error(f"[GPT_ERROR] fortune | user_id={user_id} | error={response['error']}")
            return jsonify({
                "status": 500,
                "result": ""
            }), 200

        result_response = safe_to_furtune_list(response)

        if elapsed > 20:
            gpt_timeover_logger.warning(f"[TIMEOVER] fortune | user_id={user_id} | elapsed={elapsed}s | query={query[:100]}...")
        else:
            stt_success_logger.info(f"[SUCCESS] fortune | user_id={user_id} | elapsed={elapsed}s")

        if result_response:
            try:
                get_or_update_saju_post(user_id, saju_type, birth, result_response)
            except Exception as e:
                logger.warning(f"⚠️ 운세 결과 DB 저장 실패: {e}")
        return jsonify({
            "status": 200,
            "result": result_response
        }), 200

    except Exception as e:
        logger.error(f"❌ STT 처리 중 오류: {e}")
        return jsonify({"error": f"요청 처리 중 오류: {str(e)}"}), 500    
    
@app.route("/fortune-telling-detail-response", methods=["POST"])
@limiter.limit("30 per minute")
def furtune_telling_detail_result():
    start_time = time.time()
    try:
        cpu = psutil.cpu_percent(interval=0.5)
        mem = psutil.virtual_memory().percent
        data = request.get_json()
        birth = data.get("birthday", "")           # ex: "19910916"
        logger.debug(f"birth: {birth}")
        birth_type = data.get("lunarSolar", "")  # ex: "양력"
        logger.debug(f"birth_type: {birth_type}")
        am_pm = data.get("ampm", "")  # ex: "양력"
        logger.debug(f"am_pm: {am_pm}")
        hour_birth = data.get("hourBirth", "")  # ex: "1530" → 시간 해석 필요
        logger.debug(f"hour_birth: {hour_birth}")
        minute_birth = data.get("minuteBirth", "")  # ex: "30" → 분 해석 필요
        logger.debug(f"minute_birth: {minute_birth}")

        gender = data.get("gender", "")
        logger.debug(f"gender: {gender}")
        name = data.get("realName", "")
        logger.debug(f"name: {name}")
        fortune_type = data.get("type", "")     # 운세 종류
        logger.debug(f"fortune_type: {fortune_type}")
        blood_type = data.get("bloodType", "")
        logger.debug(f"blood_type: {blood_type}")
        token = request.headers.get("User-Api-Key")
        user_id = "test_user"

        if token:
            try:
                decoded = jwt.decode(token, options={"verify_signature": False}, algorithms=["HS256"])
                print("decoded", decoded)
                user_id = decoded.get("userIdx", "test_user")
            except Exception as e:
                logger.warning(f"JWT 파싱 실패: {e}")
        # 운세 종류에 따라 saju_type 설정
        if fortune_type == "오늘의 운세":
            saju_type = "D"
        elif fortune_type == "이달의 운세":
            saju_type = "M"
        elif fortune_type == "올해의 운세":
            saju_type = "Y"
        else:
            saju_type = "L"

        # 양력 음력 설정
        if birth_type == "1":
            birth_type_result = "양력"
        elif birth_type == "2": 
            birth_type_result = "음력"
        
        # 오전 오후 설정
        if am_pm == "A":
            am_pm_result = "오전"
        elif am_pm == "P":
            am_pm_result = "오후"
        logger.debug(f"gender===============================: {gender}")
        if gender == "M":
            gender_result = "남성"
        elif gender == "W":
            gender_result = "여성"
        print("saju_type", saju_type)
        print("birth_type_result", birth_type_result)
        
        # ✅ 날짜 변환: YYYYMMDD → YYYY-MM-DD
        if len(birth) == 8:
            result_birth = f"{birth[:4]}-{birth[4:6]}-{birth[6:]}"
        else:
            return jsonify({
                "status": 400,
                "result": ""
            }), 200


        birth_time_text = am_pm_result+" "+hour_birth+"시 "+minute_birth+"분"
        print("birth_time_text", birth_time_text)
        # ✅ 텍스트로 변환
        query = (
            f"생년월일: {result_birth}\n"
            f"양력/음력: {birth_type_result}\n"
            f"태어난 시각: {birth_time_text}\n"
            f"성별: {gender_result}\n"
            f"이름: {name}\n"
            f"운세 종류: {fortune_type}\n"
            f"혈액형: {blood_type}\n"
            f"운세 기준 날짜: {datetime.now().strftime('%Y-%m-%d')}"
        )
        logger.debug(f"query: {query}")
        logger.debug(f"📢 CPU: {cpu}% | 메모리: {mem}%")

        payload = f"{user_id}||{query}"
        if cpu > 90 or mem > 90:
            return overload_action(payload)
        # ✅ 리소스 여유 → 즉시 처리
        response = get_fortune_telling_detail_response(saju_type, query, open_key)
        elapsed = round(time.time() - start_time, 2)
        logger.debug(f"📢 GPT 요약 응답 (long): {response}")
        
        if isinstance(response, dict) and "error" in response:
            stt_error_logger.error(f"[GPT_ERROR] fortune | user_id={user_id} | error={response['error']}")
            return jsonify({
                "status": 500,
                "result": ""
            }), 200

        result_response = safe_to_furtune_detail_list(saju_type, response)

        if elapsed > 20:
            gpt_timeover_logger.warning(f"[TIMEOVER] fortune | user_id={user_id} | elapsed={elapsed}s | query={query[:100]}...")
        else:
            stt_success_logger.info(f"[SUCCESS] fortune | user_id={user_id} | elapsed={elapsed}s")

        if result_response:
            try:
                get_or_update_saju_post(user_id, saju_type, birth, result_response)
            except Exception as e:
                logger.warning(f"⚠️ 운세 결과 DB 저장 실패: {e}")
        return jsonify({
            "status": 200,
            "result": result_response
        }), 200

    except Exception as e:
        logger.error(f"❌ STT 처리 중 오류: {e}")
        return jsonify({"error": f"요청 처리 중 오류: {str(e)}"}), 500    
    
from db.navi.bizcardsaju.crud import upsert_biz_card_saju # ✅ 추가된 함수 import
from db.navi.aicompat.crud import upsert_ai_compat # ✅ 추가된 함수 import
from db.navi.bizcardsaju.crud import get_saju_count_or_zero # ✅ 추가된 함수 import
from core.utils.user_formatter import format_user # ✅ 추가된 함수 import
# AI 궁합
@app.route("/business-compatibility-response", methods=["POST"])
@limiter.limit("30 per minute")
def business_compatibility_result():
    start_time = time.time()
    try:
        cpu = psutil.cpu_percent(interval=0.5)
        mem = psutil.virtual_memory().percent

        data = request.get_json()

        a = data.get("A", {})
        b = data.get("B", {})
        sajuSource = data.get("sajuSource", "")
        user_id = "test_user"
        token = request.headers.get("User-Api-Key")
        if token:
            try:
                decoded = jwt.decode(token, options={"verify_signature": False}, algorithms=["HS256"])
                print("decoded", decoded)
                user_id = decoded.get("userIdx", "test_user")
            except Exception as e:
                logger.warning(f"JWT 파싱 실패: {e}")

        query = format_user(a) + "\n" + format_user(b)
        logger.debug(f"query: {query}")
        logger.debug(f"📢 CPU: {cpu}% | 메모리: {mem}%")

        payload = f"{user_id}||{query}"
        if cpu > 90 or mem > 90:
            return overload_action(payload)
        # ✅ 리소스 여유 → 즉시 처리
        response = get_business_compatibility_response(query, open_key)
        elapsed = round(time.time() - start_time, 2)
        logger.debug(f"📢 GPT 요약 응답 (long): {response}")
        
        if isinstance(response, dict) and "error" in response:
            stt_error_logger.error(f"[GPT_ERROR] fortune | user_id={user_id} | error={response['error']}")
            return jsonify({
                "status": 500,
                "result": "",
                "sajuSource": "",
                "sajuCount": 0  # 기본값 0, 필요시 수정
            }), 200   

        result_response = safe_to_furtune_list(response)
        if result_response:
            b_bizCardIdx = b.get("bizIdx", "")
            b_birthday = b.get("birthday", "")
            b_lunarSolar = b.get("lunarSolar", "")
            b_ampm = b.get("ampm", "")
            b_hourBirth = b.get("hourBirth", "")
            b_minuteBirth = b.get("minuteBirth", "")
            b_realName = b.get("realName", "")
            b_gender = b.get("gender", "")
            b_bloodType = b.get("bloodType", "")
            person_data = {
                "bizCardIdx": int(b_bizCardIdx),  # ⚠️ 클라이언트가 반드시 보내줘야 함
                "birthday": b_birthday,
                "lunarSolar": b_lunarSolar,
                "ampm": b_ampm,
                "hourBirth": b_hourBirth,
                "minuteBirth": b_minuteBirth,
                "realName": b_realName,
                "gender": b_gender,
                "bloodType": b_bloodType
            }
            try:
                success = upsert_biz_card_saju(person_data)
                sajuCount = get_saju_count_or_zero(b_bizCardIdx)
                if not success:
                    logger.warning(f"⚠️ biz_card_saju 업데이트 실패: {person_data}")
                else:

                    compat_data = {
                        "userIdx": int(user_id),
                        "bizcardIdx": int(b_bizCardIdx),
                        "question": "",
                        "answer": json.dumps(result_response, ensure_ascii=False),
                        "gyear": str(datetime.now().year),
                        "sajuSource": sajuSource  # 또는 필요한 경우 0
                    }
                    compat_success = upsert_ai_compat(compat_data)
                    if not compat_success:
                        logger.warning(f"⚠️ ai_compat 저장 실패: {compat_data}")
            except Exception as e:
                logger.warning(f"⚠️ 운세 결과 DB 저장 실패: {e}")

        if elapsed > 20:
            gpt_timeover_logger.warning(f"[TIMEOVER] fortune | user_id={user_id} | elapsed={elapsed}s | query={query[:100]}...")
        else:
            stt_success_logger.info(f"[SUCCESS] fortune | user_id={user_id} | elapsed={elapsed}s")

        return jsonify({
            "status": 200,
            "result": result_response,
            "sajuSource": sajuSource,
            "sajuCount": sajuCount  # 결과 리스트의 길이
        }), 200   

    except Exception as e:
        logger.error(f"❌ STT 처리 중 오류: {e}")
        return jsonify({"error": f"요청 처리 중 오류: {str(e)}"}), 500    
    
@app.route("/rg/compress-ai-print", methods=["POST"])
@limiter.limit("30 per minute")  # ✅ IP당 분당 30회 제한
def compress_ai_print():
    try:
        print("📌 요청 헤더:", request.headers)
        data = request.get_json()
        query = data.get("text", "")
        type = data.get("type", "")
        if not query:
            return jsonify({"error": "질문을 입력하세요"}), 400
        if not type:
            return jsonify({"error": "타입입을 입력하세요"}), 400
        
        response = get_compress_gpt4o_response(type, query, "ko-KR", open_key)
            
        logger.debug(f"📢 GPT 요약 응답: {response}")

        if isinstance(response, dict) and "error" in response:
            return jsonify({"error": response["error"]}), 500  # GPT 요약 실패 시 처리

        return jsonify({
            "status": "yes",
            "result": response
            # "keyword": keyword  # ✅ `keyowrd` → `keyword` 오타 수정
        }), 200

    except Exception as e:
        logger.error(f"❌ 요약 처리 중 오류 발생: {e}")
        return jsonify({"error": f"요청 처리 중 오류가 발생했습니다: {str(e)}"}), 500

import json    
from datetime import datetime, timedelta
def convert_date(date_str):
    """텍스트 날짜를 YYYY-MM-DD 형식으로 변환"""
    today = datetime.today()
    
    if date_str in ["", None]:  # 날짜 정보가 없으면 오늘 날짜
        return today.strftime("%Y-%m-%d")
    
    date_str = date_str.strip().lower()  # 소문자로 변환
    
    if "오늘" in date_str:
        return today.strftime("%Y-%m-%d")
    elif "내일" in date_str:
        return (today + timedelta(days=1)).strftime("%Y-%m-%d")
    elif "모레" in date_str:
        return (today + timedelta(days=2)).strftime("%Y-%m-%d")
    elif "이번 주" in date_str:
        start_of_week = today - timedelta(days=today.weekday())  # 월요일 기준
        return start_of_week.strftime("%Y-%m-%d")
    elif "다음 주" in date_str:
        start_of_next_week = today + timedelta(days=(7 - today.weekday()))
        return start_of_next_week.strftime("%Y-%m-%d")
    
    # YYYY-MM-DD 형식인지 확인
    try:
        parsed_date = datetime.strptime(date_str, "%Y-%m-%d")
        return parsed_date.strftime("%Y-%m-%d")
    except ValueError:
        return date_str  # 변환 실패 시 원본 반환
    
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=3003, debug=False, threaded=True)