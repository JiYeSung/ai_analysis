from fastapi import FastAPI, File, UploadFile, Form, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse
import asyncio
import aiohttp
import json
import os
import uuid
import time
import random
from datetime import datetime
from zoneinfo import ZoneInfo
import redis
import logging
from dotenv import load_dotenv
import psutil  # 시스템 리소스 모니터링용

# 환경변수 로드
load_dotenv()

# FastAPI 앱 생성
app = FastAPI(
    title="FastAPI STT Server",
    description="다글로 STT 업로드 전용 비동기 서버",
    version="1.0.0"
)

# Redis 연결 (db=1로 Flask와 분리)
redis_conn = redis.StrictRedis(
    host="localhost", 
    port=6379, 
    db=1, 
    decode_responses=True
)

# 환경변수
DAGLO_API_TOKEN = os.getenv("DAGLO_API_TOKEN")
if not DAGLO_API_TOKEN:
    logger.warning("⚠️ DAGLO_API_TOKEN이 설정되지 않았습니다. STT 기능이 작동하지 않을 수 있습니다.")

UPLOAD_FOLDER = os.path.join(os.getcwd(), "static", "uploads")
DOMAIN = os.getenv("DOMAIN", "http://127.0.0.1:8000")

# 샘플 오디오 파일 URL들 (다글로 S3에서 가져온 실제 파일들)
SAMPLE_URLS = [
    "https://dagolo-stt-files.s3.ap-northeast-2.amazonaws.com/uploads/naviseo/01f605df-51da-499e-bd6f-59a53710b058.m4a",
    "https://dagolo-stt-files.s3.ap-northeast-2.amazonaws.com/uploads/naviseo/020f5b11-17ee-4936-8045-3e83f91792df.m4a", 
    "https://dagolo-stt-files.s3.ap-northeast-2.amazonaws.com/uploads/naviseo/074d98e9-0a86-4763-9ff4-e92743028f50.m4a"
]

# 업로드 폴더 생성
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# 로깅 설정
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 성능 측정을 위한 전역 변수
performance_stats = {
    "total_requests": 0,
    "total_processing_time": 0,
    "fastest_request": None,
    "slowest_request": 0,
    "avg_processing_time": 0
}

class PerformanceTracker:
    def __init__(self):
        self.start_time = None
    
    def start(self):
        self.start_time = time.time()
    
    def end(self):
        if self.start_time:
            elapsed = time.time() - self.start_time
            performance_stats["total_requests"] += 1
            performance_stats["total_processing_time"] += elapsed
            
            # fastest_request 처리
            if performance_stats["fastest_request"] is None:
                performance_stats["fastest_request"] = elapsed
            else:
                performance_stats["fastest_request"] = min(performance_stats["fastest_request"], elapsed)
            
            performance_stats["slowest_request"] = max(performance_stats["slowest_request"], elapsed)
            performance_stats["avg_processing_time"] = performance_stats["total_processing_time"] / performance_stats["total_requests"]
            return elapsed
        return 0

