import os
from google.cloud import speech_v1p1beta1 as speech
from dotenv import load_dotenv

# 🔹 .env 환경 변수 로드
env_path = "C:/Users/qorkr/smart_market_service_demo/.env"
load_dotenv(dotenv_path=env_path)

# 🔹 Google Cloud 서비스 계정 키 설정
json_key_path = os.getenv("GOOGLE_VISION_ROOT")
os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = json_key_path

# 🔹 Google STT 클라이언트 초기화
stt_client = speech.SpeechClient()

# 🔹 GCS 버킷 설정
GCS_BUCKET_NAME = "smartmarketservice-stt-audio-bucket"
GCS_FILE_NAME = "output_mono.wav"  # ✅ GCS에 업로드된 파일

# 🔹 GCS 파일 URI 생성
gcs_audio_uri = f"gs://{GCS_BUCKET_NAME}/{GCS_FILE_NAME}"
print(f"🎯 GCS 오디오 파일 URI: {gcs_audio_uri}")

def transcribe_audio_from_gcs(gcs_uri):
    """Google STT의 long_running_recognize()를 사용하여 GCS 파일을 변환 (화자 분리 적용)"""
    audio = speech.RecognitionAudio(uri=gcs_uri)

    # 🔹 🔥 화자 분리 설정 (화자 수를 3명으로 고정)
    diarization_config = speech.SpeakerDiarizationConfig(
        enable_speaker_diarization=True,  # ✅ 화자 분리 활성화
        min_speaker_count=2,  # 🔥 최소 화자 수 3명으로 설정
        max_speaker_count=5   # 🔥 최대 화자 수도 3명으로 설정
    )

    config = speech.RecognitionConfig(
        encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,  # GCS에서 직접 읽을 경우 LINEAR16 사용
        sample_rate_hertz=16000,  # 샘플링 레이트
        language_code="ko-KR",  # 한국어
        diarization_config=diarization_config,  # 🔥 화자 분리 설정 추가
        model="default"
    )

    # 🔹 장기 실행 STT 요청
    operation = stt_client.long_running_recognize(config=config, audio=audio)
    print("🔄 음성 변환 작업이 진행 중입니다... (시간이 걸릴 수 있음)")

    # 🔹 결과 대기 (최대 10분)
    response = operation.result(timeout=600)

    # 🔹 화자별 텍스트 정리
    result = response.results[-1]

    words_info = result.alternatives[0].words

    # Printing out the output:
    for word_info in words_info:
        print(f"word: '{word_info.word}', speaker_tag: {word_info.speaker_tag}")

    return result

# 🔹 실행 (GCS에서 직접 변환)
try:
    print("🛠 STT 변환 시작... (화자 분리 포함)")
    final_transcript = transcribe_audio_from_gcs(gcs_audio_uri)

    print("\n✅ 최종 변환된 텍스트 (화자 분리 포함):")
    print(final_transcript)

except Exception as e:
    print(f"❌ STT 변환 중 오류 발생: {e}")
