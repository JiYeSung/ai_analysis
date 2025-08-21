# -*- coding: utf-8 -*-
import requests
import time
import json5, json
from flask import Response
from datetime import datetime
import sys
import os
import logging
import ast 
from model_dev.model_management import load_model_status, save_model_status, should_retry_gpt4o, get_next_model_after_failure, should_retry_o3mini
from log_helper import get_logger
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
# 로깅 설정
logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)
handler = logging.FileHandler('indexer.log', encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger.addHandler(handler)
#log err 체크
gpt_json_error_logger = get_logger("gpt_json_error.log")
# 공통 OpenAI API 호출 함수
def call_openai_api(gpt_model, openai_key, max_retries=5):
    retry_count = 0
    status = load_model_status()

    print("✅ 불러온 모델 상태:", status)
    print("🔁 gpt-4o 복귀 여부:", should_retry_gpt4o(status["gpt4o_last_fail_time"]))
    current_model = status["current_model"]
    print(f"current_model: {current_model}")

    # ✅ gpt-4o 복귀 시도 조건
    if (
        status["current_model"] != "gpt-4o"
        and status.get("gpt4o_fail_count", 0) < 2  # gpt-4o 실패 이력 존재
        and status.get("retry_gpt4o_once", True)  # 복귀 안 했을 때만
        and should_retry_gpt4o(status["gpt4o_last_fail_time"])
    ):
        print("🔁 1분 경과: gpt-4o 복귀 시도 중")
        status["current_model"] = "gpt-4o"
        status["retry_gpt4o_once"] = False  # 복귀 시도 표시
        save_model_status(status)
        current_model = "gpt-4o"
    # module.py의 call_openai_api 함수에서 다음 부분 수정
    # ✅ o3-mini 복귀 시도 조건
    if (
        status["current_model"] != "o3-mini"
        and status.get("o3mini_fail_count", 0) < 2
        and status.get("gpt4o_fail_count", 0) == 2
        and status.get("retry_o3mini_once", True)
        and should_retry_o3mini(status.get("o3mini_last_fail_time"))
    ):
        print("🔁 1분 경과: o3-mini 복귀 시도 중")
        status["current_model"] = "o3-mini"
        status["retry_o3mini_once"] = False
        save_model_status(status)
        current_model = "o3-mini"
    # ✅ o3-mini 복귀 시도 조건
    if (
        status["current_model"] != "gpt-4o-mini"
        and status.get("o3mini_fail_count", 0) == 2
        and status.get("retry_gpt4omini_once", True)
        and should_retry_o3mini(status.get("gpt4omini_last_fail_time"))
    ):
        print("🔁 1분 경과: o3-mini 복귀 시도 중")
        status["current_model"] = "gpt-4o-mini"
        status["retry_gpt4omini_once"] = False
        save_model_status(status)
        current_model = "gpt-4o-mini"
    got_429 = False  # ✅ 429 발생 여부만 추적
    while retry_count < max_retries:
        gpt_model["model"] = current_model

        # 🔽 모델별 구성 설정
        if current_model == "gpt-4o":
            gpt_model.pop("store", None)
            gpt_model["max_tokens"] = 1500
        else:
            gpt_model.pop("max_tokens", None)
            gpt_model["store"] = True

        try:
            # # 🔽 gpt-4o 모델에서 429 에러 발생 시 멀티 모델 테스트
            # if current_model == "gpt-4o":
            #     raise requests.exceptions.HTTPError(response=type("obj", (object,), {"status_code": 429})())
            
            # # 🔽 o3-mini 모델에서 429 에러 발생 시 멀티 모델 테스트
            if current_model == "o3-mini":
                raise requests.exceptions.HTTPError(response=type("obj", (object,), {"status_code": 429})())
            response = requests.post(
                "https://api.openai.com/v1/chat/completions",
                json=gpt_model,
                headers={
                    "Authorization": f"Bearer {openai_key}",
                    "Content-Type": "application/json",
                },
            )
            response.raise_for_status()
            response_json = response.json()
            response_text = response_json["choices"][0]["message"]["content"].strip()

            input_usage = response_json["usage"]["prompt_tokens"]
            output_usage = response_json["usage"]["completion_tokens"]
            token_usage = response_json["usage"]["total_tokens"]
            print("input_usage: ", input_usage)
            print("output usage: ", output_usage)
            print("token usage: ", token_usage)
            # 성공한 경우 상태 초기화
            if current_model == "gpt-4o":
                if status["gpt4o_last_fail_time"] or status.get("retry_gpt4o_once") is False:
                    print("✅ gpt-4o 성공 → 상태 초기화")
                    status["gpt4o_last_fail_time"] = ""
                    status["retry_gpt4o_once"] = True
                    status["gpt4o_fail_count"] = 0
                    save_model_status(status)

            elif current_model == "o3-mini":
                if status.get("o3mini_last_fail_time") or status.get("retry_o3mini_once") is False:
                    print("✅ o3-mini 성공 → 상태 초기화")
                    status["o3mini_last_fail_time"] = ""
                    status["retry_o3mini_once"] = True
                    status["o3mini_fail_count"] = 0
                    save_model_status(status)

            elif current_model == "gpt-4o-mini":
                if status.get("gpt4omini_last_fail_time") or status.get("retry_gpt4omini_once") is False:
                    print("✅ o3-mini 성공 → 상태 초기화")
                    status["gpt4omini_last_fail_time"] = ""
                    status["retry_gpt4omini_once"] = True
                    status["gpt4omini_fail_count"] = 0
                    save_model_status(status)
            return response_text

        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 429:
                print(f"⚠️ 429 에러 - 모델 교체: {current_model}")
                got_429 = True
            else:
                print(f"❌ HTTP 에러: {e}")

        except requests.exceptions.RequestException as e:
            print(f"❌ 기타 에러: {e}")
            # ✅ 모든 재시도 실패 후, 429가 발생했었다면 모델 전환

        retry_count += 1
        time.sleep(2 ** retry_count)
    if got_429:
        gpt4o_fail_count = status["gpt4o_fail_count"]
        o3mini_fail_count = status["o3mini_fail_count"]
        gpt4omini_fail_count = status["gpt4omini_fail_count"]
        print(f"⛔ 모든 재시도 실패 → 모델 전환 시작: {current_model}")
        if current_model == "gpt-4o":
            status["gpt4o_last_fail_time"] = datetime.now().isoformat()
            status["retry_gpt4o_once"] = True
            status["gpt4o_fail_count"] = gpt4o_fail_count + 1
            status["current_model"] = "o3-mini"
        elif current_model == "o3-mini":
            status["o3mini_last_fail_time"] = datetime.now().isoformat()
            status["retry_o3mini_once"] = True
            status["o3mini_fail_count"] = o3mini_fail_count + 1
            status["current_model"] = "gpt-4o-mini"
        elif current_model == "gpt-4o-mini":
            status["gpt4omini_last_fail_time"] = datetime.now().isoformat()
            status["retry_gpt4omini_once"] = True
            status["gpt4omini_fail_count"] = gpt4omini_fail_count + 1
            status["current_model"] = "gpt-4o-mini"
        else:
            status["current_model"] = get_next_model_after_failure(current_model)
        save_model_status(status)
    # 최대 재시도 초과 시 에러 응답 반환
    response = {
        "status": "err",
        "answer": "openai 네트워크 지연"
    }
    json_response = json.dumps(response, ensure_ascii=False)
    return Response(json_response, content_type="application/json")

from prompt import COMPRESS_GUIDE_PROMPT, COMPRESS_SHORT_PROMPT, COMPRESS_KEYWORD_PROMPT, GUIDE_PRINT_PROMPT, KEYWORD_PRINT_PROMPT, FORTUNE_TELLING_PROMPT, FORTUNE_TELLING_TODAY_PROMPT, FORTUNE_TELLING_MONTH_PROMPT, FORTUNE_TELLING_YEAR_PROMPT, FORTUNE_TELLING_LIFE_PROMPT, DYNAMIC_FORTUNE_COMPATIBILITY_PROMPT, COMPRESS_GUIDE_EN_PROMPT, COMPRESS_GUIDE_CMN_PROMPT

def get_compress_gpt4o_response(type, query, trans_result_lang, openai_key):
    # OpenAI 모델 요청 데이터 구성
    select_prompt = ""
    if type == "long":
        if trans_result_lang == "ko-KR":
            select_prompt = COMPRESS_GUIDE_PROMPT
        elif trans_result_lang == "en-US":
            print("=================================== 영어 프롬프트 거치는 지 확인 =====================================")
            select_prompt = COMPRESS_GUIDE_EN_PROMPT
        elif trans_result_lang =="cmn-Hans-CN":
            print("=================================== 중국어 프롬프트 거치는 지 확인 =====================================")
            select_prompt = COMPRESS_GUIDE_CMN_PROMPT
    elif type == "short":
        select_prompt = COMPRESS_SHORT_PROMPT
    elif type == "keyword":
        select_prompt = COMPRESS_KEYWORD_PROMPT

    prompt = json.dumps(select_prompt, ensure_ascii=False, indent=4)  # 문자열 변환
    print(f"query {query}")
    gpt_model = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": query}
        ],
        "max_tokens": 2000,
    }

    # API 호출 및 JSON 응답 받기
    raw = call_openai_api(gpt_model, openai_key)
    if raw is None:
        return {"error": "OpenAI API 응답이 없습니다.", "raw_response": None}

    # 5) 1차: 표준 JSON 파싱
    try:
        parsed_response = json.loads(raw)
        return parsed_response
    except json.JSONDecodeError as e:
        # 6) 2차: json5 lenient 파싱
        try:
            obj = json5.loads(raw)
            # json5로 읽힌 객체를 다시 표준 JSON 문자열로 덤프 → 파싱
            normalized = json.dumps(obj, ensure_ascii=False)
            return json.loads(normalized)
        except Exception:
            # 7) 3차: LLM에게 “오직 JSON” 재교정 요청
            correction_prompt = (
                "아래 JSON이 유효하지 않습니다:\n"
                f"{e}\n"
                "오직 표준 JSON 포맷으로만, 설명 없이 재출력해주세요:\n\n"
                f"{raw}"
            )
            rec = call_openai_api(
                {
                    "model": "gpt-4o",
                    "messages": [
                        {"role": "system", "content": prompt},
                        {"role": "user",   "content": correction_prompt}
                    ],
                    "max_tokens": 2000,
                },
                openai_key
            )
            if not isinstance(rec, str):
                return rec
            # 재교정 응답 전처리
            rec = rec.strip()
            rec = rec.lstrip("```json").rstrip("```").strip()
            try:
                return json.loads(rec)
            except:
                try:
                    return ast.literal_eval(rec)
                except:
                    gpt_json_error_logger.error(f"[GPT_JSON_ERROR] query={query[:100]}... | raw_response={raw[:200]}")
                    return {"error": "GPT 응답이 올바른 JSON 형식이 아닙니다.", "raw_response": raw}
