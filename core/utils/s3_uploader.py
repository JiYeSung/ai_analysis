import boto3
import os
from dotenv import load_dotenv
load_dotenv()

# S3 설정 추가
AWS_ACCESS_KEY = os.getenv("AWS_ACCESS_KEY")
AWS_SECRET_KEY = os.getenv("AWS_SECRET_KEY")
REGION_NAME = 'ap-northeast-2'
BUCKET_NAME = 'dagolo-stt-files'

s3 = boto3.client('s3',
    aws_access_key_id=AWS_ACCESS_KEY,
    aws_secret_access_key=AWS_SECRET_KEY,
    region_name=REGION_NAME
)

def upload_to_s3(file_path, s3_key):
    s3.upload_file(
        Filename=file_path,
        Bucket=BUCKET_NAME,
        Key=s3_key,
        ExtraArgs={
            'ContentType': 'audio/m4a'
        }
    )
    return f"https://{BUCKET_NAME}.s3.{REGION_NAME}.amazonaws.com/{s3_key}"
