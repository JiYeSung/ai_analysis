import csv
import os
import json
import ast  # 안전한 문자열 → Python 객체 변환

# CSV 파일 경로 설정
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__)))
CSV_FILE_PATH = os.path.join(ROOT_DIR, "examples.csv")
CSV_SHORT_FILE_PATH = os.path.join(ROOT_DIR, "examples_short.csv")
CSV_KEYWORD_FILE_PATH = os.path.join(ROOT_DIR, "keyword_summation.csv")
import re


def remove_trailing_commas(s):
    """
    객체나 배열의 끝부분에 있는 불필요한 쉼표를 제거합니다.
    예:  {"a": 1,}  -> {"a": 1}
         [1, 2,]    -> [1, 2]
    """
    # 객체나 배열의 끝에 있는 쉼표를 제거
    return re.sub(r',\s*(\]|\})', r'\1', s)

def fix_json_format(json_str):
    """CSV에서 읽어온 문자열을 JSON으로 변환하면서 흔한 오류들을 수정"""
    try:
        # 1. BOM 및 양쪽 공백 제거
        json_str = json_str.lstrip('\ufeff').strip()
        
        # 2. 바깥쪽 큰따옴표가 감싸져 있으면 제거 (CSV 필드라면)
        if json_str.startswith('"') and json_str.endswith('"'):
            json_str = json_str[1:-1]
        
        # 3. CSV 내부 이중 인용부호를 단일 큰따옴표로 변환
        json_str = json_str.replace('""', '"')
        
        # 4. (불필요한) 작은따옴표를 큰따옴표로 치환하는 코드는 제거합니다.
        # json_str = json_str.replace("'", '"')
        
        # 5. 불필요한 트레일링 콤마 제거
        json_str = remove_trailing_commas(json_str)
        
        # 6. 개행 문자 및 캐리지 리턴 제거
        json_str = json_str.replace("\n", " ").replace("\r", " ")
        
        # 디버그: 최종 문자열의 앞부분 확인 (원하는 위치가 있다면 char 위치도 확인)
        # print("DEBUG final JSON string (first 300 chars):", json_str[:300])
        
        # 7. JSON 변환 시도
        return json.loads(json_str)
    
    except json.JSONDecodeError as e:
        print("❌ json.loads 변환 실패:", e)
        try:
            # 8. ast.literal_eval 시도
            return ast.literal_eval(json_str)
        except Exception as ex:
            print(f"❌ ast.literal_eval 변환 실패: {ex}")
            # 에러가 발생한 위치의 일부 문자열 출력 (디버깅 용도)
            print("🚨 원본 문자열 일부:", json_str[2950:2980])
            return None

