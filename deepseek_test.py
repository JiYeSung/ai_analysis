from transformers import AutoModelForCausalLM, AutoTokenizer, AutoConfig
import torch
import os
import subprocess
from dotenv import load_dotenv

# 🔹 .env 환경 변수 로드
env_path = "C:/Users/qorkr/smart_market_service_demo/.env"
load_dotenv(dotenv_path=env_path)

# 🔹 Google Cloud 서비스 계정 키 설정
json_key_path = os.getenv("DEEPSEEK_CONNECT_ROOT")
hf_token_path = os.getenv("HUGGINGFACE_API_TOKEN")
print("json_key_path:", json_key_path)

# 🔹 환경 변수로 인증 정보 설정
os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = json_key_path

# Hugging Face 액세스 토큰 설정
os.environ["HF_TOKEN"] = hf_token_path

# 모델 이름
model_name = "deepseek-ai/DeepSeek-R1"

# GCS 버킷 및 경로 설정
GCS_BUCKET = "my-deepseek"
GCS_MODEL_PATH = f"gs://{GCS_BUCKET}/deepseek-r1"

# 🔹 CPU 강제 사용 설정
device = torch.device("cpu")  # ✅ GPU가 아닌 CPU로 강제 실행

# 🔹 모델 구성 불러오기
config = AutoConfig.from_pretrained(model_name, trust_remote_code=True)

# 🔹 **FP8 Quantization 설정 제거**
if hasattr(config, 'quantization_config'):
    del config.quantization_config  # ✅ GPU 전용 설정 제거

# 🔹 모델 및 토크나이저 다운로드 (CPU에서 실행)
tokenizer = AutoTokenizer.from_pretrained(model_name, trust_remote_code=True, token=os.getenv("HF_TOKEN"))
model = AutoModelForCausalLM.from_pretrained(
    model_name,
    config=config,  # ✅ 수정된 설정 적용
    trust_remote_code=True,
    token=os.getenv("HF_TOKEN"),
    device_map={"": "cpu"},  # ✅ CPU에서만 실행하도록 설정
    torch_dtype=torch.float32  # ✅ CPU에서는 float32 사용 (bfloat16, fp16 불가)
)

# 🔹 RAM(메모리)에서 모델을 저장한 후 GCS에 직접 업로드
TEMP_MODEL_PATH = "C:/Temp/deepseek-r1" if os.name == "nt" else "/dev/shm/deepseek-r1"
os.makedirs(TEMP_MODEL_PATH, exist_ok=True)

tokenizer.save_pretrained(TEMP_MODEL_PATH)
model.save_pretrained(TEMP_MODEL_PATH)

# 🔹 GCS로 업로드 (gsutil 사용)
subprocess.run(["gsutil", "-m", "cp", "-r", TEMP_MODEL_PATH, GCS_MODEL_PATH])

print(f"✅ 모델이 GCS에 직접 업로드됨! ({GCS_MODEL_PATH})")
