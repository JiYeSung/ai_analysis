from flask import Blueprint, request, jsonify
import logging
import os
import sys
import jwt
# 현재 파일의 디렉토리를 기준으로 최상위 경로 추가
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(BASE_DIR))

from db.navi.aicompat.crud import get_compat_result  # ✅ 추가된 함수 import
# 로깅 설정
logger = logging.getLogger(__name__)
# Blueprint 생성
naviaicompat_bp = Blueprint("navi_ai_compat", __name__, url_prefix='/navi_ai_compat')

@naviaicompat_bp.route('/answer', methods=['POST'])
def ai_compat_answer():
    token = request.headers.get("User-Api-Key")
    user_id = None
    data = request.get_json()
    bizCardIdx = data.get("bizcardIdx", "")
    if token:
        try:
            decoded = jwt.decode(token, options={"verify_signature": False}, algorithms=["HS256"])
            user_id = decoded.get("userIdx", None)
        except Exception as e:
            logger.warning(f"JWT 파싱 실패: {e}")
            return jsonify({"status": "error", "message": "JWT 파싱 실패"}), 400

    if not user_id:
        return jsonify({"status": "error", "message": "userIdx 누락 또는 인증 실패"}), 400

    result = get_compat_result(user_id, bizCardIdx)
    if result:
        return jsonify({"status": "yes", "result": result}), 200
    else:
        return jsonify({"status": "error", "message": "결과가 없습니다"}), 404
    