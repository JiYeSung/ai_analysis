from flask import Blueprint, request, jsonify
import logging
import os
import sys
import jwt
from dotenv import load_dotenv
# 현재 파일의 디렉토리를 기준으로 최상위 경로 추가
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(BASE_DIR))

from db.navi.userinfo.crud import get_user_basic_info, update_user_saju_info, get_biz_basic_info  # ✅ 추가된 함수 import
# 로깅 설정
logger = logging.getLogger(__name__)
# Blueprint 생성
naviuserinfo_bp = Blueprint("navi_user", __name__, url_prefix='/navi_user')

@naviuserinfo_bp.route('/user-info-check', methods=['GET'])
def navi_userinfo_check():
    token = request.headers.get("User-Api-Key")
    user_id = None

    if token:
        try:
            decoded = jwt.decode(token, options={"verify_signature": False}, algorithms=["HS256"])
            user_id = decoded.get("userIdx", None)
        except Exception as e:
            logger.warning(f"JWT 파싱 실패: {e}")
            return jsonify({"status": "error", "message": "JWT 파싱 실패"}), 400

    if not user_id:
        return jsonify({"status": "error", "message": "userIdx 누락 또는 인증 실패"}), 400

    user_info = get_user_basic_info(user_id)
    if user_info:
        return jsonify({
            "status": "yes",
            "userName": user_info["userName"],
            "realName": user_info["realName"]
        }), 200
    else:
        return jsonify({"status": "error", "message": "사용자 정보 없음 또는 탈퇴 상태"}), 404
    
@naviuserinfo_bp.route('/user-info-add', methods=['POST'])
def navi_userinfo_add():
    token = request.headers.get("User-Api-Key")
    user_id = None

    if token:
        try:
            decoded = jwt.decode(token, options={"verify_signature": False}, algorithms=["HS256"])
            user_id = decoded.get("userIdx", None)
        except Exception as e:
            logger.warning(f"JWT 파싱 실패: {e}")
            return jsonify({"status": "error", "message": "JWT 파싱 실패"}), 400

    if not user_id:
        return jsonify({"status": "error", "message": "userIdx 누락 또는 인증 실패"}), 400

    # ✅ Postman에서 보낸 JSON을 saju_info로 받기
    saju_info = request.get_json()

    if not saju_info:
        return jsonify({"status": "error", "message": "입력 데이터가 비어있습니다."}), 400

    update_success = update_user_saju_info(user_id, saju_info)
    if update_success:
        return jsonify({"status": "yes"}), 200
    else:
        return jsonify({"status": "error", "message": "사용자 정보 없음 또는 탈퇴 상태"}), 404