def get_fortune_telling_response(type, query, openai_key):
    # OpenAI 모델 요청 데이터 구성
    print(f"query {query}")
    print(f"saju_type {type}")
    gpt_model = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": FORTUNE_TELLING_PROMPT},
            {"role": "user", "content": query}
        ],
        "max_tokens": 2000,
    }

    # API 호출 및 JSON 응답 받기
    raw = call_openai_api(gpt_model, openai_key)
    print(f"response {raw}")
    if raw is None:
        return {"error": "OpenAI API 응답이 없습니다.", "raw_response": None}

    # 5) 1차: 표준 JSON 파싱
    try:
        parsed_response = json.loads(raw)
        return parsed_response
    except json.JSONDecodeError as e:
        # 6) 2차: json5 lenient 파싱
        try:
            obj = json5.loads(raw)
            # json5로 읽힌 객체를 다시 표준 JSON 문자열로 덤프 → 파싱
            normalized = json.dumps(obj, ensure_ascii=False)
            return json.loads(normalized)
        except Exception:
            rec = call_openai_api(
                {
                    "model": "gpt-4o",
                    "messages": [
                        {"role": "system", "content": FORTUNE_TELLING_PROMPT},
                        {"role": "user", "content": query}
                    ],
                    "max_tokens": 2000,
                },
                openai_key
            )
            if not isinstance(rec, str):
                return rec
            # 재교정 응답 전처리
            rec = rec.strip()
            rec = rec.lstrip("```json").rstrip("```").strip()
            try:
                return json.loads(rec)
            except:
                try:
                    return ast.literal_eval(rec)
                except:
                    gpt_json_error_logger.error(f"[GPT_JSON_ERROR] query={query[:100]}... | raw_response={raw[:200]}")
                    return {"error": "GPT 응답이 올바른 JSON 형식이 아닙니다.", "raw_response": raw}
                