# 비동기 STT 처리 함수
async def process_stt_async(user_id: str, rid: str, filename: str, service_type: str, start_time: str, translation_language_type: str):
    """백그라운드에서 STT 결과를 폴링하는 비동기 함수"""
    try:
        daglo_api = 'https://apis.daglo.ai/stt/v1/async/transcripts'
        poll_url = f"{daglo_api}/{rid}"
        headers = {'Authorization': f'Bearer {DAGLO_API_TOKEN}'}
        
        timeout_secs = 180  # 3분 타임아웃
        interval = 2  # 2초마다 폴링
        elapsed = 0
        
        while elapsed < timeout_secs:
            async with aiohttp.ClientSession() as session:
                async with session.get(poll_url, headers=headers) as response:
                    if response.status == 200:
                        result_data = await response.json()
                        progress = result_data.get("progress", 0)
                        status = result_data.get("status", "")
                        
                        if progress >= 100 and status == "transcribed":
                            # STT 완료
                            transcript = result_data.get("sttResults", [{}])[0].get("transcript", "")
                            keywords = result_data.get("sttResults", [{}])[0].get("keywords", "")
                            
                            # Redis에 결과 저장
                            result = {
                                "status": "completed",
                                "transcript": transcript,
                                "keywords": keywords,
                                "processing_time": time.time() - time.mktime(datetime.fromisoformat(start_time).timetuple()),
                                "rid": rid,
                                "user_id": user_id,
                                "service_type": service_type,
                                "translation_language_type": translation_language_type,
                                "completed_at": datetime.now().isoformat()
                            }
                            redis_conn.hset(f"fastapi_stt_result:{rid}", mapping=result)
                            logger.info(f"✅ STT 완료: {rid}")
                            return result
                        
            await asyncio.sleep(interval)
            elapsed += interval
        
        # 타임아웃
        redis_conn.hset(f"fastapi_stt_result:{rid}", mapping={"status": "timeout"})
        logger.error(f"❌ STT 타임아웃: {rid}")
        
    except Exception as e:
        logger.error(f"❌ STT 처리 오류: {e}")
        redis_conn.hset(f"fastapi_stt_result:{rid}", mapping={"status": "error", "error_message": str(e)})

