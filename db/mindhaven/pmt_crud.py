# db/pmt_crud.py
import logging
from .general import connect_db

logger = logging.getLogger(__name__)

def insert_pmt_gst_info(data_list: list[dict]) -> int:
    """
    pmt_gst_info 테이블에 데이터를 일괄 삽입합니다.
    data_list: [{apply_id, pmt_seq, payment, pmt_method, pmt_status, pmt_date, pmt_month, pmt_year}, ...]
    """
    conn = None
    cur  = None
    try:
        conn = connect_db()
        cur  = conn.cursor()

        insert_sql = """
        INSERT INTO pmt_gst_info
            (apply_id, pmt_seq, payment, pmt_method,
             pmt_status, pmt_date, pmt_month, pmt_year)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """

        for row in data_list:
            cur.execute(insert_sql, (
                row['apply_id'],
                row.get('pmt_seq', 0),
                row['payment'],
                row['pmt_method'],
                row.get('pmt_status', '1'),
                row.get('pmt_date'),   # 이미 datetime.date 또는 None
                str(row.get('pmt_month', '')),
                str(row.get('pmt_year', ''))
            ))

        conn.commit()
        return cur.rowcount  # 삽입된 행 수

    except Exception as e:
        logger.error(f"[pmt_crud.insert_pmt_gst_info] INSERT 실패: {e}")
        raise

    finally:
        if cur: cur.close()
        if conn: conn.close()
def insert_pmt_cnsl_info(data_list: list[dict]) -> int:
    """
    pmt_cnsl_info 테이블에 데이터를 일괄 삽입합니다.
    data_list: [{user_id, total_fee, pmt_allowance, pmt_completed, unpaid_amount, pmt_year, pmt_month}, ...]
    """
    conn = None
    cur = None
    try:
        conn = connect_db()
        cur = conn.cursor()

        insert_sql = """
        INSERT INTO pmt_cnsl_info
            (user_id, total_fee, pmt_allowance, pmt_completed,
             unpaid_amount, pmt_year, pmt_month)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """

        for row in data_list:
            cur.execute(insert_sql, (
                row.get('user_id'),
                row.get('total_fee', 0),
                row.get('pmt_allowance', 0),
                row.get('pmt_completed', 0),
                row.get('unpaid_amount', 0),
                str(row.get('pmt_year', '')),
                str(row.get('pmt_month', ''))
            ))

        conn.commit()
        return cur.rowcount  # 성공적으로 삽입된 행 수

    except Exception as e:
        logger.error(f"[pmt_crud.insert_pmt_cnsl_info] INSERT 실패: {e}")
        raise

    finally:
        if cur: cur.close()
        if conn: conn.close()