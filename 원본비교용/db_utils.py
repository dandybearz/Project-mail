# src/db_utils.py
import pymysql
import pymysql.cursors
from .config import DB_CONFIG # Corrected: Relative import for config within the same package
import logging

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

def get_db_connection():
    try:
        # DB_CONFIG is copied to add cursorclass, which requires pymysql.cursors
        db_config_with_cursor = DB_CONFIG.copy()
        db_config_with_cursor['cursorclass'] = pymysql.cursors.DictCursor
        return pymysql.connect(**db_config_with_cursor)
    except pymysql.err.MySQLError as e:
        logger.error(f"MySQL 데이터베이스 연결 실패: {e}")
        raise

def delete_user_data(user_id):
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            sql_delete = "DELETE FROM mail_info WHERE user_id = %s"
            cursor.execute(sql_delete, (user_id,))
        conn.commit()
        logger.info(f"[{user_id}] 기존 데이터 삭제 완료.")
        return True
    except Exception as e:
        logger.error(f"데이터 삭제 중 오류 발생: {e}")
        return False
    finally:
        if conn: conn.close()

def get_saved_email_count(user_id):
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            sql = "SELECT COUNT(*) AS count FROM mail_info WHERE user_id = %s"
            cursor.execute(sql, (user_id,))
            result = cursor.fetchone()
            return result['count'] if result else 0
    except Exception as e:
        logger.error(f"저장된 메일 수 조회 중 오류 발생: {e}")
        return 0
    finally:
        if conn: conn.close()

def save_to_db(records):
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            sql = """
            INSERT INTO mail_info (user_id, mailNum, title, sentBy, date, detail, isExistAttachment, attachmentCount)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                title=VALUES(title),
                sentBy=VALUES(sentBy),
                date=VALUES(date),
                detail=VALUES(detail),
                isExistAttachment=VALUES(isExistAttachment),
                attachmentCount=VALUES(attachmentCount)
            """
            cursor.executemany(sql, records)
        conn.commit()
        logger.info(f"[{len(records)}]건 DB 저장 완료.")
        return True
    except Exception as e:
        logger.error(f"DB 저장 중 오류 발생: {e}")
        return False
    finally:
        if conn: conn.close()