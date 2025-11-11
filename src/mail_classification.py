import sys
from sentence_transformers import SentenceTransformer, util
import pymysql
from collections import defaultdict
from kiwipiepy import Kiwi
import logging # 로깅 추가

# --- 로거 설정 ---
# 이 로거는 app.py에서 설정한 로깅 설정을 따르게 됩니다.
logger = logging.getLogger(__name__)
# --------------------

# --- AI 모델 및 형태소 분석기 초기화 (앱 시작 시 한 번만 실행) ---

# 원본: 모델과 kiwi 초기화 코드가 있었음.
# 수정 이유: 웹 서버 환경에서는 앱이 시작될 때 딱 한 번만 로딩하는 것이
#          매번 함수 호출 시 로딩하는 것보다 훨씬 효율적입니다.
#          따라서 이 부분은 그대로 유지합니다.
try:
    print("AI 모델 및 형태소 분석기를 로딩합니다...")
    model = SentenceTransformer("snunlp/KR-SBERT-V40K-klueNLI-augSTS")
    kiwi = Kiwi()
    print("AI 모델 및 형태소 분석기 로딩 완료.")
except Exception as e:
    logger.critical(f"AI 모델 또는 형태소 분석기 초기화 실패: {e}", exc_info=True)
    raise RuntimeError(f"AI 모델 또는 형태소 분석기 초기화 실패: {e}")
# -----------------------------------------------------------

# ------ 삭제 ------
# 원본: DB 연결 코드가 전역 범위에 있었음.
# try:
#     conn = pymysql.connect(...)
#     cursor = conn.cursor()
# except pymysql.Error as e:
#     print(f"DB 연결 오류: {e}")
#     sys.exit(1)

# 삭제 이유: Flask와 같은 웹 서버 환경에서는 여러 사용자가 동시에 접속할 수 있습니다.
#          전역 변수로 DB 연결(conn, cursor)을 하나만 만들어두면,
#          여러 요청이 동시에 이 연결을 사용하려다 충돌하거나 오류가 발생할 수 있습니다.
#          따라서 각 요청(함수 호출)마다 독립적인 DB 연결을 생성하고 사용 후 닫는 것이 안전합니다.
# ----------------

# --- 상수 정의 ---
MAX_TOP_KEYWORDS_GLOBAL = 50
MIN_SIMILARITY_THRESHOLD_FOR_CONSIDERATION = 0.2
FINAL_CLASSIFICATION_THRESHOLD = 0.5
# --------------------

# --- 헬퍼 함수들 ---
# 원본: def get_category_id_by_name(category_name):
# 수정 이유: 전역 cursor 변수가 없어졌으므로, DB 작업을 수행할 cursor 객체를
#          함수를 호출할 때마다 인자로 전달받아야 합니다.
#          또한, 원본 cursor는 튜플을 반환하므로 인덱스로 접근해야 합니다.
#          추가로 예외 처리 로깅을 강화했습니다.
def get_category_id_by_name(cursor, category_name):
    """카테고리 이름으로 ID를 조회합니다."""
    try:
        cursor.execute("SELECT category_id FROM Categories WHERE category_name = %s", (category_name,))
        result = cursor.fetchone()
        # 원본 cursor는 튜플 반환, 인덱스 0으로 ID 접근
        return result[0] if result else None
    except pymysql.Error as e:
        logger.error(f"category_id 조회 오류 (Category: {category_name}): {e}")
        return None
    except Exception as e: # 예상치 못한 오류 로깅 추가
        logger.error(f"get_category_id_by_name 에서 예외 발생: {e}", exc_info=True)
        return None

