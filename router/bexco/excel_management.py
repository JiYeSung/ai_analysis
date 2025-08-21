from flask import Blueprint, request, Response
import pandas as pd
from io import BytesIO
from openpyxl.styles import Border, Side
from openpyxl.utils import get_column_letter
from openpyxl import load_workbook

bexcoexcel_bp = Blueprint('bexcoexcel_bp', __name__, url_prefix='/bexco/excel')

@bexcoexcel_bp.route("/download-excel", methods=["POST"])
def download_excel():
    try:
        customers = request.get_json()
        if not customers or not isinstance(customers, list):
            return {"error": "유효한 고객 리스트가 필요합니다."}, 400

        column_order = [
            'name', 'co_rep', 'group_name', 'tel', 'fax', 'co_reg',
            'address', 'zipcode', 'manager_name', 'manager_phone', 'manager_email',
            'manager_department', 'bu_type', 'bu_item', 'website',
            'note', 'interrest', 'content'
        ]

        column_names = [
            '고객명', '대표자', '그룹', '전화번호', '팩스', '사업자등록번호', '주소', '우편번호', '담당자',
            '담당전화번호', '담당이메일', '담당부서', '회사유형', '취급품목', '홈페이지', '기타', '최근 관심도', '최근 상담내역'
        ]

        # DataFrame 생성 및 컬럼 설정
        df = pd.DataFrame(customers)[column_order]
        df.columns = column_names

        # Step 1: pandas → Excel 파일로 쓰기
        output = BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='고객리스트')
        output.seek(0)

        # Step 2: openpyxl 로딩 → 스타일 적용
        wb = load_workbook(output)
        ws = wb.active

        # 열 너비 수동 설정
        custom_widths = {
            1: 30,   # 고객명
            2: 10,   # 대표자
            3: 25,   # 그룹
            4: 15,   # 전화번호
            5: 15,   # 팩스
            6: 18,   # 사업자등록번호
            7: 40,   # 주소
            8: 20,   # 우편번호
            9: 20,   # 담당자
            10: 15,  # 담당전화번호
            11: 20,  # 담당이메일
            12: 15,  # 담당부서
            13: 12,  # 회사유형
            14: 15,  # 취급품목
            15: 25,  # 홈페이지
            16: 15,  # 기타
            17: 12,  # 최근 관심도
            18: 20   # 최근 상담내역
        }

        for col_idx, width in custom_widths.items():
            col_letter = get_column_letter(col_idx)
            ws.column_dimensions[col_letter].width = width

        # 셀 테두리 (오른쪽 + 아래쪽)
        thin = Side(style="thin", color="000000")
        border = Border(right=thin, bottom=thin)
        for row in ws.iter_rows(min_row=1, max_row=ws.max_row, min_col=1, max_col=ws.max_column):
            for cell in row:
                cell.border = border

        # Step 3: 다시 저장
        output2 = BytesIO()
        wb.save(output2)
        output2.seek(0)

        return Response(
            output2,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={"Content-Disposition": "attachment; filename=customer_list.xlsx"}
        )

    except Exception as e:
        return {"error": str(e)}, 500
