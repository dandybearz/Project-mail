import os
import sys
import logging
import threading

# --- 개발 환경에서만 HTTP를 허용하는 설정 ---
os.environ['OAUTHLIB_INSECURE_TRANSPORT'] = '1'
# ---------------------------------------------

from flask import Flask, redirect, url_for, session, request, render_template, flash, jsonify
import google_auth_oauthlib.flow
from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials # 추가

# --- 'src' 폴더를 파이썬의 검색 경로에 직접 추가 ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(BASE_DIR, 'src')
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)
# ----------------------------------------------------

# --- src 폴더에서 필요한 모든 모듈 가져오기 ---
try:
    from config import CLIENT_SECRET_FILE, SCOPES, DB_CONFIG
    from mail_classification import classify_user_emails
    import db_utils
    from gmail_api import build_gmail_service, fetch_message_detail
    from data_processor import extract_email_info
    print(">>> 성공: 'src' 폴더 내의 모든 모듈을 정상적으로 가져왔습니다!")
except ModuleNotFoundError as e:
    print(f">>> 오류: 모듈을 찾을 수 없습니다: {e}")
    sys.exit(1)
# ---------------------------------------------------

# --- Flask 앱 설정 ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
app = Flask(__name__, template_folder='templates', static_folder='static')
app.secret_key = os.urandom(24)
# ---------------------

# --- 메일 가져오기 백그라운드 함수 ---
def fetch_and_save_emails(user_id, creds_dict, max_emails=200):
    """사용자의 Gmail에서 메일을 가져와 DB에 저장하는 백그라운드 작업"""
    try:
        print(f"[{user_id}] 메일 가져오기 작업 시작...")
        credentials = Credentials.from_authorized_user_info(creds_dict)
        service = build_gmail_service(credentials)
        
        print(f"[{user_id}] 기존 메일 데이터 삭제 중...")
        if not db_utils.delete_user_data(user_id):
             print(f"[{user_id}] 기존 데이터 삭제 실패. 작업을 중단합니다.")
             return
        print(f"[{user_id}] 기존 데이터 삭제 완료.")

        results = service.users().messages().list(userId='me', maxResults=max_emails, q="in:inbox").execute()
        messages = results.get('messages', [])
        
        if not messages:
            print(f"[{user_id}] 가져올 새로운 메일이 없습니다.")
            return

        print(f"[{user_id}] 총 {len(messages)}개의 메일 상세 정보를 가져옵니다...")
        records_to_save = []
        mail_num_counter = 1
        for msg in messages:
            try:
                msg_detail = fetch_message_detail(service, msg['id'])
                subject, sender, date, detail, has_attach, attach_count = extract_email_info(msg_detail)
                
                # mailNum을 순차적으로 부여
                records_to_save.append((
                    user_id, mail_num_counter, subject, sender, date, detail, has_attach, attach_count
                ))
                mail_num_counter += 1
                # time.sleep(0.05) # API 과호출 방지를 위한 지연은 save_to_db에서 처리될 수 있음
            except Exception as e:
                print(f"[{user_id}] 메일 ID {msg['id']} 처리 중 오류: {e}")
                continue 

        if records_to_save:
             # save_to_db 함수는 executemany를 사용하므로 한 번에 저장 시도
            if db_utils.save_to_db(records_to_save):
                print(f"[{user_id}] {len(records_to_save)}개의 메일을 DB에 성공적으로 저장했습니다.")
            else:
                 print(f"[{user_id}] DB 저장 중 오류 발생.")

    except Exception as e:
        print(f"[{user_id}] 메일 가져오기 전체 작업 중 오류 발생: {e}")
# --------------------------------------------------

# --- 페이지 라우트 ---
@app.route('/')
def lobby():
    return render_template('lobby.html')

@app.route('/join')
def join():
    return render_template('join.html')

@app.route('/main')
def main():
    if 'credentials' not in session:
        flash("메인 페이지에 접근하려면 로그인이 필요합니다.", "info")
        return redirect(url_for('login_page'))
    user_email = session.get('user_email', '알 수 없음')
    return render_template('main.html', user_email=user_email)
# --------------------

# --- 로그인/인증 라우트 ---
@app.route('/login')
def login_page():
    if 'credentials' in session:
        return redirect(url_for('main'))
    return render_template('login.html')