def get_fortune_telling_detail_response(type, query, openai_key):
    # OpenAI 모델 요청 데이터 구성
    print(f"query {query}")
    print(f"saju_type {type}")
    select_prompt = ""
    if type == "D":
        select_prompt = FORTUNE_TELLING_TODAY_PROMPT
    elif type == "M":
        select_prompt = FORTUNE_TELLING_MONTH_PROMPT
    elif type == "Y":
        select_prompt = FORTUNE_TELLING_YEAR_PROMPT
    else:
        select_prompt = FORTUNE_TELLING_LIFE_PROMPT
    gpt_model = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": select_prompt},
            {"role": "user", "content": query}
        ],
        "max_tokens": 2000,
    }

    # API 호출 및 JSON 응답 받기
    raw = call_openai_api(gpt_model, openai_key)
    print(f"response {raw}")
    if raw is None:
        return {"error": "OpenAI API 응답이 없습니다.", "raw_response": None}

    # 5) 1차: 표준 JSON 파싱
    try:
        parsed_response = json.loads(raw)
        return parsed_response
    except json.JSONDecodeError as e:
        # 6) 2차: json5 lenient 파싱
        try:
            obj = json5.loads(raw)
            # json5로 읽힌 객체를 다시 표준 JSON 문자열로 덤프 → 파싱
            normalized = json.dumps(obj, ensure_ascii=False)
            return json.loads(normalized)
        except Exception:
            rec = call_openai_api(
                {
                    "model": "gpt-4o",
                    "messages": [
                        {"role": "system", "content": select_prompt},
                        {"role": "user", "content": query}
                    ],
                    "max_tokens": 2000,
                },
                openai_key
            )
            if not isinstance(rec, str):
                return rec
            # 재교정 응답 전처리
            rec = rec.strip()
            rec = rec.lstrip("```json").rstrip("```").strip()
            try:
                return json.loads(rec)
            except:
                try:
                    return ast.literal_eval(rec)
                except:
                    gpt_json_error_logger.error(f"[GPT_JSON_ERROR] query={query[:100]}... | raw_response={raw[:200]}")
                    return {"error": "GPT 응답이 올바른 JSON 형식이 아닙니다.", "raw_response": raw}
                
