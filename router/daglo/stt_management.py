# -*- coding: utf-8 -*-
from flask import Blueprint, request, jsonify
import os
from dotenv import load_dotenv
import requests
from pydub import AudioSegment
import time
import logging
from core.utils.s3_uploader import upload_to_s3
# 로깅 설정
logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)
handler = logging.FileHandler('indexer.log', encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger.addHandler(handler)
# 운영 환경 여부 확인
# Flask 앱 생성 및 환경 변수 로드
# app = Flask(__name__, static_folder="static", template_folder="templates")
load_dotenv()
DAGLO_API_TOKEN = os.getenv("DAGLO_API_TOKEN")
UPLOAD_FOLDER = '/home/ec2-user/smart_market_service_demo/static/uploads'
DOMAIN = 'https://nabs.kr'  # ← 실제 도메인으로 변경

api_key = os.getenv("OPENAI_API_KEY")
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from core.utils.ai_summary_service import summarize_transcript
# Blueprint 내부에 따로 적용될 limiter 인스턴스
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["30 per minute"]
)
dagloctr_bp = Blueprint('dagloctr_bp', __name__, url_prefix='/daglo_ctr')
# 마인드헤이븐 ai 노트 요약
from db.mindhaven.stt_crud import insert_ai_note_summary
# 나비서 ai 노트 요약
from db.navi.ainote.crud import create_ainote, update_ainote_summary
from threading import Thread

import os, uuid

def run_summary_async(record_idx, transcript, user_id, trans_result_lang, end_time=None):
    try:
        summary_result = summarize_transcript(text=transcript, trans_result_lang=trans_result_lang, user_id=user_id)
        update_ainote_summary(record_idx, summary_result, status='1',end_time=end_time)
        print(f"✅ 요약 완료 및 DB 저장: recordIdx={record_idx}")
    except Exception as e:
        print(f"❌ 요약 또는 DB 업데이트 실패: {e}")


def cleanup_audio_files(filename):
    try:
        webm_path = os.path.join(UPLOAD_FOLDER, f"{filename}.webm")
        wav_path = os.path.join(UPLOAD_FOLDER, f"{filename}.wav")

        if os.path.exists(webm_path):
            os.remove(webm_path)
            print(f"🗑️ 삭제 완료: {webm_path}")
        if os.path.exists(wav_path):
            os.remove(wav_path)
            print(f"🗑️ 삭제 완료: {wav_path}")
    except Exception as e:
        print("⚠️ 파일 삭제 오류:", e)
from datetime import datetime
from zoneinfo import ZoneInfo  # Python 3.9+
def handle_stt_sync(user_id, trans_result_lang, rid, filename, service_type='mindhaven', start_time=None):
    if user_id is None:
        user_id = "test"
    else:
        user_id = str(user_id)

    daglo_api = 'https://apis.daglo.ai/stt/v1/async/transcripts'
    poll_url = f"{daglo_api}/{rid}"
    headers = {
        'Authorization': f'Bearer {DAGLO_API_TOKEN}'
    }
    timeout_secs = 180
    interval = 2
    elapsed = 0
    print("====================================================trans_result_lang===========================================================: ", trans_result_lang)
    while elapsed < timeout_secs:
        try:
            result_resp = requests.get(poll_url, headers=headers)
            result_data = result_resp.json()
            progress = result_data.get("progress", 0)
            status = result_data.get("status", "")

            if progress >= 100 and status == "transcribed":
                end_time = datetime.now(ZoneInfo("Asia/Seoul")).replace(tzinfo=None).isoformat(timespec="microseconds")  # 요약 종료 시점
                # print(f"🗑️ result data: {result_data}")
                transcript = result_data.get("sttResults", [{}])[0].get("transcript", "")
                words = result_data.get("sttResults", [{}])[0].get("words", "")
                keywords = result_data.get("sttResults", [{}])[0].get("keywords", "")
                filename_from_text = transcript[:20].strip().replace('\n', ' ').replace('\r', '')
                duration = None
                if not filename_from_text:
                    filename_from_text = f"audio_{uuid.uuid4().hex[:6]}"
                if service_type == "mindhaven":
                    insert_ai_note_summary(
                        cnsl_user_id=user_id,
                        cust_user_id='test',
                        doc_progress='1',
                        file_name=filename_from_text,
                        ai_summary=[],
                        ai_script=transcript,
                        del_flag='N',
                        creat_user_idx=1
                    )
                    cleanup_audio_files(filename)
                    return {"message": "saved to db", "transcript": transcript}

                else:
                    local_audio_path = os.path.join(UPLOAD_FOLDER, f"{filename}.m4a")
                    s3_key = f"uploads/naviseo/{filename}.m4a"
                    audio_url = upload_to_s3(local_audio_path, s3_key)
                    # ✅ 로컬 파일 삭제
                    try:
                        audio = AudioSegment.from_file(local_audio_path, format="m4a")
                        duration = int(round(audio.duration_seconds))
                        os.remove(local_audio_path)
                        print(f"🗑️ 로컬 파일 삭제됨: {local_audio_path}")
                    except Exception as e:
                        print(f"⚠️ 로컬 파일 삭제 실패: {e}")
                        duration = None
                    record_idx = create_ainote(
                        user_idx=user_id,
                        title=filename_from_text,
                        summeryStatus='0',
                        audioPath=audio_url,
                        startTime=start_time,  # ✅ 추가
                        keywords=keywords,
                    )
                    if record_idx:
                        run_summary_async(record_idx, transcript, user_id, trans_result_lang, end_time)
                    return {
                        "message": "transcribed",
                        "transcript": transcript,
                        "raw": result_data,
                        "record_idx": record_idx,
                        "duration": duration  # ✅ 추가
                    }

        except Exception as e:
            print("❌ STT 폴링 오류:", e)

        time.sleep(interval)
        elapsed += interval

    return {"error": "timeout", "message": "STT 완료되지 않음"}

