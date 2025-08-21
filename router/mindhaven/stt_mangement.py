# -*- coding: utf-8 -*-
from flask import Flask, Blueprint, request, jsonify, render_template
from google.cloud import speech
import os
from dotenv import load_dotenv
import requests
from pydub import AudioSegment
import io
import tempfile
import time

# Flask 앱 생성 및 환경 변수 로드
# app = Flask(__name__, static_folder="static", template_folder="templates")
load_dotenv()
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

# Google TTS & STT 클라이언트 생성
json_key_path = os.getenv("GOOGLE_VISION_ROOT")
# Blueprint 내부에 따로 적용될 limiter 인스턴스
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["30 per minute"]
)
mindstt_bp = Blueprint('mindstt_bp', __name__, url_prefix='/mind/stt')
stt_client = speech.SpeechClient.from_service_account_file(json_key_path)

# 홈 라우트
# @mindstt_bp.route("/", methods=["GET"])
# def home():
#     return render_template("dashboard.html")

# 🔹 STT 데이터를 5분 단위로 관리
stt_transcripts = []  
stt_file_counter = 1  # 🔹 STT 파일 번호
last_save_time = time.time()  # 🔹 마지막 STT 저장 시점
stt_folder = "stt_logs"  # 🔹 STT 파일 저장 폴더

# 폴더 생성 (없을 경우)
if not os.path.exists(stt_folder):
    os.makedirs(stt_folder)

def convert_audio_to_wav(audio_file):
    """오디오를 WAV(16-bit PCM)로 변환"""
    temp_wav = tempfile.NamedTemporaryFile(delete=False, suffix=".wav").name
    audio = AudioSegment.from_file(audio_file)
    audio = audio.set_frame_rate(16000).set_channels(1).set_sample_width(2)  # 16-bit PCM
    audio.export(temp_wav, format="wav")
    return temp_wav

def transcribe_streaming(audio_file):
    """Google STT API를 이용한 음성 변환"""
    wav_path = convert_audio_to_wav(audio_file)  

    config = speech.RecognitionConfig(
        encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
        sample_rate_hertz=16000,
        language_code="ko-KR",
        enable_automatic_punctuation=True,
    )

    with open(wav_path, "rb") as audio_stream:
        audio_content = audio_stream.read()

    audio = speech.RecognitionAudio(content=audio_content)
    response = stt_client.recognize(config=config, audio=audio)

    transcript = " ".join([result.alternatives[0].transcript for result in response.results])
    return transcript.strip()

@mindstt_bp.route("/save-stt-partial", methods=["POST"])
@limiter.limit("30 per minute")  # 분당 30회 제한
def save_stt_partial():
    """1분마다 sum_text.txt에 현재까지의 STT 데이터를 저장"""
    text = request.form.get("text")  # 🔹 클라이언트에서 보낸 STT 데이터

    if not text or text.strip() == "":
        return jsonify({"status": "no-data", "message": "현재까지 인식된 STT 데이터 없음"}), 200

    sum_text_path = os.path.join(stt_folder, "sum_text.txt")

    try:
        # 🔥 기존 파일이 있다면 추가, 없다면 새로 생성 (누적 저장)
        with open(sum_text_path, "a", encoding="utf-8") as file:
            file.write(text.strip() + "\n")

        print(f"📁 STT 데이터 자동 저장됨: {sum_text_path}")
        print(f"📝 추가된 데이터: {text.strip()}")

        return jsonify({"status": "success", "message": "STT 데이터가 sum_text.txt에 저장됨"}), 200

    except Exception as e:
        print(f"❌ STT 자동 저장 중 오류 발생: {e}")
        return jsonify({"error": f"STT 자동 저장 중 오류 발생: {str(e)}"}), 500

@mindstt_bp.route("/compress-talk-stt", methods=["POST"])
@limiter.limit("30 per minute")  # 분당 30회 제한
def compress_talk_stt():
    """1분마다 sum_text.txt에 STT 데이터 저장, 멈추기 버튼 누르면 요약 진행"""
    global last_save_time, stt_transcripts

    print("POST 요청 수신: 폼 데이터 ->", request.form)
    print("POST 요청 수신: 파일 목록 ->", request.files)

    is_final = request.form.get("is_final", "no")  # 🔹 최종 요청 여부 확인
    text = request.form.get("text", "").strip()  # 🔹 새로 받은 STT 텍스트
    print("is_final:", is_final)
    print("text:", text)
    if not text and "audio" in request.files:
        audio_file = request.files["audio"]
        text = transcribe_streaming(audio_file)  
        if not text:
            print("🚨 STT 변환 실패")
            return jsonify({"error": "STT 변환 실패"}), 400

    print(f"🎙️ STT 결과 수신: {text}")

    # 🔹 STT 데이터 임시 저장
    stt_transcripts.append(text)  
    print(f"📌 현재 stt_transcripts 내용: {stt_transcripts}")

    print(f"is_final 확인: {is_final}")

    # 🔥 사용자가 "멈추기" 버튼을 눌렀을 때 최종 요약 실행
    if is_final == "yes":
        print(f"🛑 멈추기 버튼 동작 확인")
        sum_text_path = os.path.join(stt_folder, "sum_text.txt")
        full_text = ""

        # 🔹 sum_text.txt 파일이 있는지 확인 후 불러오기
        if os.path.exists(sum_text_path):
            with open(sum_text_path, "r", encoding="utf-8") as file:
                full_text = file.read().strip()
        # 🔹 sum_text.txt의 데이터 + 새 text 합치기
        if full_text and text:
            full_text += " " + text  # 기존 텍스트와 새 텍스트 결합
        elif text:
            full_text = text  # sum_text.txt가 비어 있다면 새 text만 사용
        print(f"📜 최종 STT 텍스트: {full_text}")

        # 🔹 sum_text.txt 파일 삭제 (요약 후 필요 없으므로)
        if os.path.exists(sum_text_path):
            os.remove(sum_text_path)
            print(f"🗑️ sum_text.txt 삭제 완료")

        # 🔹 STT 리스트 초기화 (요약 후 새로운 STT 시작)
        stt_transcripts = []  

        if not full_text.strip():
            return jsonify({"error": "요약할 STT 데이터가 없습니다."}), 400


    return jsonify({"status": "recording", "message": "녹음 중"}), 200  

