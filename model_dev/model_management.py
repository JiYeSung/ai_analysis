# model_manager.py
from datetime import datetime, timedelta
import json
import os

MODEL_STATUS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model_status.json")

def load_model_status():
    try:
        print("📍 읽은 파일 경로:", MODEL_STATUS_FILE)
        with open(MODEL_STATUS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except:
        return {"current_model": "gpt-4o", "gpt4o_last_fail_time": None}

def save_model_status(status):
    with open(MODEL_STATUS_FILE, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=2)

def should_retry_gpt4o(last_fail_time_str):
    if not last_fail_time_str:
        return True
    try:
        last_time = datetime.fromisoformat(last_fail_time_str)
        return datetime.now() - last_time > timedelta(minutes=1)
    except Exception:
        return True

# model_management.py에 추가
def should_retry_o3mini(last_fail_time_str):
    if not last_fail_time_str:
        return True
    try:
        last_time = datetime.fromisoformat(last_fail_time_str)
        return datetime.now() - last_time > timedelta(minutes=1)
    except Exception:
        return True

def get_next_model_after_failure(current_model):
    if current_model == "gpt-4o":
        return "o3-mini"
    elif current_model == "o3-mini":
        return "gpt-4o-mini"
    else:
        return "o3-mini"