# 원본: def update_mail_category(user_id, mail_num, classified_value):
# 수정 이유: 전역 cursor와 conn 변수가 없어졌으므로, DB 작업을 수행할 cursor와 conn 객체를
#          함수를 호출할 때마다 인자로 전달받아야 합니다.
#          또한, DB 구조를 변경하지 않기로 했으므로, classified_value가 여전히 숫자 ID(친구 코드 방식)라고 가정하고
#          업데이트를 시도합니다. 분류 실패 시 원본처럼 "Unclassified" 문자열을 저장합니다.
#          (이전 버전에서는 NULL을 저장했으나, 원본 유지를 위해 "Unclassified"로 복원)
def update_mail_category(cursor, conn, user_id, mail_num, category_id_or_name):
    """
    메일의 카테고리를 DB에 업데이트합니다. 숫자 ID 또는 'Unclassified' 문자열을 저장합니다.
    """
    try:
        value_to_save = None
        if isinstance(category_id_or_name, int): # 숫자 ID가 들어온 경우
             value_to_save = str(category_id_or_name) # DB가 VARCHAR이므로 문자열로 변환
        elif category_id_or_name is None or str(category_id_or_name).strip().lower() == 'unclassified': # 분류 실패 또는 명시적 Unclassified
             value_to_save = "Unclassified" # 원본처럼 문자열 저장
        else: # 카테고리 이름(예: 'finance')이 들어온 경우 (1차, 2차 분류)
             category_id = get_category_id_by_name(cursor, category_id_or_name)
             if category_id is not None:
                 value_to_save = str(category_id) # 찾은 ID를 문자열로 변환
             else: # DB에 없는 카테고리 이름이면 Unclassified 처리
                 logger.warning(f"DB에 없는 카테고리 이름 '{category_id_or_name}'으로 업데이트 시도. 'Unclassified'로 저장합니다.")
                 value_to_save = "Unclassified"

        sql = "UPDATE mail_info SET categori = %s WHERE user_id = %s AND mailnum = %s"
        cursor.execute(sql, (value_to_save, user_id, mail_num))
        # conn.commit() # 커밋은 메인 함수에서 한 번에 처리
        return True
    except pymysql.Error as e:
        logger.error(f"DB 업데이트 오류 (UserID: {user_id}, MailNum: {mail_num}, Value: '{category_id_or_name}'): {e}")
        return False
    except Exception as e: # 예상치 못한 오류 로깅 추가
        logger.error(f"update_mail_category 에서 예외 발생: {e}", exc_info=True)
        return False

# 원본: def extract_meaningful_tokens(text):
# 수정 이유: 원본 코드와 동일하게 유지하되, 혹시 모를 Kiwi 분석 중 오류 발생 시 로깅하고
#          빈 리스트를 반환하도록 예외 처리를 추가했습니다. 중복 제거 로직도 추가했습니다.
def extract_meaningful_tokens(text):
    """텍스트에서 의미 있는 명사 토큰을 추출합니다."""
    if not text:
        return []
    try:
        tokens = kiwi.tokenize(text)
        meaningful_words = [token.form for token in tokens if token.tag in ["NNG", "NNP"] and len(token.form) > 1]
        return list(set(meaningful_words)) # 중복 제거
    except Exception as e: # Kiwi 분석 중 오류 발생 시 로깅
        logger.error(f"형태소 분석 중 오류 발생: {e}", exc_info=True)
        return [] # 빈 리스트 반환
# -----------------------------------------------

