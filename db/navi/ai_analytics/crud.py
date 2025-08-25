import os
import mysql.connector
from datetime import datetime
import logging

logger = logging.getLogger(__name__)



def connect_naviseo_db():
    """naviseo DB에 연결"""
    return mysql.connector.connect(
        host=os.getenv("NICE_DB_HOST"),
        user=os.getenv("NICE_DB_USER"),
        password=os.getenv("NICE_DB_PWD"),
        database="new_nvs_dev",
        charset="utf8mb4",
        collation="utf8mb4_general_ci"
    )

def get_biz_card_owner_info(biz_card_idx: int) -> dict:
    """bizCardIdx로 명함 소유자 정보 조회 (ownerUserIdx, cmpIdx)"""
    conn = connect_naviseo_db()
    cursor = conn.cursor(dictionary=True)
    try:
        query = """
        SELECT 
            bci.ownerUserIdx,
            bci.cmpIdx
        FROM biz_card_info bci
        WHERE bci.bizCardIdx = %s
        """
        cursor.execute(query, (biz_card_idx,))
        result = cursor.fetchone()
        
        if result:
            return result
        else:
            logger.warning(f"명함 소유자 정보 없음: bizCardIdx={biz_card_idx}")
            return None
            
    except Exception as e:
        logger.error(f"명함 소유자 정보 조회 실패: bizCardIdx={biz_card_idx}, error={e}")
        return None
    finally:
        cursor.close()
        conn.close()

def get_owner_user_idx_from_biz_card(biz_card_idx: int) -> str:
    """biz_card_info 테이블에서 ownerUserIdx 조회 (new_nvs_dev에서 조회)"""
    try:
        result = get_biz_card_owner_info(biz_card_idx)
        
        if result and result.get('ownerUserIdx'):
            return str(result['ownerUserIdx'])
        else:
            logger.warning(f"ownerUserIdx를 찾을 수 없습니다: bizCardIdx={biz_card_idx}")
            return None

    except Exception as e:
        logger.error(f"ownerUserIdx 조회 실패: bizCardIdx={biz_card_idx}, error={e}")
        return None

def get_biz_card_info(biz_card_idx: int) -> dict:
    """bizCardIdx로 명함 정보 조회 (회사명, 직책, 업종, 이름 등) - linkBizCardIdx fallback 포함"""
    conn = connect_naviseo_db()
    cursor = conn.cursor(dictionary=True)
    try:
        # 1차 조회: 직접 bizCardIdx로 조회 (linkBizCardIdx도 함께 가져옴)
        query = """
        SELECT 
            bci.bizCardIdx,
            bci.bizCardName as name,
            bci.bizCardCmpName as company,
            bci.bizCardLevel as position,
            ci.KSIC10_BZC_NM as industry,
            bci.cmpIdx,
            bci.linkBizCardIdx,
            ci.mgr_nm as ceo_name
        FROM biz_card_info bci
        LEFT JOIN company_info.cmp_info ci ON bci.cmpIdx = ci.cmpIdx
        WHERE bci.bizCardIdx = %s
        """
        cursor.execute(query, (biz_card_idx,))
        result = cursor.fetchone()
        
        # 1차 조회에서 데이터가 없고 linkBizCardIdx가 있다면 2차 조회
        if (not result or (result and (not result.get('name') or not result.get('company')))) and biz_card_idx:
            # 먼저 해당 bizCardIdx 행에서 linkBizCardIdx 값만 조회
            find_link_query = """
            SELECT linkBizCardIdx 
            FROM biz_card_info 
            WHERE bizCardIdx = %s AND linkBizCardIdx IS NOT NULL
            """
            cursor.execute(find_link_query, (biz_card_idx,))
            link_result = cursor.fetchone()
            
            if link_result and link_result.get('linkBizCardIdx'):
                link_biz_card_idx = link_result['linkBizCardIdx']
                
                # linkBizCardIdx 값으로 다른 행 조회
                link_query = """
                SELECT 
                    bci.bizCardIdx,
                    bci.bizCardName as name,
                    bci.bizCardCmpName as company,
                    bci.bizCardLevel as position,
                    ci.KSIC10_BZC_NM as industry,
                    bci.cmpIdx,
                    bci.linkBizCardIdx,
                    ci.mgr_nm as ceo_name
                FROM biz_card_info bci
                LEFT JOIN company_info.cmp_info ci ON bci.cmpIdx = ci.cmpIdx
                WHERE bci.bizCardIdx = %s
                """
                cursor.execute(link_query, (link_biz_card_idx,))
                result = cursor.fetchone()
                
                if result:
                    result['is_linked'] = True  # 연결된 명함임을 표시
                    result['original_biz_card_idx'] = biz_card_idx  # 원본 bizCardIdx 보존
                    result['linked_from_biz_card_idx'] = link_biz_card_idx  # 연결된 명함의 bizCardIdx
        
        return result  # dict 형태: {'name': ..., 'company': ..., 'position': ..., 'industry': ...}
    except Exception as e:
        logger.error(f"명함 정보 조회 실패: bizCardIdx={biz_card_idx}, error={e}")
        return None
    finally:
        cursor.close()
        conn.close()