def get_business_compatibility_response(query, openai_key):
    gpt_model = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": DYNAMIC_FORTUNE_COMPATIBILITY_PROMPT},
            {"role": "user", "content": query}
        ],
        "max_tokens": 2000,
    }

    raw = call_openai_api(gpt_model, openai_key)

    if not isinstance(raw, str):
        return raw

    # 코드블록 제거
    raw = raw.strip().lstrip("```json").rstrip("```").strip()

    # 1. 표준 JSON 시도
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # 2. json5 파싱 시도
    try:
        return json5.loads(raw)
    except Exception:
        pass

    # 3. Python literal 평가 (최후 수단)
    try:
        return ast.literal_eval(raw)
    except Exception:
        return {
            "error": "GPT 응답이 올바른 JSON 형식이 아닙니다.",
            "raw_response": raw
        }
        
def get_keyword_gpt4o_response(type ,query, openai_key):
    print(f"type {type}")
    prompt = ""
    if type == "keyword":   
        prompt = KEYWORD_PRINT_PROMPT
    elif type == "guide":
        prompt = GUIDE_PRINT_PROMPT
    # OpenAI 모델 요청 데이터 구성
    gpt_model = {
        "model": "gpt-4o",
        "messages": [
            {
                "role": "system",
                "content": prompt
            },
            {
                "role": "user",
                "content": json.dumps(query, ensure_ascii=False)  # ✅ JSON 변환 추가
            },
        ],
        "max_tokens": 1500,
    }
    return call_openai_api(gpt_model, openai_key)