from core.utils.user_formatter import format_user # ✅ 추가된 함수 import    
import psutil  # 상단 import에 추가
from module import get_business_compatibility_response
from core.utils.check_list_formatter import safe_to_furtune_list
import json
from datetime import datetime
from db.navi.bizcardsaju.crud import get_saju_count_or_zero, upsert_biz_card_saju # ✅ 추가된 함수 import
from db.navi.aicompat.crud import upsert_ai_compat # ✅ 추가된 함수 import
from db.navi.aicompat.crud import get_compat_result  # ✅ 추가된 함수 import
open_key = os.getenv("OPENAI_API_KEY")
@naviuserinfo_bp.route('/biz-info-check', methods=['POST'])
def navi_bizinfo_check():
    data = request.get_json()

    token = request.headers.get("User-Api-Key")
    user_id = None
    cpu = psutil.cpu_percent(interval=0.5)
    mem = psutil.virtual_memory().percent
    if token:
        try:
            decoded = jwt.decode(token, options={"verify_signature": False}, algorithms=["HS256"])
            user_id = decoded.get("userIdx", None)
        except Exception as e:
            logger.warning(f"JWT 파싱 실패: {e}")
            return jsonify({"status": "error", "message": "JWT 파싱 실패"}), 400

    if not user_id:
        return jsonify({"status": "error", "message": "userIdx 누락 또는 인증 실패"}), 400
    
    print("user_id:", user_id)
    try:
        owner_info = get_user_basic_info(user_id)
        if not owner_info:
            return jsonify({"status": "error", "message": "사용자 정보 없음"}), 404
    except Exception as e:
        logger.exception(f"❌ 사용자 정보 조회 실패: {e}")
        return jsonify({"status": "error", "message": "사용자 정보 조회 오류"}), 500
    print("owner_info:", owner_info)
    biz_phone = data.get("bizCardPhone", "")
    print("biz_phone:", biz_phone)
    bizCardIdx = data.get("bizIdx", "")
    print("bizCardIdx:", bizCardIdx)
    
    if not biz_phone:
        return jsonify({"status": "error", "message": "userIdx 누락 또는 인증 실패"}), 400
    user_info = None
    sajuCount = get_saju_count_or_zero(bizCardIdx)

    try:
        user_info = get_biz_basic_info(biz_phone)
        compat_result = get_compat_result(user_id, bizCardIdx)
        print("compat_result:", compat_result)

        if user_info is None:
            if compat_result:
                return jsonify({
                    "status": "yes",
                    "userName": "",
                    "realName": "홍길동",
                    "sajuSource": "1",
                    "sajuCount": sajuCount,
                    "answer": compat_result["answer"],
                }), 200
            else:
                return jsonify({
                    "status": "yes",
                    "userName": "",
                    "realName": "",
                    "sajuSource": "",
                    "sajuCount": sajuCount,
                    "answer": "",
                }), 200

    except Exception as e:
        logger.exception(f"❌ 상대방 정보 조회 실패: {e}")
        return jsonify({"status": "error", "message": "상대방 정보 조회 오류"}), 500

    print("other_info:", user_info)
    result_response = ""
    result_answer = ""
    result_sajuSource = ""  # 기본값으로 0 설정, 필요시 다른 값으로 변경 가능
    real_name = user_info.get("realName", "")
    user_name = user_info.get("userName", "")
    if real_name:
        # bizCardIdx 기준으로 AI 궁합 결과 조회
        compat_result = get_compat_result(user_id, bizCardIdx)
        logger.debug(f"compat_result: {compat_result}")
        if compat_result:
            compat_sajuSource = compat_result["sajuSource"] 
            result_sajuSource = compat_sajuSource
            print("result_sajuSource:", result_sajuSource)
            print("compat_sajuSource:", compat_sajuSource)
            if compat_sajuSource == "0":
                return jsonify({
                    "status": "yes",
                    "userName": user_name,
                    "realName": real_name,
                    "sajuSource": compat_sajuSource,
                    "sajuCount": sajuCount,
                    "answer": compat_result["answer"],
                }), 200
        
        query = format_user(owner_info) + "\n" + format_user(user_info)
        logger.debug(f"query: {query}")
        logger.debug(f"📢 CPU: {cpu}% | 메모리: {mem}%")
        # ✅ 리소스 여유 → 즉시 처리
        response = get_business_compatibility_response(query, open_key)
        if isinstance(response, dict) and "error" in response:
            return jsonify({"status": 500})  # GPT 요약 실패 시 처리
        result_response = safe_to_furtune_list(response)
        
        if result_response:
            result_answer = json.dumps(result_response, ensure_ascii=False)
            b_bizCardIdx = bizCardIdx
            b_birthday = user_info["birthday"]
            b_lunarSolar = user_info["lunarSolar"]
            b_ampm = user_info["ampm"]
            b_hourBirth = user_info["hourBirth"]
            b_minuteBirth = user_info["minuteBirth"]
            b_realName = real_name
            b_gender = user_info["gender"]
            b_bloodType = user_info["bloodType"]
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
                sajuSource = "0"  # 기본값으로 1 설정, 필요시 다른 값으로 변경 가능
                result_sajuSource = "0"  # 기본값으로 0 설정, 필요시 다른 값으로 변경 가능
                success = upsert_biz_card_saju(person_data)
                if not success:
                    logger.warning(f"⚠️ biz_card_saju 업데이트 실패: {person_data}")
                else:
                    compat_data = {
                        "userIdx": int(user_id),
                        "bizcardIdx": int(b_bizCardIdx),
                        "question": "",
                        "answer": result_answer,
                        "gyear": str(datetime.now().year),
                        "sajuSource": sajuSource  # 또는 필요한 경우 0
                    }
                    compat_success = upsert_ai_compat(compat_data)
                    if not compat_success:
                        logger.warning(f"⚠️ ai_compat 저장 실패: {compat_data}")
            except Exception as e:
                logger.warning(f"⚠️ 운세 결과 DB 저장 실패: {e}")
        logger.debug(f"📢 GPT 요약 응답 (long): {result_answer}")
    elif real_name is None:
        # bizCardIdx 기준으로 AI 궁합 결과 조회
        compat_result = get_compat_result(user_id, bizCardIdx)
        logger.debug(f"compat_result: {compat_result}")
        if compat_result:
            compat_sajuSource = compat_result["sajuSource"] 
            result_sajuSource = compat_sajuSource
            print("result_sajuSource:", result_sajuSource)
            print("compat_sajuSource:", compat_sajuSource)
            if compat_sajuSource == "1":
                return jsonify({
                    "status": "yes",
                    "userName": user_name,
                    "realName": "홍길동",
                    "sajuSource": compat_sajuSource,
                    "sajuCount": sajuCount,
                    "answer": compat_result["answer"],
                }), 200

    if user_info:
        return jsonify({
            "status": "yes",
            "userName": user_name,
            "realName": real_name,
            "sajuSource": result_sajuSource,
            "sajuCount": sajuCount,
            "answer": result_answer,
        }), 200
    else:
        return jsonify({"status": "error", "message": "사용자 정보 없음 또는 탈퇴 상태"}), 404
    


