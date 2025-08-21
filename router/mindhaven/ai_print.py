from flask import Flask, Blueprint, request, jsonify
import os
import logging
from dotenv import load_dotenv
from module import self_diagnosis_response, self_diagnosis_response_detailed, get_psychology_response, get_psychology_prescription
# 로깅 설정
logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)
handler = logging.FileHandler('indexer.log', encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger.addHandler(handler)

# Flask 앱 생성 및 환경 변수 로드
app = Flask(__name__)
load_dotenv()
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

# Blueprint 내부에 따로 적용될 limiter 인스턴스
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["30 per minute"]
)
mind_bp = Blueprint('mind_bp', __name__, url_prefix='/mind')
open_key = os.getenv("OPENAI_API_KEY")
@mind_bp.route('/', methods=['GET'])
def mind_home():
    return "Welcome to MindHaven router!"
import json
@mind_bp.route('/self-diagnosis-response', methods=['POST'])
@limiter.limit("30 per minute")  # 분당 30회 제한
def self_diagnosis_ai_print():
    try:
        data = request.get_json()
        query = data.get("text", "")
        if not query:
            return jsonify({"error": "설문 응답이 없습니다."}), 400

        answers = json.loads(query)

        # 🔹 나이, 성별 정보 수집
        title = data.get("title", "")
        gender = data.get("gender", "비공개")
        age = data.get("age", "비공개")

        # 1️⃣ long 요청 수행
        response = self_diagnosis_response(answers, open_key, gender, age, title)
        logger.debug(f"📢 GPT 요약 응답 (long): {response}")

        if isinstance(response, dict) and "error" in response:
            return jsonify({"error": response["error"]}), 500

        return jsonify({
            "status": "yes",
            "result": response
        }), 200

    except Exception as e:
        logger.error(f"❌ 오류 발생: {e}")
        return jsonify({"error": f"요청 처리 중 오류가 발생했습니다: {str(e)}"}), 500


    except Exception as e:
        logger.error(f"❌ 요약 처리 중 오류 발생: {e}")
        return jsonify({"error": f"요청 처리 중 오류가 발생했습니다: {str(e)}"}), 500
    
@mind_bp.route('/self-diagnosis-detail-response', methods=['POST'])
@limiter.limit("30 per minute")  # 분당 30회 제한
def self_diagnosis_detail_ai_print():
    try:
        data = request.get_json()
        query = data.get("text", "")
        if not query:
            return jsonify({"error": "설문 응답이 없습니다."}), 400

        answers = json.loads(query)
        title = data.get("title", "")
        # 🔹 나이, 성별 정보 수집
        gender = data.get("gender", "비공개")
        age = data.get("age", "비공개")

        # 1️⃣ long 요청 수행
        response = self_diagnosis_response_detailed(answers, open_key, gender, age, title)
        logger.debug(f"📢 GPT 요약 응답 (long): {response}")

        if isinstance(response, dict) and "error" in response:
            return jsonify({"error": response["error"]}), 500

        return jsonify({
            "status": "yes",
            "result": response
        }), 200

    except Exception as e:
        logger.error(f"❌ 오류 발생: {e}")
        return jsonify({"error": f"요청 처리 중 오류가 발생했습니다: {str(e)}"}), 500


    except Exception as e:
        logger.error(f"❌ 요약 처리 중 오류 발생: {e}")
        return jsonify({"error": f"요청 처리 중 오류가 발생했습니다: {str(e)}"}), 500

@mind_bp.route("/get-psychology-print", methods=["POST"])
@limiter.limit("30 per minute")  # 분당 30회 제한
def get_psychology_print():
    try:
        data = request.get_json()
        query = data.get("text", "")
        if not query:
            return jsonify({"error": "질문을 입력하세요"}), 400

        # 1️⃣ 먼저 long 요청 수행
        response = get_psychology_response(query, open_key)
        logger.debug(f"📢 GPT 요약 응답 (long): {response}")

        if isinstance(response, dict) and "error" in response:
            return jsonify({"error": response["error"]}), 500  # GPT 요약 실패 시 처리

        # 3️⃣ 최종 결과 반환
        return jsonify({
            "status": "yes",
            "result": response
        }), 200

    except Exception as e:
        logger.error(f"❌ 요약 처리 중 오류 발생: {e}")
        return jsonify({"error": f"요청 처리 중 오류가 발생했습니다: {str(e)}"}), 500
    
@mind_bp.route("/get-psychology-result", methods=["POST"])
@limiter.limit("30 per minute")  # 분당 30회 제한
def get_psychology_result():
    try:
        data = request.get_json()
        query = data.get("text", "")
        if not query:
            return jsonify({"error": "질문을 입력하세요"}), 400

        # 1️⃣ 먼저 long 요청 수행
        response = get_psychology_prescription(query, open_key)
        logger.debug(f"📢 GPT 요약 응답 (long): {response}")

        if isinstance(response, dict) and "error" in response:
            return jsonify({"error": response["error"]}), 500  # GPT 요약 실패 시 처리

        # 3️⃣ 최종 결과 반환
        return jsonify({
            "status": "yes",
            "result": response
        }), 200

    except Exception as e:
        logger.error(f"❌ 요약 처리 중 오류 발생: {e}")
        return jsonify({"error": f"요청 처리 중 오류가 발생했습니다: {str(e)}"}), 500
    