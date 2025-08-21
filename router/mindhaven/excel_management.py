from flask import Blueprint, request, jsonify
import logging
import os
import sys
import pandas as pd
from db.mindhaven.pmt_crud import insert_pmt_gst_info, insert_pmt_cnsl_info

# 현재 파일의 디렉토리를 기준으로 최상위 경로 추가
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(BASE_DIR))

# 로깅 설정
logger = logging.getLogger(__name__)

# Blueprint 생성
mindexcel_bp = Blueprint('mindexcel_bp', __name__, url_prefix='/mind/excel')

@mindexcel_bp.route("/upload", methods=["POST"])
def receive_excel_data():
    try:
        logger.debug(f"upload 요청 오는 지 확인")
        req_data = request.get_json()
        month = req_data.get("month")
        year = req_data.get("year")
        entries = req_data.get("data", [])

        if not entries:
            return jsonify({"result": False, "msg": "엑셀 데이터가 비어 있습니다."}), 400

        logger.debug(f"[엑셀 업로드] 받은 데이터 {len(entries)}건")

        data_list = []
        pmt_seq_map = {}

        for row in entries:
            try:
                apply_id = int(row["상담번호"])
                payment = int(str(row["납부금액"]).replace(",", "").strip())
                pmt_method = str(row.get("결제방법", "")).strip()
                pmt_status_str = str(row.get("납부현황", "")).strip()
                pmt_status = "1" if pmt_status_str in ["완료", "1"] else "0"

                # 날짜 처리
                raw_date = row.get("납부일")
                pmt_date = pd.to_datetime(raw_date, errors="coerce").date() if raw_date else None
                if pd.isna(pmt_date):
                    pmt_date = None

                if apply_id not in pmt_seq_map:
                    pmt_seq_map[apply_id] = 0
                seq = pmt_seq_map[apply_id]
                pmt_seq_map[apply_id] += 1

                data_list.append({
                    "apply_id": apply_id,
                    "pmt_seq": seq,
                    "payment": payment,
                    "pmt_method": pmt_method,
                    "pmt_status": pmt_status,
                    "pmt_date": pmt_date,
                    "pmt_month": str(month),
                    "pmt_year": str(year),
                })

            except Exception as row_err:
                logger.warning(f"[엑셀 업로드] 개별 row 파싱 실패: {row} | 오류: {row_err}")
                continue  # 오류난 row는 건너뛰고 계속 진행

        if not data_list:
            return jsonify({"result": False, "msg": "유효한 데이터가 없습니다."}), 400

        inserted_count = insert_pmt_gst_info(data_list)
        return jsonify({"result": True, "inserted": inserted_count})

    except Exception as e:
        logger.exception("[엑셀 업로드] 처리 중 서버 오류 발생")
        return jsonify({"result": False, "msg": "서버 오류 발생", "detail": str(e)}), 500
@mindexcel_bp.route("/upload-cnsl", methods=["POST"])
def upload_cnsl_data():
    try:
        req_data = request.get_json()
        month = req_data.get("month")
        year = req_data.get("year")
        entries = req_data.get("data", [])

        if not entries:
            return jsonify({"result": False, "msg": "데이터가 비어 있습니다."}), 400

        data_list = []
        for row in entries:
            try:
                data_list.append({
                    "user_id": int(row.get("회원번호", 0)),
                    "total_fee": int(str(row.get("총 상담료", 0)).replace(",", "")),
                    "pmt_allowance": int(str(row.get("지급 수당", 0)).replace(",", "")),
                    "pmt_completed": int(str(row.get("지급 완료", 0)).replace(",", "")),
                    "unpaid_amount": int(str(row.get("미지급 금액", 0)).replace(",", "")),
                    "pmt_month": str(month),
                    "pmt_year": str(year)
                })
            except Exception as e:
                logger.warning(f"[엑셀 업로드 CNLS] row 파싱 실패: {row} | {e}")
                continue

        if not data_list:
            return jsonify({"result": False, "msg": "유효한 데이터가 없습니다."}), 400

        inserted = insert_pmt_cnsl_info(data_list)
        return jsonify({"result": True, "inserted": inserted})

    except Exception as e:
        logger.exception("[엑셀 업로드 CNLS] 서버 오류")
        return jsonify({"result": False, "msg": "서버 오류 발생", "detail": str(e)}), 500