@dagloctr_bp.route('/upload-audio', methods=['POST'])
@limiter.limit("30 per minute")
def upload_audio():
    start_time = datetime.now(ZoneInfo("Asia/Seoul")).replace(tzinfo=None).isoformat(timespec="microseconds")
    try:
        service_type = request.form.get("service_type")
        language_type = request.form.get("language_type")
        translation_language_type = request.form.get("translation_language_type")
        webm_file = request.files['audio']
        user_id = request.form['user_id']
        logger.debug(f"📥 받은 user_id: {user_id}, 파일명: {webm_file.filename}, service_type: {service_type}, language_type: {language_type}")
        
        filename = str(uuid.uuid4())
        # ✅ result_lang 기본값 설정 (예: 한국어로 설정)
        result_lang = "ko-KR"
        if language_type:
            result_lang = language_type

        trans_result_lang = "ko-KR"  # 기본값 설정
        if translation_language_type:
            trans_result_lang = translation_language_type  # 기본값 설정


        logger.debug(f"📥 받은 result_lang: {result_lang}")
        if service_type == "mindhaven":
            # .webm으로 저장
            webm_path = os.path.join(UPLOAD_FOLDER, f"{filename}.webm")
            wav_path = os.path.join(UPLOAD_FOLDER, f"{filename}.wav")
            webm_file.save(webm_path)

            # webm → wav 변환
            audio = AudioSegment.from_file(webm_path, format='webm')
            audio.export(wav_path, format="wav",
                        parameters=["-ac", "1", "-ar", "16000", "-sample_fmt", "s16"])
            audio_url = f"{DOMAIN}/static/uploads/{filename}.wav"

        elif service_type == "naviseo":
            input_ext = webm_file.filename.split('.')[-1].lower()
            raw_path = os.path.join(UPLOAD_FOLDER, f"{filename}.{input_ext}")
            webm_file.save(raw_path)

            if input_ext == "m4a":
                # 변환 없이 그대로 사용
                audio_url = f"{DOMAIN}/static/uploads/{filename}.m4a"
            else:
                # 변환 필요
                wav_path = os.path.join(UPLOAD_FOLDER, f"{filename}.wav")
                audio = AudioSegment.from_file(raw_path)
                audio.export(wav_path, format="wav",
                            parameters=["-ac", "1", "-ar", "16000", "-sample_fmt", "s16"])
                audio_url = f"{DOMAIN}/static/uploads/{filename}.wav"

        daglo_api = 'https://apis.daglo.ai/stt/v1/async/transcripts'
        headers = {
            'Authorization': f'Bearer {DAGLO_API_TOKEN}',
            'Content-Type': 'application/json'
        }
        payload = {"audio": {
                   "source": {"url": audio_url}},     
                   "nlpConfig": {
                        "keywordExtraction": {
                            "enable": True
                        }
                    },                    
                    "sttConfig": {
                            "language": result_lang
                    }
                }

        daglo_resp = requests.post(daglo_api, headers=headers, json=payload)
        daglo_data = daglo_resp.json()
        rid = daglo_data.get("rid")
        print("✅ rid:", rid)

        if not rid:
            return jsonify({"error": "Daglo rid 없음", "details": daglo_data}), 500
        # 2. 완료될 때까지 기다리는 동기 처리
        if service_type == "naviseo":
            result = handle_stt_sync(user_id, trans_result_lang, rid, filename, service_type, start_time=start_time)
            return jsonify(result), 200 if "transcript" in result else 504
        else:
            Thread(target=handle_stt_sync, args=(user_id, trans_result_lang, rid, filename, service_type), daemon=True).start()
            return jsonify({"status": "processing", "rid": rid}), 202

    except Exception as e:
        print("❌ 서버 처리 예외:", str(e))
        return jsonify({"error": "서버 내부 오류", "details": str(e)}), 500
