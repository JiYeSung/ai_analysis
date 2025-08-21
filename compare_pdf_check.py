import os
import json
import re
from flask import Flask, render_template, request, jsonify
from werkzeug.utils import secure_filename
from google.cloud import vision, storage
from dotenv import load_dotenv

# ✅ 환경 변수 로드
load_dotenv()
json_key_path = os.getenv("GOOGLE_VISION_ROOT")
if not json_key_path:
    raise ValueError("❌ .env에서 GOOGLE_VISION_ROOT 값을 가져오지 못했습니다. .env 파일을 확인하세요.")

os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = json_key_path
if not os.path.exists(json_key_path):
    raise FileNotFoundError(f"❌ JSON 키 파일을 찾을 수 없습니다: {json_key_path}")

# ✅ Flask 설정
app = Flask(__name__)
UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

# ✅ Cloud Storage 설정
GCS_BUCKET_NAME = "linkandglober-vision-pdf-bucket"
GCS_OUTPUT_PREFIX = "vision_ocr_results"

def clean_text(text):
    lines = text.split("\n")
    cleaned_lines = []
    seen_lines = set()

    for line in lines:
        line = line.strip()
        if not line or line.isdigit() or line in ["S", "$", "✓", "√"]:
            continue
        if re.match(r"(aasb corp|AasB corp|Do not reproduce|Beyond the First and Best!|TABLE OF CONTENTS|Thank you)", line, re.IGNORECASE):
            continue
        if re.match(r"^[^a-zA-Z0-9가-힣]+$", line):
            continue
        line = line.replace("▶", "").replace("ㆍ", "").strip()
        if line in seen_lines:
            continue
        seen_lines.add(line)
        cleaned_lines.append(line)
    return cleaned_lines

def structure_text(lines):
    structured_data = {}
    current_section = None

    for line in lines:
        if re.match(r"^#\d+\.|^\d+[-.]?\d*\s*[\w가-힣]+", line):
            current_section = line.strip()
            structured_data[current_section] = []
        elif current_section:
            if not structured_data[current_section] or structured_data[current_section][-1] != line:
                structured_data[current_section].append(line)
    return {key: val for key, val in structured_data.items() if val}

def process_ocr_results(ocr_text):
    cleaned_lines = clean_text(ocr_text)
    structured_data = structure_text(cleaned_lines)
    return structured_data

def download_ocr_results_from_gcs():
    print("📂 OCR 결과 가져오는 중...")
    storage_client = storage.Client()
    bucket = storage_client.bucket(GCS_BUCKET_NAME)
    blobs = list(bucket.list_blobs(prefix=GCS_OUTPUT_PREFIX))
    
    if not blobs:
        return "⚠️ OCR 결과 파일을 찾을 수 없습니다."
    
    extracted_text = ""
    for blob in blobs:
        if blob.name.endswith(".json"):
            ocr_result = json.loads(blob.download_as_text())
            for response in ocr_result.get("responses", []):
                if "fullTextAnnotation" in response:
                    extracted_text += response["fullTextAnnotation"]["text"] + "\n"
    return process_ocr_results(extracted_text)

def upload_to_gcs(local_path, filename):
    storage_client = storage.Client()
    bucket = storage_client.bucket(GCS_BUCKET_NAME)
    blob = bucket.blob(filename)
    blob.upload_from_filename(local_path)
    return f"gs://{GCS_BUCKET_NAME}/{filename}"

def extract_text_from_google_vision(gcs_uri):
    print(f"🔍 Google Vision OCR 시작: {gcs_uri}")
    client = vision.ImageAnnotatorClient()
    gcs_source = vision.GcsSource(uri=gcs_uri)
    gcs_destination = vision.GcsDestination(uri=f"gs://{GCS_BUCKET_NAME}/{GCS_OUTPUT_PREFIX}/")
    input_config = vision.InputConfig(gcs_source=gcs_source, mime_type="application/pdf")
    output_config = vision.OutputConfig(gcs_destination=gcs_destination, batch_size=1)
    async_request = vision.AsyncAnnotateFileRequest(
        features=[vision.Feature(type_=vision.Feature.Type.DOCUMENT_TEXT_DETECTION)],
        input_config=input_config,
        output_config=output_config
    )
    operation = client.async_batch_annotate_files(requests=[async_request])
    print("⏳ OCR 분석 요청 완료. 결과 대기 중...")
    try:
        operation.result(timeout=300)
    except Exception as e:
        print(f"❌ OCR 처리 중 오류 발생: {str(e)}")
        return None
    return download_ocr_results_from_gcs()

@app.route("/", methods=["GET", "POST"])
def index():
    summary = None
    if request.method == "POST":
        file = request.files.get("file")
        if not file:
            return render_template("index.html", text="⚠️ 파일이 없습니다.")
        filename = secure_filename(file.filename)
        filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)
        file.save(filepath)
        gcs_uri = upload_to_gcs(filepath, filename)
        extracted_text = extract_text_from_google_vision(gcs_uri)
        summary = extracted_text if extracted_text else "⚠️ OCR 분석 결과를 가져오지 못했습니다."
    return render_template("index.html", text=summary)

if __name__ == "__main__":
    app.run(debug=True)
