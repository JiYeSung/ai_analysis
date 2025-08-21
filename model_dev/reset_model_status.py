# reset_model_status.py
import json
import os

model_status = {
    "current_model": "gpt-4o",
    "gpt4o_last_fail_time": "",
    "o3mini_last_fail_time": "",
    "gpt4omini_last_fail_time": "",
    "retry_gpt4o_once": True,
    "retry_o3mini_once": True,
    "retry_gpt4omini_once": True,
    "gpt4o_fail_count": 0,
    "o3mini_fail_count": 0,
    "gpt4omini_fail_count": 0
}

status_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model_status.json")

with open(status_path, "w", encoding="utf-8") as f:
    json.dump(model_status, f, ensure_ascii=False, indent=2)

print("✅ 모델 상태 초기화 완료")
