# log_helper.py
import logging
import os

def get_logger(log_filename):
    logger = logging.getLogger(log_filename)
    logger.setLevel(logging.DEBUG)

    # 핸들러가 중복 등록되지 않도록 방지
    if not logger.handlers:
        log_path = os.path.join("logs", log_filename)
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        handler = logging.FileHandler(log_path, encoding="utf-8")
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    return logger