def get_basic_keyword_gpt4o_response(prompt, openai_key):

    # OpenAI 모델 요청 데이터 구성
    gpt_model = {
        "model": "gpt-4o",
        "messages": [
            {
                "role": "system",
                "content": "너는 사용자의 질문을 분석하고, 검색에 최적화된 짧은 키워드를 생성하는 AI야."
            },
            {
                "role": "user",
                "content": prompt  # ✅ JSON 변환 추가
            },
        ],
        "max_tokens": 1500,
    }
    return call_openai_api(gpt_model, openai_key)
# ✅ 불러온 예제를 프롬프트
def load_prompt_template(template_key="psychology_response", path="prompt/prompt_templates.json"):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
        return data.get(template_key, {}).get("guideline", {})
def get_psychology_response(prompt, openai_key):
    guideline = load_prompt_template("psychology_response")  # 🔄 JSON에서 불러오기
    prompt_lines = []
    # 📌 제목
    if "title" in guideline:
        prompt_lines.append(guideline["title"])
    # 📌 시작 규칙
    if "start_rule" in guideline:
        prompt_lines.append("")  # 줄 바꿈
        prompt_lines.extend(guideline["start_rule"])

    system_role = "\n".join(prompt_lines)
    gpt_model = {
        "model": "gpt-4o",  # 또는 "gpt-4" 등 원하는 모델
        "messages": [
            {"role": "system", "content": system_role},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 1500,
    }

    return call_openai_api(gpt_model, openai_key)

def get_psychology_prescription(diagnosis_text, openai_key):
    guideline = load_prompt_template("psychology_prescription")  # 🔄 JSON에서 불러오기
    prompt_lines = []
    # 📌 제목
    if "title" in guideline:
        prompt_lines.append(guideline["title"])
    # 📌 시작 규칙
    if "start_rule" in guideline:
        prompt_lines.append("")  # 줄 바꿈
        prompt_lines.extend(guideline["start_rule"])
        
    system_role = "\n".join(prompt_lines)
    gpt_model = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": system_role},
            {"role": "user", "content": diagnosis_text},  # 이전 진단 결과 그대로 입력
        ],
        "max_tokens": 1800,
    }

    return call_openai_api(gpt_model, openai_key)

def self_diagnosis_response(answers, openai_key, gender, age, title):
    print(f"answers {answers}")
    print(f"성별: {gender}, 나이: {age}")
    print(f"title: {title}")
    system_role = f"""
    다음은 {age}세 {gender} {title} 일반 진단 응답 결과입니다.
    각 문항은 1~4점으로 응답되며, 4점에 가까울수록 해당 문제의 심각도가 높음을 의미합니다.

    다음 3가지 항목으로 **1000자 이내**로 간결하게 정리해 주세요:

    1. **심리 상태 요약 및 주요 문제 영역**  
    2. **특이사항 및 위험 징후**  
    3. **상담 권장 여부 및 간단한 조언**

    - 문장 중 강조가 필요한 핵심 단어나 문장은 `**굵게**` 표기해 주세요 (예: **불안**, **자존감 저하**, **전문가 상담 권장** 등).
    - 일반 사용자가 읽기 쉬운 문체로 작성해 주세요.

    응답 데이터:
    {json.dumps(answers, ensure_ascii=False)}
    """

    gpt_model = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": system_role},
            {"role": "user", "content": "상기 응답에 대한 심리 평가를 진행해주세요."}
        ],
        "max_tokens": 1800,
    }

    return call_openai_api(gpt_model, openai_key)