# --- 메인 분류 함수 (app.py에서 호출됨) ---
# 원본: if __name__ == "__main__": 블록 안에 있던 로직 전체
# 수정 이유: 이 스크립트를 독립적으로 실행하는 대신, app.py에서 특정 사용자에 대해
#          분류 작업을 수행하도록 함수 형태로 만들었습니다.
#          DB 연결/종료 로직을 함수 내부로 옮겼습니다.
def classify_user_emails(user_id, db_config):
    """
    지정된 사용자의 분류되지 않은 모든 메일을 AI로 분류하고 DB에 업데이트합니다.
    친구분의 원본 로직을 최대한 유지합니다.
    """
    conn = None # 함수 시작 시 연결 변수 초기화
    processed_count = 0
    classified_count = 0
    
    try:
        # 함수 호출 시마다 새로운 DB 연결 생성 (DictCursor 불필요, 원본 유지)
        conn = pymysql.connect(**db_config)
        cursor = conn.cursor()
        logger.info(f"[{user_id}] DB 연결 성공.")

        # --- 1. 분류에 필요한 데이터 로드 ---
        # 원본: if __name__ == "__main__": 블록 안에 있었음
        # 수정 이유: 함수 내부로 이동. 로깅 추가.
        logger.info(f"[{user_id}] 분류 기준 데이터 로딩 시작...")
        
        cursor.execute("SELECT omd.domain, c.category_name FROM official_mail_domains omd JOIN Categories c ON omd.category_id = c.category_id")
        official_domains_map = {row[0].lower(): row[1] for row in cursor.fetchall()}

        cursor.execute("SELECT sk.keyword_text, c.category_name FROM SpecialKeywords sk JOIN Categories c ON sk.category_id = c.category_id")
        special_keywords_map = {row[0].lower(): row[1] for row in cursor.fetchall()}

        cursor.execute("""
            SELECT k.keyword_text, c.category_name
            FROM Keywords k
            JOIN Subcategories s ON k.subcategory_id = s.subcategory_id
            JOIN Categories c ON s.category_id = c.category_id
        """)
        db_keywords_data = cursor.fetchall()
        
        if not db_keywords_data:
            logger.warning(f"[{user_id}] DB에 분류 기준 키워드가 없습니다.")
            return {"status": "warning", "message": "DB에 분류 기준 키워드가 없습니다."}

        global_keywords_texts = []
        global_keyword_meta_data = []
        keyword_text_to_global_idx = {}
        for keyword_text, category_name in db_keywords_data:
            if keyword_text not in keyword_text_to_global_idx:
                keyword_text_to_global_idx[keyword_text] = len(global_keywords_texts)
                global_keywords_texts.append(keyword_text)
            global_keyword_meta_data.append((keyword_text, category_name, keyword_text_to_global_idx[keyword_text]))
        
        logger.info(f"[{user_id}] {len(global_keywords_texts)}개의 전체 키워드를 임베딩합니다...")
        # 원본: convert_to_tensor=True 옵션 사용
        # 수정 이유: show_progress_bar=False 옵션 추가 (터미널 로깅으로 대체)
        global_keyword_embeddings = model.encode(global_keywords_texts, convert_to_tensor=True, show_progress_bar=False)
        logger.info(f"[{user_id}] 키워드 임베딩 완료.")

        # --- 2. 분류할 메일 가져오기 ---
        # 원본: if __name__ == "__main__": 블록 안에 있었음. target_user_id 사용.
        # 수정 이유: 함수 내부로 이동. user_id 인자 사용. 로깅 추가.
        #          원본처럼 categori가 NULL이거나 'Unclassified' 문자열인 경우 모두 가져옴
        cursor.execute(
            "SELECT user_id, mailnum, title, detail, categori, sentBy FROM mail_info WHERE user_id = %s AND (categori IS NULL OR categori = '' OR categori = 'Unclassified')",
            (user_id,)
        )
        mails_to_process = cursor.fetchall()
        
        if not mails_to_process:
            logger.info(f"[{user_id}] 새롭게 분류할 메일이 없습니다.")
            return {"status": "success", "message": "새롭게 분류할 메일이 없습니다."}
        
        logger.info(f"[{user_id}] 총 {len(mails_to_process)}개의 메일을 분류합니다.")

        # --- 3. 메일 분류 루프 ---
        # 원본: if __name__ == "__main__": 블록 안에 있었음.
        # 수정 이유: 함수 내부로 이동. DB 업데이트 로직 변경(update_mail_category 호출).
        #          Unclassified 처리 방식 변경 (None 대신 "Unclassified" 문자열).
        #          튜플 인덱스에 맞춰 변수 할당 주석 추가.
        for mail_idx, (m_user_id, mailnum, title, detail, current_categori, sentBy_email) in enumerate(mails_to_process):
            processed_count += 1
            classified_by_any_tier = False
            # final_category_id = None # 더 이상 사용 안 함

            # 1차 분류: 특별 키워드 (제목)
            mail_title_lower = title.lower() if title else ""
            best_category_name_rule = None # 규칙 기반으로 찾은 카테고리 이름
            for special_keyword_text, category_name_from_map in special_keywords_map.items():
                if special_keyword_text in mail_title_lower:
                    best_category_name_rule = category_name_from_map
                    if update_mail_category(cursor, conn, m_user_id, mailnum, best_category_name_rule):
                        classified_by_any_tier = True
                        classified_count += 1
                    break # 첫 번째 매칭되는 규칙으로 분류
            if classified_by_any_tier:
                continue

            # 2차 분류: 공식 도메인 (발신자)
            best_category_name_rule = None
            if sentBy_email:
                sentBy_email_lower = sentBy_email.lower()
                for registered_domain_or_email, category_name_from_map in official_domains_map.items():
                    if registered_domain_or_email in sentBy_email_lower:
                        best_category_name_rule = category_name_from_map
                        if update_mail_category(cursor, conn, m_user_id, mailnum, best_category_name_rule):
                            classified_by_any_tier = True
                            classified_count += 1
                        break # 첫 번째 매칭되는 규칙으로 분류
            if classified_by_any_tier:
                continue

            # 3차 분류: AI 의미 유사도 (제목 + 본문)
            combined_mail_text = (title if title else "") + " " + (detail if detail else "")
            extracted_keywords_for_mail = extract_meaningful_tokens(combined_mail_text)

            if not extracted_keywords_for_mail:
                # 원본처럼 "Unclassified" 문자열 업데이트
                update_mail_category(cursor, conn, m_user_id, mailnum, "Unclassified")
                continue
            
            # --- 원본 AI 분류 로직 시작 ---
            extracted_keyword_embeddings = model.encode(extracted_keywords_for_mail, convert_to_tensor=True)
            all_similarities_matrix = util.pytorch_cos_sim(extracted_keyword_embeddings, global_keyword_embeddings)

            keyword_similarity_list = []
            for i, extracted_kw_text_from_mail in enumerate(extracted_keywords_for_mail):
                for keyword_text_from_db, category_name, global_idx in global_keyword_meta_data:
                    similarity = all_similarities_matrix[i, global_idx].item()
                    if similarity > MIN_SIMILARITY_THRESHOLD_FOR_CONSIDERATION:
                        keyword_similarity_list.append(
                            (similarity, extracted_kw_text_from_mail, keyword_text_from_db, category_name))

            keyword_similarity_list.sort(key=lambda x: x[0], reverse=True)

            top_n_similar_pairs = keyword_similarity_list[:MAX_TOP_KEYWORDS_GLOBAL]
            category_scores_sum = defaultdict(float)
            category_scores_count = defaultdict(int)

            for sim, _, _, category_name in top_n_similar_pairs:
                category_scores_sum[category_name] += sim
                category_scores_count[category_name] += 1
            
            final_category_averages = {
                category: total_sum / category_scores_count[category]
                for category, total_sum in category_scores_sum.items() if category_scores_count[category] > 0
            }

            best_category_name_ai = None # AI가 찾은 최적 카테고리 이름
            highest_avg_similarity = -1.0

            if final_category_averages:
                for category_name, avg_sim in final_category_averages.items():
                    if avg_sim > highest_avg_similarity:
                        highest_avg_similarity = avg_sim
                        best_category_name_ai = category_name

            if best_category_name_ai and highest_avg_similarity >= FINAL_CLASSIFICATION_THRESHOLD:
                # AI가 찾은 카테고리 이름으로 업데이트 시도
                if update_mail_category(cursor, conn, m_user_id, mailnum, best_category_name_ai):
                     # update_mail_category 함수 내부에서 ID 조회 및 업데이트
                     category_id_check = get_category_id_by_name(cursor, best_category_name_ai)
                     if category_id_check is not None: # 유효한 카테고리로 분류된 경우만 카운트
                         classified_count += 1
            else:
                # AI 분류 실패 시 원본처럼 "Unclassified" 문자열 업데이트
                update_mail_category(cursor, conn, m_user_id, mailnum, "Unclassified")
            # --- 원본 AI 분류 로직 끝 ---

        conn.commit() # 모든 업데이트를 한 번에 커밋
        
        logger.info(f"[{user_id}] 분류 작업 완료. {processed_count}개 처리, {classified_count}개 신규 분류.")
        # app.py로 결과를 반환하여 alert 메시지 등에 활용
        return {
            "status": "success", 
            "message": f"총 {processed_count}개 메일 중 {classified_count}개를 새로 분류했습니다.",
        }

    except pymysql.Error as db_err:
        logger.error(f"[{user_id}] DB 오류 발생: {db_err}", exc_info=True)
        if conn: conn.rollback() # 오류 발생 시 롤백
        return {"status": "error", "message": f"DB 오류 발생: {db_err}"}
    except Exception as e:
        logger.error(f"[{user_id}] 분류 작업 중 예외 발생: {e}", exc_info=True)
        if conn: conn.rollback() # 오류 발생 시 롤백
        return {"status": "error", "message": f"분류 작업 중 오류 발생: {e}"}
    finally:
        # 함수 종료 시 반드시 DB 연결 종료
        if conn:
            conn.close()
            logger.info(f"[{user_id}] DB 연결 종료.")

# ------ 삭제 ------
# 원본: if __name__ == "__main__": 블록 및 sys.argv 처리 코드
# if __name__ == "__main__":
#     if len(sys.argv) < 2:
#         print("사용법: python mail_classification.py <target_user_id>")
#         sys.exit(1)
#     target_user_id = sys.argv[1]
#     # ... (원본 로직) ...
#     cursor.close()
#     conn.close()
# 삭제 이유: 이 스크립트는 더 이상 독립적으로 실행되지 않고, app.py의
#          classify_user_emails 함수 호출을 통해서만 실행됩니다.
#          DB 연결 종료 로직은 classify_user_emails 함수 내부의 finally 블록으로 이동했습니다.
# ----------------