def get_cmp_cd_from_biz_card(biz_card_idx: int) -> str:
    """biz_card_info -> company_info.cmp_info를 통해 CMP_CD 조회 (new_nvs_dev에서 조회)"""
    try:
        # 1단계: biz_card_info에서 cmpIdx 조회 (get_biz_card_owner_info 사용)
        result1 = get_biz_card_owner_info(biz_card_idx)
        
        if not result1 or not result1.get('cmpIdx'):
            logger.warning(f"cmpIdx를 찾을 수 없습니다: bizCardIdx={biz_card_idx}")
            return None

        cmp_idx = result1['cmpIdx']

        # 2단계: company_info.cmp_info에서 CMP_CD 조회
        conn = connect_naviseo_db()
        cursor = conn.cursor(dictionary=True)
        try:
            query2 = """
            SELECT CMP_CD 
            FROM company_info.cmp_info 
            WHERE cmpIdx = %s
            """
            cursor.execute(query2, (cmp_idx,))
            result2 = cursor.fetchone()

            if result2 and result2.get('CMP_CD'):
                return str(result2['CMP_CD'])
            else:
                logger.warning(f"CMP_CD를 찾을 수 없습니다: cmpIdx={cmp_idx}")
                return None

        finally:
            cursor.close()
            conn.close()

    except Exception as e:
        logger.error(f"CMP_CD 조회 실패: bizCardIdx={biz_card_idx}, error={e}")
        return None

def insert_ai_prompt(prompt_type: str, prompt_text: str, user_idx: str) -> bool:
    """ai_prompts 테이블에 프롬프트 정보 저장"""
    conn = connect_naviseo_db()
    cursor = conn.cursor()
    try:
        query = """
        INSERT INTO new_nvs_dev.ai_prompts (promptType, promptText, userIdx, regDate) 
        VALUES (%s, %s, %s, NOW())
        """
        cursor.execute(query, (prompt_type, prompt_text, user_idx))
        conn.commit()
        return True
        
    except Exception as e:
        conn.rollback()
        logger.error(f"AI 프롬프트 저장 실패: {e}")
        return False
    finally:
        cursor.close()
        conn.close()

def upsert_ai_user_usage(user_idx: str, biz_card_idx: int) -> bool:
    """ai_user_usage 테이블에 사용량 정보 저장/업데이트"""
    conn = connect_naviseo_db()
    cursor = conn.cursor(dictionary=True)
    try:
        # 기존 데이터 확인
        query_check = """
        SELECT gptCallCount, regDate 
        FROM new_nvs_dev.ai_user_usage 
        WHERE userIdx = %s AND bizCardIdx = %s
        """
        cursor.execute(query_check, (user_idx, biz_card_idx))
        existing = cursor.fetchone()
        
        # CMP_CD 조회
        cmp_cd = get_cmp_cd_from_biz_card(biz_card_idx)
        
        if existing:
            # UPDATE: 기존 건수에 +1, modifyDate 업데이트
            query_update = """
            UPDATE new_nvs_dev.ai_user_usage SET
                gptCallCount = gptCallCount + 1,
                cmpCd = %s,
                modifyDate = NOW()
            WHERE userIdx = %s AND bizCardIdx = %s
            """
            cursor.execute(query_update, (cmp_cd, user_idx, biz_card_idx))
        else:
            # INSERT: 최초 호출
            query_insert = """
            INSERT INTO new_nvs_dev.ai_user_usage (userIdx, bizCardIdx, regDate, gptCallCount, cmpCd, modifyDate) 
            VALUES (%s, %s, NOW(), 1, %s, NOW())
            """
            cursor.execute(query_insert, (user_idx, biz_card_idx, cmp_cd))
        
        conn.commit()
        return True
        
    except Exception as e:
        conn.rollback()
        logger.error(f"AI 사용량 저장 실패: {e}")
        return False
    finally:
        cursor.close()
        conn.close()

async def save_ai_analytics_result(prompt_type: str, prompt_text: str, user_idx: str, biz_card_idx: int, is_cache_hit: bool = False) -> bool:
    """AI 분석 결과를 DB에 저장하는 통합 함수 (비동기)"""
    try:
        # 1. 프롬프트 정보 저장
        prompt_saved = insert_ai_prompt(prompt_type, prompt_text, user_idx)
        if not prompt_saved:
            logger.error("프롬프트 저장 실패")
            return False
        
        # 2. 사용량 정보 저장/업데이트 (캐시 히트가 아닐 때만)
        if not is_cache_hit:
            usage_saved = upsert_ai_user_usage(user_idx, biz_card_idx)
            if not usage_saved:
                logger.error("사용량 정보 저장 실패")
                return False
            logger.info(f"AI 분석 결과 저장 완료 (GPT 호출): promptType={prompt_type}, userIdx={user_idx}, bizCardIdx={biz_card_idx}")
        else:
            logger.info(f"AI 분석 결과 저장 완료 (캐시 히트): promptType={prompt_type}, userIdx={user_idx}, bizCardIdx={biz_card_idx} - 사용량 카운트 미증가")
        
        return True
        
    except Exception as e:
        logger.error(f"AI 분석 결과 저장 실패: {e}")
        return False