def load_examples_from_csv(csv_filename):
    """CSV에서 예제 데이터를 불러오는 함수"""
    examples = []
    
    if not os.path.exists(csv_filename):
        print(f"❌ CSV 파일이 존재하지 않습니다: {csv_filename}")
        return []

    try:
        with open(csv_filename, mode="r", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            for row in reader:
                input_text = row.get("input", "").strip()
                output_json = row.get("output", "").strip()
                # print(f"📢 output_json: {output_json}\n")
                # JSON 오류 자동 수정
                fixed_json = fix_json_format(output_json)

                if fixed_json is None:
                    print(f"⚠️ JSON 변환 오류 발생 (자동 복구 실패) - {output_json[:100]}...")  # 100자까지만 출력
                    continue  # 변환 실패한 항목은 건너뜀

                examples.append((input_text, fixed_json))
        
        return examples

    except Exception as e:
        print(f"🚨 CSV 파일을 읽는 중 오류 발생: {e}")
        return []
# ✅ 불러온 예제를 프롬프트
def load_prompt_template(template_key="compress_full", path="prompt/prompt_templates.json"):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
        return data.get(template_key, {}).get("guideline", {})
# 불러온 예제를 프롬프트에 포함
def generate_dynamic_prompt():
    examples = load_examples_from_csv(CSV_FILE_PATH)
    guideline = load_prompt_template("compress_full")  # 🔄 JSON에서 불러오기
    prompt_lines = []

    # 📌 제목
    if "title" in guideline:
        prompt_lines.append(guideline["title"])

    # 📌 규칙
    if "rules" in guideline:
        prompt_lines.append(f"\n📌 {guideline['rules']['title']}")
        prompt_lines.extend(guideline["rules"]["detail"])

    # 📌 주의사항
    if "caution" in guideline:
        prompt_lines.append(f"\n📌 {guideline['caution']['title']}")
        prompt_lines.extend(guideline["caution"]["detail"])
        
    # 📌 JSON 구조 가이드라인
    if "json_schema" in guideline:
        prompt_lines.append("\n📌 JSON 구조 가이드라인")
        schema = json.dumps(guideline["json_schema"], ensure_ascii=False, indent=2)
        prompt_lines.append(f"```json\n{schema}\n```")

    # 📌 출력 길이 제한
    if "detail_guideline" in guideline:
        prompt_lines.append(f"\n📌 {guideline['detail_guideline']['title']}")
        prompt_lines.extend(guideline["detail_guideline"]["detail"])

    # 📌 예제 출력 가이드
    if "print_guideline" in guideline:
        prompt_lines.append(f"\n📌 {guideline['print_guideline']['title']}")
        prompt_lines.extend(guideline["print_guideline"]["detail"])

    for idx, (input_text, output_json) in enumerate(examples):
            prompt_lines.append(f"\n### 예제 입력 (대화 내용) {idx+1} 입력\n{input_text}\n")
            prompt_lines.append(f"\n### 예제 출력 {idx+1} 출력\n```json\n{json.dumps(output_json, ensure_ascii=False, indent=2)}\n```")
    # 📌 결과 출력 가이드라인
    if "result_prompt_guideline" in guideline:
        prompt_lines.extend(guideline["result_prompt_guideline"])
    return "\n".join(prompt_lines)

# 불러온 예제를 간단 요약 프롬프트에 포함
def generate_short_prompt():
    examples = load_examples_from_csv(CSV_SHORT_FILE_PATH)
    guideline = load_prompt_template("compress_short")  # 🔄 JSON에서 불러오기
    prompt_lines = []

    # 📌 제목
    if "title" in guideline:
        prompt_lines.append(guideline["title"])
    # 📌 규칙
    if "rules" in guideline:
        prompt_lines.append(f"\n📌 {guideline['rules']['title']}")
        prompt_lines.extend(guideline["rules"]["detail"])
    # 📌 주의사항
    if "caution" in guideline:
        prompt_lines.append(f"\n📌 {guideline['caution']['title']}")
        prompt_lines.extend(guideline["caution"]["detail"])
    # 📌 JSON 구조 가이드라인
    if "json_schema" in guideline:
        prompt_lines.append("\n📌 JSON 구조 가이드라인")
        schema = json.dumps(guideline["json_schema"], ensure_ascii=False, indent=2)
        prompt_lines.append(f"```json\n{schema}\n```")    
    # 📌 출력 길이 제한
    if "detail_guideline" in guideline:
        prompt_lines.append(f"\n📌 {guideline['detail_guideline']['title']}")
        prompt_lines.extend(guideline["detail_guideline"]["detail"])    
    # 📌 예제 출력 가이드
    if "print_guideline" in guideline:
        prompt_lines.append(f"\n📌 {guideline['print_guideline']['title']}")
        prompt_lines.extend(guideline["print_guideline"]["detail"])

    for idx, (input_text, output_json) in enumerate(examples):
            prompt_lines.append(f"\n### 예제 입력 (대화 내용) {idx+1} 입력\n{input_text}\n")
            prompt_lines.append(f"\n### 예제 출력 {idx+1} 출력\n```json\n{json.dumps(output_json, ensure_ascii=False, indent=2)}\n```")
    # 📌 결과 출력 가이드라인
    if "result_prompt_guideline" in guideline:
        prompt_lines.extend(guideline["result_prompt_guideline"])
    return "\n".join(prompt_lines)

# 불러온 예제를 핵심심 요약 프롬프트에 포함
def generate_keyword_prompt():
    examples = load_examples_from_csv(CSV_KEYWORD_FILE_PATH)
    guideline = load_prompt_template("compress_keyword")  # 🔄 JSON에서 불러오기
    prompt_lines = []

    # 📌 제목
    if "title" in guideline:
        prompt_lines.append(guideline["title"])
    # 📌 규칙
    if "rules" in guideline:
        prompt_lines.append(f"\n📌 {guideline['rules']['title']}")
        prompt_lines.extend(guideline["rules"]["detail"])
    # 📌 주의사항
    if "caution" in guideline:
        prompt_lines.append(f"\n📌 {guideline['caution']['title']}")
        prompt_lines.extend(guideline["caution"]["detail"])
        # 📌 JSON 구조 가이드라인
    if "json_schema" in guideline:
        prompt_lines.append("\n📌 JSON 구조 가이드라인")
        schema = json.dumps(guideline["json_schema"], ensure_ascii=False, indent=2)
        prompt_lines.append(f"```json\n{schema}\n```")    
    # 📌 출력 길이 제한
    if "detail_guideline" in guideline:
        prompt_lines.append(f"\n📌 {guideline['detail_guideline']['title']}")
        prompt_lines.extend(guideline["detail_guideline"]["detail"])   
    # 📌 예제 출력 가이드
    if "print_guideline" in guideline:
        prompt_lines.append(f"\n📌 {guideline['print_guideline']['title']}")
        prompt_lines.extend(guideline["print_guideline"]["detail"])

    for idx, (input_text, output_json) in enumerate(examples):
            prompt_lines.append(f"\n### 예제 입력 (대화 내용) {idx+1} 입력\n{input_text}\n")
            prompt_lines.append(f"\n### 예제 출력 {idx+1} 출력\n```json\n{json.dumps(output_json, ensure_ascii=False, indent=2)}\n```")
    # 📌 결과 출력 가이드라인
    if "result_prompt_guideline" in guideline:
        prompt_lines.extend(guideline["result_prompt_guideline"])
    return "\n".join(prompt_lines)

def generate_fortune_business_compatibility_prompt():
    guideline = load_prompt_template("fortune_business_compatibility")  # 🔄 JSON에서 불러오기
    prompt_lines = []
    # 📌 제목
    if "title" in guideline:
        prompt_lines.append(guideline["title"])

    # 📌 시작 규칙
    if "start_rule" in guideline:
        prompt_lines.append("")  # 줄 바꿈
        prompt_lines.extend(guideline["start_rule"])
    # 📌 분석 방식
    rules = guideline.get("rules", {})
    if rules:
        prompt_lines.append(f"\n📌 {rules.get('title', '')}")
        for rule in rules.get("detail", []):
            prompt_lines.append(rule)

    # 📌 사용자 제공 정보
    user_info = guideline.get("user_info_rules", {})
    if user_info:
        prompt_lines.append(f"\n🧾 {user_info.get('title', '')}")
        for item in user_info.get("detail", []):
            prompt_lines.append(item)
    # 📌 출력 형식 예시
    output_schema = guideline.get("output_schema", {})
    if output_schema:
        prompt_lines.append(f"\n🎯 {output_schema.get('title', '')}")
        example = output_schema.get("example")
        if example:
            json_text = json.dumps(example, indent=4, ensure_ascii=False)
            prompt_lines.append("```json\n" + json_text + "\n```")
            
    # 📌 항목별 작성 방식
    option_info = guideline.get("option_info_rules", {})
    if option_info:
        prompt_lines.append(f"\n{option_info.get('title', '**항목별 작성 방식**')}")
        for section, content in option_info.get("detail", {}).items():
            prompt_lines.append(f'- "{section}":')
            if isinstance(content, list):
                for line in content:
                    prompt_lines.append(f"    {line}")
            elif isinstance(content, dict):
                for sub_key, sub_list in content.items():
                    prompt_lines.append(f"    - {sub_key}:")
                    for line in sub_list:
                        prompt_lines.append(f"        {line}")

    # 📌 주의사항
    caution = guideline.get("caution", {})
    if caution:
        prompt_lines.append(f"\n{caution.get('title', '🚫 주의사항')}")
        for item in caution.get("detail", []):
            prompt_lines.append(item)

    return "\n".join(prompt_lines)

# ✅ 동적으로 구성된 프롬프트 저장=
DYNAMIC_COMPRESS_GUIDE_PROMPT = generate_dynamic_prompt()
DYNAMIC_COMPRESS_SHORT_PROMPT = generate_short_prompt()
DYNAMIC_COMPRESS_KEYWORD_PROMPT = generate_keyword_prompt()
DYNAMIC_FORTUNE_COMPATIBILITY_PROMPT = generate_fortune_business_compatibility_prompt()