# 메인 STT 업로드 엔드포인트
@app.post("/upload-audio")
async def upload_audio(
    background_tasks: BackgroundTasks,
    audio: UploadFile = File(...),
    service_type: str = Form(...),
    language_type: str = Form("ko-KR"),
    translation_language_type: str = Form("ko-KR"),
    user_id: str = Form(...)
):
    """오디오 파일 업로드 및 다글로 STT 처리 시작"""
    tracker = PerformanceTracker()
    tracker.start()
    
    try:
        # 파일 저장
        filename = str(uuid.uuid4())
        start_time = datetime.now(ZoneInfo("Asia/Seoul")).replace(tzinfo=None).isoformat()
        
        # 로컬에 임시 저장
        file_path = os.path.join(UPLOAD_FOLDER, f"{filename}.m4a")
        with open(file_path, "wb") as buffer:
            content = await audio.read()
            buffer.write(content)
        
        # API 토큰 확인
        if not DAGLO_API_TOKEN:
            raise HTTPException(status_code=500, detail="DAGLO_API_TOKEN이 설정되지 않았습니다. .env 파일에 API 토큰을 설정해주세요.")
        
        # 다글로 API 호출
        audio_url = f"{DOMAIN}/static/uploads/{filename}.m4a"
        
        async with aiohttp.ClientSession() as session:
            payload = {
                "audio": {"source": {"url": audio_url}},
                "nlpConfig": {"keywordExtraction": {"enable": True}},
                "sttConfig": {"language": language_type}
            }
            
            headers = {
                'Authorization': f'Bearer {DAGLO_API_TOKEN}',
                'Content-Type': 'application/json'
            }
            
            async with session.post(
                'https://apis.daglo.ai/stt/v1/async/transcripts',
                headers=headers,
                json=payload
            ) as response:
                if response.status != 200:
                    # 에러 응답 본문 저장
                    try:
                        error_body = await response.text()
                        error_details_text = error_body[:500]  # 500자로 제한
                    except:
                        error_details_text = "에러 응답 본문을 읽을 수 없음"
                    
                    logger.error(f"❌ 다글로 API 호출 실패: {response.status} - {error_details_text}")
                    raise HTTPException(status_code=500, detail=f"다글로 API 호출 실패: {response.status} - {error_details_text}")
                
                daglo_data = await response.json()
                rid = daglo_data.get("rid")
                
                if not rid:
                    raise HTTPException(status_code=500, detail="다글로 rid 없음")
        
        # 백그라운드에서 STT 처리 시작
        background_tasks.add_task(
            process_stt_async, 
            user_id, rid, filename, service_type, start_time, translation_language_type
        )
        
        # 성능 측정 완료
        processing_time = tracker.end()
        
        # 로컬 파일 정리
        try:
            os.remove(file_path)
        except:
            pass
        
        return {
            "status": "processing",
            "rid": rid,
            "server_type": "FastAPI",
            "processing_time": round(processing_time, 3),
            "message": "FastAPI 비동기 STT 처리 시작",
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        tracker.end()
        logger.error(f"❌ FastAPI STT 오류: {e}")
        raise HTTPException(status_code=500, detail=f"서버 오류: {str(e)}")

# STT 상태 확인
@app.get("/stt/status/{rid}")
async def get_stt_status(rid: str):
    """STT 처리 상태 확인"""
    result = redis_conn.hgetall(f"fastapi_stt_result:{rid}")
    if not result:
        raise HTTPException(status_code=404, detail="STT 요청을 찾을 수 없습니다")
    return result

# 성능 통계
@app.get("/performance/stats")
async def get_performance_stats():
    """성능 통계 조회"""
    fastest = performance_stats["fastest_request"]
    if fastest is not None:
        fastest = round(fastest, 3)
    
    return {
        "total_requests": performance_stats["total_requests"],
        "avg_processing_time": round(performance_stats["avg_processing_time"], 3),
        "fastest_request": fastest,
        "slowest_request": round(performance_stats["slowest_request"], 3),
        "current_time": datetime.now().isoformat()
    }

# 시스템 상태
@app.get("/system/status")
async def get_system_status():
    """시스템 상태 확인"""
    try:
        tracker = PerformanceTracker()
        tracker.start()
        
        # 성능 측정 완료
        processing_time = tracker.end()
        
        return {
            "server_type": "FastAPI",
            "status": "running",
            "processing_time": round(processing_time, 4),
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"시스템 상태 확인 오류: {e}")
        raise HTTPException(status_code=500, detail=f"시스템 상태 확인 실패: {str(e)}")

# 큐 상태 확인
@app.get("/queue/status")
async def get_queue_status():
    """Redis 큐 상태 확인"""
    try:
        fastapi_results = []
        for key in redis_conn.keys("fastapi_stt_result:*"):
            result = redis_conn.hgetall(key)
            if result:
                fastapi_results.append(result)
        
        return {
            "fastapi_queue": {
                "total_items": len(fastapi_results),
                "completed": len([r for r in fastapi_results if r.get("status") == "completed"]),
                "processing": len([r for r in fastapi_results if r.get("status") == "processing"]),
                "error": len([r for r in fastapi_results if r.get("status") == "error"]),
                "timeout": len([r for r in fastapi_results if r.get("status") == "timeout"]),
                "redis_db": redis_conn.connection_pool.connection_kwargs.get('db', 0)
            },
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"큐 상태 확인 실패: {str(e)}")

# 큐 초기화
@app.delete("/queue/clear")
async def clear_queue():
    """Redis 큐 초기화"""
    try:
        keys = redis_conn.keys("fastapi_stt_result:*")
        if keys:
            redis_conn.delete(*keys)
        return {"message": f"큐 초기화 완료: {len(keys)}개 항목 삭제"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"큐 초기화 실패: {str(e)}")

# 100회 비동기 테스트 엔드포인트
@app.post("/test/bulk-upload")
async def bulk_upload_test(
    background_tasks: BackgroundTasks,
    test_count: int = Form(100),
    sample_files: str = Form("샘플1,샘플2,샘플3")
):
    """100회 비동기 STT 업로드 테스트"""
    try:
        # 테스트 시작 시간
        test_start_time = time.time()
        
        # 샘플 파일 URL 사용 (로컬 파일 대신)
        # sample_dir = r"C:\Users\qorkr\OneDrive\바탕 화면\녹음파일 샘플"  # 주석 처리
        
        # 문자열을 리스트로 변환 (사용하지 않음)
        sample_files_list = sample_files.split(",")
        
        # 테스트 결과 저장용
        test_results = {
            "test_id": str(uuid.uuid4()),
            "total_tests": test_count,
            "start_time": datetime.now().isoformat(),
            "sample_files": sample_files,  # 원본 문자열 그대로 저장
            "results": "[]",  # 빈 리스트를 문자열로 변환
            "summary": "{}"   # 빈 딕셔너리를 문자열로 변환
        }
        
        # Redis에 테스트 정보 저장
        redis_conn.hset(f"bulk_test:{test_results['test_id']}", mapping=test_results)
        
        # 백그라운드에서 테스트 실행
        background_tasks.add_task(
            run_bulk_test,
            test_results['test_id'],
            test_count,
            SAMPLE_URLS,  # URL 배열 직접 전달
            None  # sample_dir는 더 이상 사용하지 않음
        )
        
        return {
            "status": "test_started",
            "test_id": test_results['test_id'],
            "total_tests": test_count,
            "message": f"{test_count}회 비동기 테스트가 시작되었습니다",
            "monitor_url": f"/test/status/{test_results['test_id']}",
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error(f"❌ 벌크 테스트 시작 오류: {e}")
        raise HTTPException(status_code=500, detail=f"테스트 시작 실패: {str(e)}")

async def run_bulk_test(test_id: str, test_count: int, sample_urls: list, sample_dir: str = None):
    """백그라운드에서 벌크 테스트 실행"""
    try:
        test_start_time = time.time()  # Add this line
        completed_tests = 0
        failed_tests = 0
        total_processing_time = 0
        error_details = []  # 에러 상세 정보 저장용
        
        for i in range(test_count):
            try:
                # 샘플 URL 랜덤 선택
                sample_url = random.choice(sample_urls)
                
                # 테스트 시작 시간
                test_start = time.time()
                
                # 다글로 API 호출 (URL 방식)
                async with aiohttp.ClientSession() as session:
                    # 다글로 API 호출
                    payload = {
                        "audio": {"source": {"url": sample_url}},  # URL 방식으로 변경
                        "nlpConfig": {"keywordExtraction": {"enable": True}},
                        "sttConfig": {"language": "ko-KR"}
                    }
                    
                    headers = {
                        'Authorization': f'Bearer {DAGLO_API_TOKEN}',
                        'Content-Type': 'application/json'
                    }
                    
                    async with session.post(
                        'https://apis.daglo.ai/stt/v1/async/transcripts',
                        headers=headers,
                        json=payload
                    ) as response:
                        if response.status == 200:
                            daglo_data = await response.json()
                            rid = daglo_data.get("rid")
                            
                            if rid:
                                # 테스트 결과 저장
                                test_result = {
                                    "test_number": i + 1,
                                    "rid": rid,
                                    "sample_url": sample_url,  # sample_file 대신 sample_url 저장
                                    "status": "processing",
                                    "start_time": datetime.now().isoformat(),
                                    "processing_time": time.time() - test_start
                                }
                                
                                # Redis에 개별 테스트 결과 저장
                                redis_conn.hset(f"test_result:{test_id}:{i+1}", mapping=test_result)
                                
                                # 백그라운드에서 STT 결과 폴링
                                asyncio.create_task(
                                    monitor_test_result(test_id, i+1, rid)
                                )
                                
                                completed_tests += 1
                                total_processing_time += test_result["processing_time"]
                                
                                logger.info(f"✅ 테스트 {i+1}/{test_count} 완료: {rid}")
                            else:
                                failed_tests += 1
                                error_info = {
                                    "test_number": i + 1,
                                    "error_type": "rid_missing",
                                    "error_message": "다글로에서 rid를 받지 못함",
                                    "error_time": datetime.now().isoformat(),
                                    "sample_url": sample_url
                                }
                                error_details.append(error_info)
                                logger.error(f"❌ 테스트 {i+1}/{test_count} 실패: rid 없음")
                        else:
                            # 에러 응답 본문 저장
                            try:
                                error_body = await response.text()
                                error_details_text = error_body[:500]  # 500자로 제한
                            except:
                                error_details_text = "에러 응답 본문을 읽을 수 없음"
                            
                            failed_tests += 1
                            error_info = {
                                "test_number": i + 1,
                                "error_type": "api_failure",
                                "error_message": f"API 응답 {response.status}",
                                "error_details": error_details_text,
                                "error_time": datetime.now().isoformat(),
                                "sample_url": sample_url
                            }
                            error_details.append(error_info)
                            logger.error(f"❌ 테스트 {i+1}/{test_count} 실패: API 응답 {response.status} - {error_details_text}")
                
                # 테스트 간 간격 (서버 부하 방지)
                await asyncio.sleep(0.5)
                
            except Exception as e:
                failed_tests += 1
                error_info = {
                    "test_number": i + 1,
                    "error_type": "general_error",
                    "error_message": str(e),
                    "error_time": datetime.now().isoformat(),
                    "sample_url": sample_url
                }
                error_details.append(error_info)
                logger.error(f"❌ 테스트 {i+1}/{test_count} 오류: {e}")
            
            # 진행 상황 업데이트
            progress = (i + 1) / test_count * 100
            redis_conn.hset(
                f"bulk_test:{test_id}",
                mapping={
                    "progress": round(progress, 2),
                    "completed_tests": completed_tests,
                    "failed_tests": failed_tests,
                    "current_test": i + 1
                }
            )
        
        # 테스트 완료 요약
        test_duration = time.time() - test_start_time
        avg_processing_time = total_processing_time / completed_tests if completed_tests > 0 else 0
        
        # 시스템 리소스 정보 수집
        memory_info = psutil.virtual_memory()
        cpu_percent = psutil.cpu_percent(interval=1)
        disk_usage = psutil.disk_usage('/')
        
        # 에러 타입별 통계
        error_type_stats = {}
        for error in error_details:
            error_type = error.get("error_type", "unknown")
            error_type_stats[error_type] = error_type_stats.get(error_type, 0) + 1
        
        summary = {
            "status": "completed",
            "total_duration": round(test_duration, 2),
            "completed_tests": completed_tests,
            "failed_tests": failed_tests,
            "success_rate": round(completed_tests / test_count * 100, 2),
            "avg_processing_time": round(avg_processing_time, 3),
            "end_time": datetime.now().isoformat(),
            "error_summary": {
                "total_errors": len(error_details),
                "error_type_statistics": error_type_stats,
                "error_details": error_details
            },
            "system_resources": {
                "memory_used_percent": round(memory_info.percent, 2),
                "memory_used_gb": round(memory_info.used / (1024**3), 2),
                "memory_total_gb": round(memory_info.total / (1024**3), 2),
                "cpu_percent": round(cpu_percent, 2),
                "disk_used_percent": round(disk_usage.percent, 2),
                "disk_free_gb": round(disk_usage.free / (1024**3), 2)
            }
        }
        
        # 최종 요약 저장
        redis_conn.hset(f"bulk_test:{test_id}", mapping={"summary": json.dumps(summary, ensure_ascii=False)})
        redis_conn.hset(f"bulk_test:{test_id}", mapping={"status": "completed"})
        
        # 에러 상세 정보를 Redis에 저장
        if error_details:
            for error in error_details:
                redis_conn.hset(f"test_error:{test_id}:{error['test_number']}", mapping=error)
        
        logger.info(f"🎉 벌크 테스트 완료: {test_id}")
        logger.info(f"📊 성공률: {summary['success_rate']}% ({completed_tests}/{test_count})")
        logger.info(f"⏱️ 총 소요시간: {summary['total_duration']}초")
        logger.info(f"💾 메모리 사용률: {summary['system_resources']['memory_used_percent']}%")
        logger.info(f"🖥️ CPU 사용률: {summary['system_resources']['cpu_percent']}%")
        
    except Exception as e:
        logger.error(f"❌ 벌크 테스트 실행 오류: {e}")
        redis_conn.hset(f"bulk_test:{test_id}", mapping={"status": "error", "error_message": str(e)})

async def monitor_test_result(test_id: str, test_number: int, rid: str):
    test_start = time.time()  # Add this line
    """개별 테스트 결과 모니터링"""
    try:
        timeout_secs = 300  # 5분 타임아웃
        interval = 3  # 3초마다 폴링
        elapsed = 0
        
        while elapsed < timeout_secs:
            async with aiohttp.ClientSession() as session:
                poll_url = f"https://apis.daglo.ai/stt/v1/async/transcripts/{rid}"
                headers = {'Authorization': f'Bearer {DAGLO_API_TOKEN}'}
                
                async with session.get(poll_url, headers=headers) as response:
                    if response.status == 200:
                        result_data = await response.json()
                        progress = result_data.get("progress", 0)
                        status = result_data.get("status", "")
                        
                        if progress >= 100 and status == "transcribed":
                            # STT 완료
                            transcript = result_data.get("sttResults", [{}])[0].get("transcript", "")
                            keywords = result_data.get("sttResults", [{}])[0].get("keywords", "")
                            
                            # 데이터 타입 검증 및 변환 (리스트 → 문자열)
                            if isinstance(transcript, list):
                                transcript = ", ".join(str(item) for item in transcript) if transcript else ""
                            if isinstance(keywords, list):
                                keywords = ", ".join(str(item) for item in keywords) if keywords else ""
                            
                            # 테스트 결과 업데이트
                            redis_conn.hset(
                                f"test_result:{test_id}:{test_number}",
                                mapping={
                                    "status": "completed",
                                    "transcript": transcript,
                                    "keywords": keywords,
                                    "completed_at": datetime.now().isoformat(),
                                    "processing_duration": time.time() - test_start
                                }
                            )
                            
                            logger.info(f"✅ 테스트 {test_number} STT 완료: {rid}")
                            return
                        
            await asyncio.sleep(interval)
            elapsed += interval
        
        # 타임아웃
        redis_conn.hset(
            f"test_result:{test_id}:{test_number}",
            mapping={
                "status": "timeout",
                "error_message": "STT 처리 타임아웃"
            }
        )
        
    except Exception as e:
        logger.error(f"❌ 테스트 {test_number} 모니터링 오류: {e}")
        redis_conn.hset(
            f"test_result:{test_id}:{test_number}",
            mapping={
                "status": "error",
                "error_message": str(e)
            }
        )
        # 에러 정보를 Redis에 별도로 저장
        error_info = {
            "test_number": test_number,
            "error_type": "monitoring_error",
            "error_message": str(e),
            "error_time": datetime.now().isoformat(),
            "rid": rid
        }
        redis_conn.hset(f"test_error:{test_id}:{test_number}", mapping=error_info)

# 테스트 상태 확인
@app.get("/test/status/{test_id}")
async def get_test_status(test_id: str):
    """벌크 테스트 상태 확인"""
    try:
        test_info = redis_conn.hgetall(f"bulk_test:{test_id}")
        if not test_info:
            raise HTTPException(status_code=404, detail="테스트를 찾을 수 없습니다")
        
        # 개별 테스트 결과 수집
        test_results = []
        for i in range(1, int(test_info.get("total_tests", 0)) + 1):
            result = redis_conn.hgetall(f"test_result:{test_id}:{i}")
            if result:
                test_results.append(result)
        
        # 요약 정보 파싱
        summary = test_info.get("summary", "{}")
        try:
            summary_data = json.loads(summary) if summary else {}
        except:
            summary_data = {}
        
        return {
            "test_id": test_id,
            "status": test_info.get("status", "unknown"),
            "progress": float(test_info.get("progress", 0)),
            "total_tests": int(test_info.get("total_tests", 0)),
            "completed_tests": int(test_info.get("completed_tests", 0)),
            "failed_tests": int(test_info.get("failed_tests", 0)),
            "current_test": int(test_info.get("current_test", 0)),
            "start_time": test_info.get("start_time"),
            "sample_files": test_info.get("sample_files", "").split(","),
            "summary": summary_data,
            "individual_results": test_results,
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"테스트 상태 확인 실패: {str(e)}")

# 테스트 결과 상세 조회
@app.get("/test/results/{test_id}")
async def get_test_results(test_id: str):
    """벌크 테스트 상세 결과 조회"""
    try:
        test_info = redis_conn.hgetall(f"bulk_test:{test_id}")
        if not test_info:
            raise HTTPException(status_code=404, detail="테스트를 찾을 수 없습니다")
        
        # 모든 개별 테스트 결과 수집
        all_results = []
        for i in range(1, int(test_info.get("total_tests", 0)) + 1):
            result = redis_conn.hgetall(f"test_result:{test_id}:{i}")
            if result:
                all_results.append(result)
        
        # 상태별 통계
        status_stats = {}
        for result in all_results:
            status = result.get("status", "unknown")
            status_stats[status] = status_stats.get(status, 0) + 1
        
        return {
            "test_id": test_id,
            "overall_status": test_info.get("status"),
            "status_statistics": status_stats,
            "detailed_results": all_results,
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"테스트 결과 조회 실패: {str(e)}")

# 에러 정보 조회
@app.get("/test/errors/{test_id}")
async def get_test_errors(test_id: str):
    """벌크 테스트 에러 정보 조회"""
    try:
        # 에러 정보 수집
        error_keys = redis_conn.keys(f"test_error:{test_id}:*")
        errors = []
        
        for key in error_keys:
            error_info = redis_conn.hgetall(key)
            if error_info:
                errors.append(error_info)
        
        # 에러 타입별 통계
        error_type_stats = {}
        for error in errors:
            error_type = error.get("error_type", "unknown")
            error_type_stats[error_type] = error_type_stats.get(error_type, 0) + 1
        
        return {
            "test_id": test_id,
            "total_errors": len(errors),
            "error_type_statistics": error_type_stats,
            "error_details": errors,
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"에러 정보 조회 실패: {str(e)}")

# 테스트 초기화
@app.delete("/test/clear/{test_id}")
async def clear_test_data(test_id: str):
    """특정 테스트 데이터 초기화"""
    try:
        # 테스트 정보 삭제
        redis_conn.delete(f"bulk_test:{test_id}")
        
        # 개별 테스트 결과들 삭제
        keys = redis_conn.keys(f"test_result:{test_id}:*")
        if keys:
            redis_conn.delete(*keys)
        
        return {"message": f"테스트 {test_id} 데이터 초기화 완료"}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"테스트 데이터 초기화 실패: {str(e)}")

# 환경변수 확인
@app.get("/env/check")
async def check_environment():
    """환경변수 상태 확인"""
    return {
        "daglo_api_token": {
            "exists": bool(DAGLO_API_TOKEN),
            "length": len(DAGLO_API_TOKEN) if DAGLO_API_TOKEN else 0,
            "prefix": DAGLO_API_TOKEN[:10] + "..." if DAGLO_API_TOKEN and len(DAGLO_API_TOKEN) > 10 else DAGLO_API_TOKEN
        },
        "domain": DOMAIN,
        "upload_folder": UPLOAD_FOLDER,
        "redis_connection": {
            "host": redis_conn.connection_pool.connection_kwargs.get('host'),
            "port": redis_conn.connection_pool.connection_kwargs.get('port'),
            "db": redis_conn.connection_pool.connection_kwargs.get('db')
        },
        "timestamp": datetime.now().isoformat()
    }

# 헬스 체크
@app.get("/health")
async def health_check():
    """헬스 체크"""
    return {
        "status": "healthy",
        "server_type": "FastAPI",
        "timestamp": datetime.now().isoformat()
    }

if __name__ == "__main__":
    import uvicorn
    print("🚀 FastAPI STT Server 시작")
    print("📖 Swagger UI: http://127.0.0.1:8000/docs")
    print("🔍 ReDoc: http://127.0.0.1:8000/redoc")
    print("🏥 Health Check: http://127.0.0.1:8000/health")
    print("=" * 50)
    
    uvicorn.run(
        app, 
        host="0.0.0.0", 
        port=8000,
        log_level="info"
    )