@app.route('/google-login-start')
def google_login_start():
    try:
        flow = google_auth_oauthlib.flow.Flow.from_client_secrets_file(
            CLIENT_SECRET_FILE, scopes=SCOPES)
        redirect_uri = url_for('oauth2callback', _external=True)
        flow.redirect_uri = redirect_uri
        authorization_url, state = flow.authorization_url(
            access_type='offline',
            include_granted_scopes='true',
            prompt='consent'
        )
        session['state'] = state
        return redirect(authorization_url)
    except FileNotFoundError:
        flash("중요 오류: 'client_id.json' 파일을 찾을 수 없습니다.", "error")
        return redirect(url_for('login_page'))
    except Exception as e:
        logging.error(f"구글 로그인 시작 중 오류: {e}")
        flash("로그인 과정에서 오류가 발생했습니다.", "error")
        return redirect(url_for('login_page'))

@app.route('/oauth2callback')
def oauth2callback():
    state = session.get('state')
    if not state:
        flash("세션이 만료되었거나 잘못된 요청입니다.", "error")
        return redirect(url_for('login_page'))
        
    flow = google_auth_oauthlib.flow.Flow.from_client_secrets_file(
        CLIENT_SECRET_FILE, scopes=SCOPES, state=state)
    flow.redirect_uri = url_for('oauth2callback', _external=True)
    authorization_response = request.url
    flow.fetch_token(authorization_response=authorization_response)
    credentials = flow.credentials
    session['credentials'] = {
        'token': credentials.token,
        'refresh_token': credentials.refresh_token,
        'token_uri': credentials.token_uri,
        'client_id': credentials.client_id,
        'client_secret': credentials.client_secret,
        'scopes': credentials.scopes
    }
    
    oauth2_service = build('oauth2', 'v2', credentials=credentials)
    user_info = oauth2_service.userinfo().get().execute()
    session['user_email'] = user_info['email']
    
    flash(f"{user_info['email']} 계정으로 성공적으로 로그인했습니다!", "success")
    return redirect(url_for('main'))

@app.route('/logout')
def logout():
    session.clear()
    flash("성공적으로 로그아웃되었습니다.", "info")
    return redirect(url_for('lobby'))
# ---------------------------

# --- API 라우트들 ---
@app.route('/api/emails/<category>')
def get_emails_by_category(category):
    user_email = session.get('user_email')
    if not user_email: return jsonify({"status": "error", "message": "로그인이 필요합니다."}), 401
    
    conn = None
    try:
        conn = db_utils.get_db_connection()
        with conn.cursor() as cursor:
            if category == 'all':
                sql = "SELECT mailNum as id, sentBy as sender, title as subject, DATE_FORMAT(date, '%%Y-%%m-%%d %%H:%%i') as date FROM mail_info WHERE user_id = %s ORDER BY date DESC LIMIT 200"
                cursor.execute(sql, (user_email,))
            else:
                sql_get_id = "SELECT category_id FROM Categories WHERE REPLACE(LOWER(category_name), ' ', '_') = %s"
                cursor.execute(sql_get_id, (category,))
                category_result = cursor.fetchone()
                if category_result:
                    category_id = category_result['category_id'] # DictCursor 사용 가정
                    sql_get_emails = "SELECT mailNum as id, sentBy as sender, title as subject, DATE_FORMAT(date, '%%Y-%%m-%%d %%H:%%i') as date FROM mail_info WHERE user_id = %s AND categori = %s ORDER BY date DESC"
                    cursor.execute(sql_get_emails, (user_email, str(category_id)))
                else: emails = []
            emails = cursor.fetchall()
        return jsonify({"status": "success", "data": emails})
    except Exception as e:
        logging.error(f"API /api/emails/{category} 오류: {e}", exc_info=True)
        return jsonify({"status": "error", "message": f"데이터 로딩 오류: {e}"}), 500
    finally:
        if conn: conn.close()

