from collections.abc import Iterable
from ast import literal_eval
import json
def safe_to_furtune_list(obj):
    # 1단계: 전체가 문자열이면 [obj] 로 감싼다
    if isinstance(obj, str) or isinstance(obj, bytes):
        try:
            # 문자열이 JSON 리스트 형태일 경우 변환
            parsed = json.loads(obj)
            if isinstance(parsed, list):
                obj = parsed
            else:
                return [parsed]
        except Exception:
            return [obj]

    # 2단계: iterable이면 리스트로 변환
    if isinstance(obj, Iterable):
        obj_list = list(obj)
    else:
        obj_list = [obj]

    # 3단계: 각 항목의 '키워드' 필드가 문자열이면 리스트로 변환
    for item in obj_list:
        if isinstance(item, dict) and "키워드" in item:
            kw = item["키워드"]
            if isinstance(kw, str):
                try:
                    item["키워드"] = json.loads(kw)
                except Exception:
                    try:
                        item["키워드"] = literal_eval(kw)
                    except Exception:
                        item["키워드"] = [kw]  # 그냥 문자열이면 최소한 리스트로 감싸기

    return obj_list

def safe_to_furtune_detail_list(type, obj):
    # 1단계: 전체가 문자열이면 [obj] 로 감싼다
    if isinstance(obj, (str, bytes)):
        try:
            parsed = json.loads(obj)
            obj = parsed if isinstance(parsed, list) else [parsed]
        except Exception:
            return [obj]

    # 2단계: iterable이면 리스트로 변환
    if isinstance(obj, Iterable) and not isinstance(obj, dict):
        obj_list = list(obj)
    else:
        obj_list = [obj]

    # 3단계: 항목별 후처리
    for item in obj_list:
        if not isinstance(item, dict):
            continue

        for key, val in item.items():

            # ✅ 1. dict에 "내용"이 있고, 그 내용이 문자열이면 리스트로 변환
            if isinstance(val, dict) and "내용" in val:
                content = val["내용"]
                if isinstance(content, str):
                    try:
                        val["내용"] = json.loads(content)
                    except Exception:
                        try:
                            val["내용"] = literal_eval(content)
                        except Exception:
                            val["내용"] = [content]

            # ✅ 2. "인생 10년 단위 흐름 요약" 내부 계층 처리
            if key == "인생 10년 단위 흐름 요약" and isinstance(val, dict):
                for sub_key, sub_val in val.items():
                    if isinstance(sub_val, dict) and "내용" in sub_val:
                        sub_content = sub_val["내용"]
                        if isinstance(sub_content, str):
                            try:
                                sub_val["내용"] = json.loads(sub_content)
                            except Exception:
                                try:
                                    sub_val["내용"] = literal_eval(sub_content)
                                except Exception:
                                    sub_val["내용"] = [sub_content]

            # ✅ 3. "혈액형 특성 고려 조언"이나 기타 리스트인데 str인 경우
            if key in ["혈액형 특성 고려 조언", "사업*재물운", "건강운", "부부*자녀운"] and isinstance(val, str):
                item[key] = [val]

            # ✅ 4. "이달의 조언", "올해의 조언"이 문자열이면 dict로 파싱
            if key in ["이달의 조언", "올해의 조언"] and isinstance(val, str):
                try:
                    item[key] = json.loads(val)
                except Exception:
                    try:
                        item[key] = literal_eval(val)
                    except Exception:
                        item[key] = {"기본": val}

    return obj_list