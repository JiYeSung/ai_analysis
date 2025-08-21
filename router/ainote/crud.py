from flask import Blueprint, request, jsonify
import logging
import os
import sys
import jwt
# 현재 파일의 디렉토리를 기준으로 최상위 경로 추가
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(BASE_DIR))

from module import get_compress_gpt4o_response
from db.ainote.general import create_note, update_note_summary, get_notes_post, get_all_info  # ✅ 추가된 함수 import
from auth.jwt_decode import decode_jwt
# 로깅 설정
logger = logging.getLogger(__name__)

# Blueprint 생성
navi_bp = Blueprint("navi", __name__)

# 🔹 질문을 받아서 SQL 실행 후 응답
@navi_bp.route("/navi/add", methods=["POST"])
def add():
    try:
        user_idx = decode_jwt()
        # ✅ 3. 요청 본문에서 나머지 데이터 받기
        data = request.get_json()
        query = data.get("text", "")
        ai_script = data.get("aiScript", "")

        if not ai_script:
            return jsonify({"error": "AI Script를 입력하세요."}), 400
        if not query:
            return jsonify({"error": "프롬프트를 입력하세요."}), 400

        # ✅ 4. 노트 생성 및 `aiIdx` 값 가져오기
        aiIdx = create_note(user_idx, query, ai_script)  # 노트 생성
        if not aiIdx:
            return jsonify({"error": "노트 생성에 실패했습니다."}), 500
        
        logger.debug(f"✅ 생성된 노트 ID: {aiIdx}")

        # ✅ 5. AI를 이용한 요약 수행
        open_key = os.getenv("OPENAI_API_KEY")
        response = get_compress_gpt4o_response(query, open_key)
        logger.debug(f"📢 GPT 요약 응답: {response}")

        if isinstance(response, dict) and "error" in response:
            return jsonify({"error": response["error"]}), 500  # GPT 요약 실패 시 처리

        # ✅ 6. 요약이 정상적으로 완료되면 `docProgress` 업데이트
        update_success = update_note_summary(aiIdx, response)

        if not update_success:
            return jsonify({"error": "진행 상태 업데이트 실패"}), 500

        return jsonify({
            "status": "yes",
            "result": response
        }), 200

    except Exception as e:
        logger.error(f"Error: {str(e)}")
        return jsonify({"error": str(e)}), 500

@navi_bp.route("/ainote/all_get", methods=["POST"])
def all_get():
    try:
        user_idx = decode_jwt()
        # ✅ 여기서 `get_notes_post(user_idx)` 호출 후 `jsonify()` 적용
        response, status_code = get_all_info(user_idx)
        return jsonify(response), status_code  # ✅ JSON 변환 후 반환

    except Exception as e:
        logger.error(f"Error: {str(e)}")
        return jsonify({"error": str(e)}), 500
@navi_bp.route("/ainote/detail_get", methods=["POST"])
def detail_get():
    try:
        data = request.get_json()
        user_idx = decode_jwt()
        #fileName 확인 
        fileName = data.get("fileName")
        if not user_idx:
            return jsonify({"error": "사용자 idx를 입력하세요."}), 400

        # ✅ 여기서 `get_notes_post(user_idx)` 호출 후 `jsonify()` 적용
        response, status_code = get_notes_post(user_idx, fileName)
        return jsonify(response), status_code  # ✅ JSON 변환 후 반환

    except Exception as e:
        logger.error(f"Error: {str(e)}")
        return jsonify({"error": str(e)}), 500