#특정 메일의 상세 정보를 가져오는 API
@app.route('/api/email-detail/<int:mail_num>')
def get_email_detail(mail_num):
    user_email = session.get('user_email')
    if not user_email: return jsonify({"status": "error", "message": "로그인이 필요합니다."}), 401

    conn = None
    try:
        conn = db_utils.get_db_connection()
        with conn.cursor() as cursor:
            # mailNum으로 상세 정보 조회 (본문 포함)
            sql = "SELECT title, sentBy as sender, DATE_FORMAT(date, '%%Y-%%m-%%d %%H:%%i') as date, detail FROM mail_info WHERE user_id = %s AND mailNum = %s"
            cursor.execute(sql, (user_email, mail_num))
            email_detail = cursor.fetchone()
        
        if email_detail:
            # HTML 태그 제거 등 간단한 처리 (필요시 data_processor 활용)
            # 여기서는 DB에 저장된 detail을 그대로 반환
            return jsonify({"status": "success", "data": email_detail})
        else:
            return jsonify({"status": "error", "message": "메일을 찾을 수 없습니다."}), 404
    except Exception as e:
        logging.error(f"API /api/email-detail/{mail_num} 오류: {e}", exc_info=True)
        return jsonify({"status": "error", "message": f"상세 정보 로딩 오류: {e}"}), 500
    finally:
        if conn: conn.close()
# ---------------------------------------------

@app.route('/api/stats')
def get_stats():
    user_email = session.get('user_email')
    if not user_email: return jsonify({"status": "error", "message": "로그인이 필요합니다."}), 401
    conn = None
    try:
        conn = db_utils.get_db_connection()
        with conn.cursor() as cursor:
            sql = "SELECT REPLACE(LOWER(c.category_name), ' ', '_') as id, c.category_name as name, COUNT(mi.mailnum) as count FROM mail_info mi JOIN Categories c ON mi.categori = c.category_id WHERE mi.user_id = %s GROUP BY c.category_name, id"
            cursor.execute(sql, (user_email,))
            stats = cursor.fetchall()
            total_count = sum(item['count'] for item in stats)
            for item in stats: item['percentage'] = round((item['count'] / total_count) * 100) if total_count > 0 else 0
        return jsonify({"status": "success", "data": stats})
    except Exception as e:
        logging.error(f"API /api/stats 오류: {e}", exc_info=True)
        return jsonify({"status": "error", "message": f"통계 로딩 오류: {e}"}), 500
    finally:
        if conn: conn.close()

@app.route('/api/emails/delete', methods=['POST'])
def delete_emails():
    user_email = session.get('user_email')
    if not user_email: return jsonify({"status": "error", "message": "로그인이 필요합니다."}), 401
    data = request.get_json(); email_ids = data.get('email_ids', [])
    if not email_ids: return jsonify({"status": "error", "message": "선택된 이메일이 없습니다."}), 400
    conn = None
    try:
        conn = db_utils.get_db_connection()
        with conn.cursor() as cursor:
            placeholders = ','.join(['%s'] * len(email_ids))
            sql = f"DELETE FROM mail_info WHERE user_id = %s AND mailNum IN ({placeholders})"
            cursor.execute(sql, [user_email] + email_ids)
        conn.commit()
        return jsonify({"status": "success", "message": f"{len(email_ids)}개의 메일을 영구 삭제했습니다."})
    except Exception as e:
        if conn: conn.rollback()
        logging.error(f"API /api/emails/delete 오류: {e}", exc_info=True)
        return jsonify({"status": "error", "message": "삭제 오류 발생"}), 500
    finally:
        if conn: conn.close()

@app.route('/api/fetch-emails', methods=['POST'])
def start_fetch_task():
    user_email = session.get('user_email'); creds_dict = session.get('credentials')
    if not user_email or not creds_dict: return jsonify({"status": "error", "message": "로그인이 필요합니다."}), 401
    thread = threading.Thread(target=fetch_and_save_emails, args=(user_email, creds_dict, 200))
    thread.daemon = True; thread.start()
    return jsonify({"status": "success", "message": "Gmail 메일 가져오기 시작됨 (백그라운드 실행)."})

@app.route('/api/classify-emails', methods=['POST'])
def start_classification_task():
    user_email = session.get('user_email')
    if not user_email: return jsonify({"status": "error", "message": "로그인이 필요합니다."}), 401
    thread = threading.Thread(target=classify_user_emails, args=(user_email, DB_CONFIG))
    thread.daemon = True; thread.start()
    return jsonify({"status": "success", "message": "메일 분류 작업 시작됨 (백그라운드 실행)."})

# --- Flask 서버 실행 ---
if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)

