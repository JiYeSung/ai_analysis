# db/stt_crud.py
import logging
from .general import connect_db
from psycopg2.extras import Json   # 추가
logger = logging.getLogger(__name__)

def insert_ai_note_summary(
    cnsl_user_id: str,
    cust_user_id: str,
    doc_progress: str,
    file_name: str,
    ai_summary,     # 이제 str 가 아니라 파이썬 객체(list/dict)로 받을 예정
    ai_script: str,
    del_flag: str,
    creat_user_idx: int,
) -> int:
    """
    ai_note_summary에 INSERT 후 새로 생성된 id를 리턴합니다.
    ai_summary는 파이썬 list/dict을 그대로 넘기세요. 내부에서 Json(ai_summary) 처리합니다.
    """
    conn = None
    cur  = None
    try:
        conn = connect_db()
        cur  = conn.cursor()
        insert_sql = """
        INSERT INTO ai_note_summary
          (cnslUserId, custUserId, docProgress, fileName,
           aiSummary,   aiScript,   delFlag,   regDate,    creatUserIdx)
        VALUES
          (%s,          %s,         %s,         %s,
           %s,          %s,         %s,     NOW(),   %s)
        RETURNING id
        """
        cur.execute(insert_sql, (
            cnsl_user_id,
            cust_user_id,
            doc_progress,
            file_name,
            Json(ai_summary),   # Json 어댑터로 감싼다
            ai_script,
            del_flag,
            creat_user_idx,
        ))
        new_id = cur.fetchone()[0]
        conn.commit()
        return new_id

    except Exception as e:
        logger.error(f"[stt_crud.insert_ai_note_summary] INSERT 실패: {e}")
        raise

    finally:
        if cur:  cur.close()
        if conn: conn.close()
        
def update_ai_note_summary(
    record_id: int,
    ai_summary: str
) -> None:
    """
    ai_note_summary의 aiSummary 컬럼을 업데이트합니다.
    """
    conn = None
    cur  = None
    try:
        conn = connect_db()
        cur  = conn.cursor()
        update_sql = """
        UPDATE ai_note_summary
           SET aiSummary = %s,
               docProgress = '1',
               modifyDate = NOW()
         WHERE id = %s
        """
        cur.execute(update_sql, (ai_summary, record_id))
        conn.commit()

    except Exception as e:
        logger.error(f"[stt_crud.update_ai_note_summary] UPDATE 실패: {e}")
        raise

    finally:
        if cur:  cur.close()
        if conn: conn.close()