def self_diagnosis_response_detailed(answers, openai_key, gender, age, title):
    system_prompt = f"""
    다음은 {age}세 {gender} {title} 상세 진단 응답입니다.
    각 문항은 1~5점으로 응답되며, 점수가 높을수록 해당 영역의 어려움이 크다는 의미입니다.

    내담자의 응답을 기반으로 다음 3가지 항목을 중심으로 **1000자 이내로 간결하게 요약**해 주세요:

    1. **전반적인 심리 상태 요약 및 문제 영역**  
    2. **주의가 필요한 위험 신호 및 특이사항** (예: 자살사고, 공허감, 극심한 불안 등)  
    3. **상담 권장 여부 및 간단한 정서적 조언**

    - 핵심 키워드는 `**굵게**` 표시해 주세요 (예: **우울 고위험**, **자살사고**, **불안**, **전문가 상담 필요** 등).
    - 일반 사용자가 이해할 수 있도록 쉽게 서술해 주세요.
    - 항목별로 줄바꿈하여 구성해 주세요.

    응답 데이터:
    {json.dumps(answers, ensure_ascii=False, indent=2)}
    """

    gpt_model = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": "이 상세 응답을 기반으로 심층 심리 평가 보고서를 작성해주세요."}
        ],
        "max_tokens": 2000
    }

    return call_openai_api(gpt_model, openai_key)

def get_basic_gpt4o_response(prompt, openai_key):

    # OpenAI 모델 요청 데이터 구성
    gpt_model = {
        "model": "gpt-4o",
        "messages": [
            {
                "role": "system",
                "content": "너는 검색 기반 질문에 대답하는 AI야."
            },
            {
                "role": "user",
                "content": prompt  # ✅ JSON 변환 추가
            },
        ],
        "max_tokens": 1500,
    }
    return call_openai_api(gpt_model, openai_key)
import re
# 🔹 OpenAI API 호출 함수 (GPT 응답에서 SQL 쿼리만 추출)
def call_openai_api2(gpt_model, openai_key, max_retries=5):
    retry_count = 0
    while retry_count < max_retries:
        try:
            response = requests.post(
                "https://api.openai.com/v1/chat/completions",
                json=gpt_model,
                headers={
                    "Authorization": f"Bearer {openai_key}",
                    "Content-Type": "application/json",
                },
            )
            response.raise_for_status()  # 오류 발생 시 예외 처리
            response_text = response.json()["choices"][0]["message"]["content"].strip()
            
            # 🔹 SQL 코드만 추출하는 정규식 적용
            sql_match = re.search(r"```sql\n(.*?)\n```", response_text, re.DOTALL)
            if sql_match:
                return sql_match.group(1).strip()
            else:
                return response_text.strip()  # SQL만 반환

        except requests.exceptions.RequestException as error:
            retry_count += 1
            wait_time = 2 ** retry_count
            logger.error(f"Error calling OpenAI API (attempt {retry_count}/{max_retries}): {error}. Retrying in {wait_time} seconds...")
            time.sleep(wait_time)

    # 최대 재시도 초과 시 에러 응답 반환
    response = {
        "status": "err",
        "answer": "openai 네트워크 지연"
    }
    json_response = json.dumps(response, ensure_ascii=False)
    return Response(json_response, content_type="application/json")
# 모듈의 함수들 내보내기
__all__ = ["get_compress_gpt4o_response", "get_keyword_gpt4o_response", "get_keyword_gpt4o_response", "get_sql_gpt4o_response", "get_basic_gpt4o_response", "get_basic_keyword_gpt4o_response", "get_pdf_gpt4o_response", "get_psychology_response", "get_psychology_prescription", "self_diagnosis_response", "self_diagnosis_response_detailed", "self_diagnosis_response_detailed", "get_business_compatibility_response", "get_fortune_telling_detail_response"]
