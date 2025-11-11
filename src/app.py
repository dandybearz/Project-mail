import os
import logging
from flask import (
    Flask,
    redirect,
    url_for,
    session,
    request,
    render_template,
    flash,
    jsonify,
    send_file,
    get_flashed_messages,
    Response,
    stream_with_context
)
from flask_cors import CORS
import google.oauth2.credentials
import google_auth_oauthlib.flow
import googleapiclient.discovery
import googleapiclient.errors
from datetime import datetime
import pytz
from bs4 import BeautifulSoup
import pandas as pd
import io
import pymysql.cursors
import time
import base64
from functools import wraps  # login_required 데코레이터를 위해 필요
import secrets
# .config에서 필요한 설정 불러오기
# app.py와 동일한 디렉토리에 config.py가 있다고 가정합니다.
# 실제 프로젝트 구조에 따라 './config' 또는 'config'로 변경될 수 있습니다.
from config import CLIENT_SECRET_FILE, SCOPES, CERT_PEM_PATH, KEY_PEM_PATH, DB_CONFIG, TEMPLATES_FOLDER_PATH, \
    STATIC_FOLDER_PATH
from datetime import datetime, timedelta
import calendar

# 로깅 설정
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
app_logger = logging.getLogger(__name__)

# Flask 앱 초기화
# template_folder와 static_folder는 config에서 경로를 가져옵니다.
app = Flask(__name__,
            template_folder=TEMPLATES_FOLDER_PATH,
            static_folder=STATIC_FOLDER_PATH)

scr_key = secrets.token_urlsafe(16)
app.secret_key = scr_key

# CORS 설정
CORS(app)

# 작업 중단 플래그 (사용자별로 관리)
# 메일 가져오기 작업 중단 요청이 들어왔을 때 해당 사용자의 작업을 중단시키기 위한 플래그
email_fetch_stop_flags = {}  # {user_id: True/False}


# 데이터베이스 연결 함수
def get_db_connection():
    try:
        conn = pymysql.connect(
            host=DB_CONFIG['host'],
            user=DB_CONFIG['user'],
            password=DB_CONFIG['password'],
            database=DB_CONFIG['database'],
            charset=DB_CONFIG['charset'],
            cursorclass=pymysql.cursors.DictCursor
        )
        return conn
    except Exception as e:
        app_logger.error(f"데이터베이스 연결 실패: {e}", exc_info=True)
        # 데이터베이스 연결 실패는 치명적이므로 예외를 다시 발생시켜야 합니다.
        raise


# 로그인 상태 확인 미들웨어 (모든 요청 전에 실행)
@app.before_request
def check_login_status():
    # 로그인, OAuth 콜백, 정적 파일 요청은 로그인 체크를 건너뜀
    if request.endpoint in ['login', 'oauth2callback', 'static']:
        return None

    # 세션에 자격 증명이 없는 경우 로그인 페이지로 리다이렉트
    if 'credentials' not in session:
        session['redirect_after_login'] = request.url  # 로그인 후 돌아올 URL 저장
        flash("로그인이 필요합니다.", "info")
        return redirect(url_for('login'))

    try:
        # 세션에서 자격 증명 불러오기
        credentials_info = session['credentials']
        credentials = google.oauth2.credentials.Credentials.from_authorized_user_info(credentials_info)

        # 만료된 자격 증명 새로고침 (refresh_token이 있는 경우)
        if credentials.expired and credentials.refresh_token:
            credentials.refresh(google.auth.transport.requests.Request())
            session['credentials'] = credentials_to_dict(credentials)
        # 만료되었지만 refresh_token이 없는 경우 (다시 로그인 필요)
        elif credentials.expired and not credentials.refresh_token:
            session.pop('credentials', None)
            session.pop('user_email', None)
            session['redirect_after_login'] = request.url
            flash("세션이 만료되어 다시 로그인해야 합니다.", "info")
            return redirect(url_for('login'))

    except Exception as e:
        app_logger.error(f"로그인 자격 증명 확인 중 오류 발생: {e}", exc_info=True)
        # 오류 발생 시 세션 초기화 및 재로그인 요청
        session.pop('credentials', None)
        session.pop('user_email', None)
        session['redirect_after_login'] = request.url
        flash("로그인 정보가 유효하지 않습니다. 다시 로그인해주세요.", "error")
        return redirect(url_for('login'))

    # 사용자 이메일이 세션에 없는 경우 Google API를 통해 가져와 저장
    if 'user_email' not in session:
        try:
            oauth2_service = googleapiclient.discovery.build('oauth2', 'v2', credentials=credentials)
            user_info = oauth2_service.userinfo().get().execute()
            session['user_email'] = user_info['email']
        except Exception as e:
            app_logger.error(f"사용자 이메일 가져오기 실패: {e}", exc_info=True)
            session.pop('credentials', None)
            session.pop('user_email', None)
            session['redirect_after_login'] = request.url
            flash("사용자 정보를 가져오는 데 실패했습니다. 다시 로그인해주세요.", "error")
            return redirect(url_for('login'))
    return None


# 자격 증명 딕셔너리 변환 (OAuth2 Credential 객체를 세션 저장을 위해 딕셔너리로 변환)
def credentials_to_dict(credentials):
    return {'token': credentials.token,
            'refresh_token': credentials.refresh_token,
            'token_uri': credentials.token_uri,
            'client_id': credentials.client_id,
            'client_secret': credentials.client_secret,
            'scopes': credentials.scopes}


# login_required 데코레이터
# @app.before_request에서 로그인 여부를 확인하므로, 이 데코레이터는 형식적으로만 사용됩니다.
# 실제 로그인 체크 로직은 check_login_status 함수에 있습니다.
def login_required(f):
    @wraps(f)  # 데코레이터가 원본 함수의 메타데이터를 유지하도록 함
    def decorated_function(*args, **kwargs):
        # check_login_status()가 이미 리다이렉트를 처리했거나,
        # 정상적으로 다음으로 진행하도록 허용했을 것입니다.
        return f(*args, **kwargs)

    return decorated_function


# --- 라우트 정의 시작 ---

# 메인 페이지 라우트
@app.route('/')
@login_required  # 로그인된 사용자만 접근 가능
def index():
    return render_template('index.html', user_email=session.get('user_email'))


# Google OAuth2 로그인 시작 라우트
@app.route('/login')
def login():
    # 이전에 플래시된 'info' 메시지 (예: "로그인이 필요합니다.")를 소비하여 중복 표시 방지
    _ = get_flashed_messages(category_filter=['info'])

    try:
        flow = google_auth_oauthlib.flow.Flow.from_client_secrets_file(
            CLIENT_SECRET_FILE, scopes=SCOPES)
        # OAuth 콜백 URI 설정 (외부 접근 가능한 HTTPS URI로 설정)
        redirect_uri = url_for('oauth2callback', _external=True, _scheme='https')
        flow.redirect_uri = redirect_uri

        # 권한 부여 URL 생성
        authorization_url, state = flow.authorization_url(
            access_type='offline',  # refresh token을 받기 위해 offline 액세스 타입 요청
            include_granted_scopes='true')  # 이전에 부여된 스코프 포함 요청
        session['state'] = state  # CSRF 방지를 위해 state 저장
        return redirect(authorization_url)
    except Exception as e:
        app_logger.error(f"'/login' 라우트에서 OAuth 인증 흐름 시작 중 오류 발생: {e}", exc_info=True)
        flash(f"로그인 시스템 초기화 중 오류 발생: {e}. 다시 시도해주세요.", "error")
        return render_template('index.html', user_email=None)


# Google OAuth2 콜백 라우트
@app.route('/oauth2callback')
def oauth2callback():
    if 'state' not in session or request.args.get('state') != session['state']:
        flash("세션 정보가 유효하지 않거나 상태 불일치 오류입니다. 다시 로그인해주세요.", "error")
        session.pop('state', None)
        return redirect(url_for('login'))

    state = session.pop('state')  # 사용 후 state 제거하여 재사용 방지
    flow = google_auth_oauthlib.flow.Flow.from_client_secrets_file(
        CLIENT_SECRET_FILE, scopes=SCOPES, state=state)
    flow.redirect_uri = url_for('oauth2callback', _external=True, _scheme='https')
    authorization_response = request.url

    try:
        # 권한 부여 응답을 사용하여 토큰 가져오기
        flow.fetch_token(authorization_response=authorization_response)
    except Exception as e:
        app_logger.error(f"Google 로그인 토큰을 가져오는 데 실패: {e}", exc_info=True)
        session.pop('credentials', None)
        session.pop('user_email', None)
        flash(f"Google 로그인 토큰을 가져오는 데 실패했습니다: {e}", "error")
        return redirect(url_for('login'))

    credentials = flow.credentials
    session['credentials'] = credentials_to_dict(credentials)  # 자격 증명 세션에 저장

    try:
        # 사용자 이메일 정보 가져오기 (세션에 저장)
        oauth2_service = googleapiclient.discovery.build('oauth2', 'v2', credentials=credentials)
        user_info = oauth2_service.userinfo().get().execute()
        session['user_email'] = user_info['email']
        flash(f"{session['user_email']}님 환영합니다!", "success")
    except Exception as e:
        app_logger.error(f"사용자 이메일 정보 가져오기 실패: {e}", exc_info=True)
        session.pop('credentials', None)
        session.pop('user_email', None)
        flash(f"사용자 정보를 가져오는 데 실패했습니다: {e}", "error")
        return redirect(url_for('login'))

    # 로그인 전 사용자가 요청했던 페이지로 리다이렉트하거나 기본 페이지로 이동
    redirect_to = session.pop('redirect_after_login', url_for('index'))
    return redirect(redirect_to)


# 로그아웃 라우트
@app.route('/logout')
def logout():
    # 세션 정보 삭제
    session.pop('credentials', None)
    session.pop('user_email', None)
    session.pop('state', None)
    flash("로그아웃되었습니다.", "info")
    return redirect(url_for('index'))


# --- 메일 최신화 관련 라우트 ---

# 메일 최신화 확인 페이지 라우트
# confirm_fetch_details.html에서 Gmail 계정 총 메일 수와 DB 저장 메일 수 표시
@app.route('/confirm_fetch_details')
@login_required
def confirm_fetch_details():
    user_email = session.get('user_email')
    if not user_email:
        flash("로그인 정보가 없습니다.", "error")
        return redirect(url_for('login'))

    conn = None
    service = None
    total_gmail_mails = 0  # Gmail 계정의 총 메일 수 추정치
    saved_db_mails = 0  # DB에 저장된 현재 사용자의 메일 수

    try:
        credentials_info = session['credentials']
        credentials = google.oauth2.credentials.Credentials.from_authorized_user_info(credentials_info)
        service = googleapiclient.discovery.build('gmail', 'v1', credentials=credentials)

        # Gmail 계정의 총 메일 개수 추정치 가져오기
        # maxResults=1로 호출하여 resultSizeEstimate를 사용합니다.
        # 이 값은 추정치이며 실제 모든 메일의 정확한 개수가 아닐 수 있습니다.
        app_logger.info(f"[{user_email}] Gmail 계정 총 메일 수 조회 시도...")
        gmail_results_estimate = service.users().messages().list(userId='me', maxResults=1).execute()
        total_gmail_mails = gmail_results_estimate.get('resultSizeEstimate', 0)
        app_logger.info(f"[{user_email}] Gmail 계정 총 메일 수 (추정치): {total_gmail_mails}개")

        conn = get_db_connection()
        with conn.cursor() as cursor:
            # 현재 사용자의 DB에 저장된 메일 수 가져오기
            app_logger.info(f"[{user_email}] DB에 저장된 메일 수 조회 시도...")
            cursor.execute("SELECT COUNT(*) AS count FROM mail_info WHERE user_id = %s", (user_email,))
            result = cursor.fetchone()
            saved_db_mails = result['count'] if result else 0
            app_logger.info(f"[{user_email}] DB에 저장된 메일 수: {saved_db_mails}개")

    except googleapiclient.errors.HttpError as error:
        app_logger.error(f"Gmail API 또는 DB에서 메일 수 조회 중 오류: {error}", exc_info=True)
        flash(f"메일 수 정보를 가져오는 데 실패했습니다: {error}", "error")
        total_gmail_mails = 0
        saved_db_mails = 0
    except Exception as e:
        app_logger.error(f"메일 수 조회 중 예기치 않은 오류: {e}", exc_info=True)
        flash(f"메일 수 정보를 가져오는 데 실패했습니다: {e}", "error")
        total_gmail_mails = 0
        saved_db_mails = 0
    finally:
        if conn:
            conn.close()

    # confirm_fetch_details.html 템플릿 렌더링 시 필요한 정보 전달
    return render_template(
        'confirm_fetch_details.html',
        user_email=user_email,
        total_gmail_mails=total_gmail_mails,
        saved_db_mails=saved_db_mails
    )


# 메일 가져오기 시작 및 진행 페이지로 이동 라우트
# confirm_fetch_details.html에서 '예' 버튼 클릭 시 POST 요청으로 호출됨
@app.route('/get_emails_and_show_progress', methods=['POST'])
@login_required
def get_emails_and_show_progress():
    user_email = session.get('user_email')

    # max_results는 confirm_fetch_details.html에서 사용자 입력이 없으므로,
    # 여기서는 고정값 1000을 사용합니다.
    max_results = 9999  # 최신 메일 1000개를 가져오도록 고정

    # 메일 가져오기 작업에서 사용할 최대 메일 개수를 세션에 저장
    session['fetch_max_results'] = max_results
    # 해당 사용자의 작업 중단 플래그를 초기화 (False = 중단하지 않음)
    global email_fetch_stop_flags
    email_fetch_stop_flags[user_email] = False

    # progress.html 템플릿 렌더링 시 사용자 이메일과 가져올 총 메일 개수 전달
    return render_template('progress.html', user_email=user_email, total_mails_to_fetch=max_results)


# 메일 가져오기 진행 상황을 실시간으로 스트리밍하는 라우트 (SSE 사용)
@app.route('/progress_stream')
@login_required
def progress_stream():
    user_email = session.get('user_email')
    if not user_email:
        # 로그인 정보가 없는 경우 오류 메시지 전송
        return Response("data: {\"status\": \"error\", \"message\": \"User not logged in.\"}\n\n",
                        mimetype="text/event-stream")

    credentials_info = session['credentials']
    credentials = google.oauth2.credentials.Credentials.from_authorized_user_info(credentials_info)
    # 세션에서 가져올 최대 메일 개수를 가져오거나 기본값 1000 사용
    max_results_to_fetch = session.get('fetch_max_results', 9999)

    # SSE 이벤트를 생성하여 클라이언트로 스트리밍하는 내부 함수
    def generate_events():
        global email_fetch_stop_flags
        conn = None
        service = None

        try:
            # Gmail API 서비스 빌드
            service = googleapiclient.discovery.build('gmail', 'v1', credentials=credentials)
            yield f"data: {{\"status\": \"info\", \"message\": \"Gmail API 연결 성공.\", \"step\": \"gmail_connected\"}}\n\n"

            conn = get_db_connection()
            with conn.cursor() as cursor:
                # --- 핵심 로직: 기존 메일 데이터 삭제 ---
                yield "data: {\"status\": \"info\", \"message\": \"기존 메일 데이터를 삭제 중입니다...\", \"step\": \"deleting_old_data\"}\n\n"
                try:
                    # 현재 사용자의 모든 mail_info 데이터를 삭제
                    cursor.execute("DELETE FROM mail_info WHERE user_id = %s", (user_email,))
                    conn.commit()  # 변경사항 커밋
                    app_logger.info(f"[{user_email}] 기존 mail_info 데이터 삭제 완료.")
                    yield "data: {\"status\": \"info\", \"message\": \"기존 메일 데이터 삭제 완료.\", \"step\": \"deleted_old_data\"}\n\n"
                except Exception as e:
                    app_logger.error(f"[{user_email}] 기존 mail_info 데이터 삭제 실패: {e}", exc_info=True)
                    yield f"data: {{\"status\": \"error\", \"message\": \"기존 메일 데이터 삭제 실패: {e}\", \"step\": \"delete_failed\"}}\n\n"
                    conn.rollback()  # 삭제 실패 시 DB 롤백
                    return  # 삭제 실패는 치명적이므로 작업 중단

                # 다음 mailNum (새로 저장될 메일의 번호)을 1부터 시작하도록 설정
                # (테이블 전체를 비웠으므로 1부터 시작해도 무방하며, 안전을 위해 기존 MAX + 1 사용)
                cursor.execute("SELECT MAX(mailNum) AS max_mailNum FROM mail_info WHERE user_id = %s", (user_email,))
                result = cursor.fetchone()
                next_mail_num = (result['max_mailNum'] if result and result['max_mailNum'] is not None else 0) + 1

                yield f"data: {{\"status\": \"info\", \"message\": \"데이터베이스 연결 성공. 메일은 {next_mail_num}부터 새로 저장됩니다.\", \"step\": \"db_connected\"}}\n\n"

                # Gmail API를 사용하여 메일 목록 가져오기 (받은 편지함에서 maxResults_to_fetch 개수만큼)
                results = service.users().messages().list(userId='me', q='in:inbox',
                                                          maxResults=max_results_to_fetch).execute()
                messages = results.get('messages', [])
                total_to_process = len(messages)  # 실제로 처리할 메일의 총 개수

                if total_to_process == 0:
                    yield 'data: {"status": "complete", "message": "새로운 메일이 없거나 가져올 메일이 없습니다.", "total": 0, "processed": 0, "saved_new": 0, "estimated_time_remaining": "00:00:00"}\n\n'
                    return  # 처리할 메일이 없으면 함수 종료

                # 초기 진행 상황 메시지 전송
                yield f"data: {{\"status\": \"progress\", \"message\": \"Gmail에서 메일 목록을 가져왔습니다. 총 {total_to_process}개의 메일을 처리할 예정입니다.\", \"total\": {total_to_process}, \"processed\": 0, \"saved_new\": 0, \"step\": \"fetched_list\", \"estimated_time_remaining\": \"계산 중...\"}}\n\n"

                processed_count = 0  # 처리된 메일 개수
                new_mails_saved_this_session = 0  # 현재 세션에서 DB에 새로 저장된 메일 개수
                start_time = time.time()  # 작업 시작 시간 기록 (남은 시간 계산용)

                # 각 메일에 대한 처리 루프
                for msg in messages:
                    # 사용자 요청에 의한 중단 플래그 확인
                    if email_fetch_stop_flags.get(user_email, False):
                        app_logger.info(f"[{user_email}] progress_stream: 사용자 요청으로 메일 가져오기 중단됨.")
                        yield f"data: {{\"status\": \"stopped\", \"message\": \"사용자 요청으로 작업이 중단되었습니다. 지금까지 {new_mails_saved_this_session}개의 새로운 메일이 저장되었습니다.\", \"total\": {total_to_process}, \"processed\": {processed_count}, \"saved_new\": {new_mails_saved_this_session}, \"estimated_time_remaining\": \"00:00:00\"}}\n\n"
                        break  # 루프 중단

                    msg_id = msg['id']  # Gmail 메시지 고유 ID

                    try:
                        # 메일 상세 정보 (헤더, 본문, 첨부파일 정보) 가져오기
                        msg_full = service.users().messages().get(userId='me', id=msg_id, format='full').execute()
                        headers = msg_full['payload']['headers']

                        # 메일 헤더에서 특정 값 추출을 위한 헬퍼 함수
                        def get_header_value(name, headers_list):
                            for header in headers_list:
                                if header['name'] == name:
                                    return header['value']
                            return None

                        msg_from = get_header_value('From', headers)
                        msg_subject = get_header_value('Subject', headers)
                        msg_date_str = get_header_value('Date', headers)

                        # 날짜 파싱 및 UTC -> KST 변환 로직
                        msg_date = None
                        if msg_date_str:
                            date_formats = [
                                '%a, %d %b %Y %H:%M:%S %z',  # 예: Tue, 17 Jun 2025 08:08:29 +0900
                                '%a, %d %b %Y %H:%M:%S %Z',  # 예: Tue, 17 Jun 2025 08:08:29 KST
                                '%a, %d %b %Y %H:%M:%S %z (%Z)',  # 예: Tue, 17 Jun 2025 08:08:29 +0900 (KST)
                                '%a, %d %b %Y %H:%M:%S %z%Z',  # 예: Tue, 17 Jun 2025 08:08:29 +0900KST
                                '%a, %d %b %Y %H:%M:%S',  # 시간대 정보 없는 경우 (UTC로 가정)
                                '%d %b %Y %H:%M:%S %z',  # 요일 없는 경우
                                '%d %b %Y %H:%M:%S',  # 요일 없고 시간대 없는 경우
                            ]

                            for fmt in date_formats:
                                try:
                                    temp_date_str = msg_date_str
                                    # 시간대 약어 제거 (파싱 오류 방지)
                                    temp_date_str = temp_date_str.replace('GMT', '').replace('KST', '').strip()
                                    if '(' in temp_date_str and ')' in temp_date_str:
                                        temp_date_str = temp_date_str.split('(')[0].strip()

                                    date_obj_utc = datetime.strptime(temp_date_str, fmt)

                                    # 시간대 정보가 없는 경우 UTC로 간주
                                    if date_obj_utc.tzinfo is None or date_obj_utc.tzinfo.utcoffset(
                                            date_obj_utc) is None:
                                        date_obj_utc = pytz.utc.localize(date_obj_utc)

                                    # KST (한국 표준시)로 변환
                                    kst_timezone = pytz.timezone('Asia/Seoul')
                                    date_obj_kst = date_obj_utc.astimezone(kst_timezone)
                                    msg_date = date_obj_kst.strftime('%Y-%m-%d %H:%M:%S')
                                    break  # 성공적으로 파싱하면 루프 종료
                                except ValueError:
                                    continue  # 현재 형식으로 실패 시 다음 형식 시도
                                except Exception as e:
                                    app_logger.warning(f"날짜 파싱 중 예상치 못한 오류 ({msg_id}, 형식: {fmt}): {msg_date_str} - {e}")
                                    continue  # 오류 발생 시에도 다음 형식 시도

                        # 모든 형식으로 파싱 실패한 경우 현재 시간으로 설정
                        if msg_date is None:
                            app_logger.warning(f"모든 형식으로 날짜 파싱 실패 ({msg_id}): {msg_date_str}. 현재 시간으로 설정.")
                            msg_date = datetime.now(pytz.timezone('Asia/Seoul')).strftime('%Y-%m-%d %H:%M:%S')

                        msg_detail = ""
                        # 메일 본문 내용 추출 (text/plain 또는 text/html)
                        if 'parts' in msg_full['payload']:
                            for part in msg_full['payload']['parts']:
                                if part['mimeType'] == 'text/plain' and 'body' in part and 'data' in part['body']:
                                    msg_detail = base64.urlsafe_b64decode(part['body']['data']).decode('utf-8')
                                    break
                                elif part['mimeType'] == 'text/html' and 'body' in part and 'data' in part['body']:
                                    html_content = base64.urlsafe_b64decode(part['body']['data']).decode('utf-8')
                                    soup = BeautifulSoup(html_content, 'html.parser')
                                    msg_detail = soup.get_text(separator='\n', strip=True)  # HTML 태그 제거
                                    # HTML 본문 내에 더 깊은 파트가 있을 경우 처리
                                    if not msg_detail.strip() and 'parts' in part:
                                        for sub_part in part['parts']:
                                            if sub_part['mimeType'] == 'text/plain' and 'body' in sub_part and 'data' in \
                                                    sub_part['body']:
                                                msg_detail = base64.urlsafe_b64decode(sub_part['body']['data']).decode(
                                                    'utf-8')
                                                break
                                            elif sub_part[
                                                'mimeType'] == 'text/html' and 'body' in sub_part and 'data' in \
                                                    sub_part['body']:
                                                html_content_nested = base64.urlsafe_b64decode(
                                                    sub_part['body']['data']).decode('utf-8')
                                                soup_nested = BeautifulSoup(html_content_nested, 'html.parser')
                                                msg_detail = soup_nested.get_text(separator='\n', strip=True)
                                                break
                        # parts가 없는 단일 본문 처리
                        elif 'body' in msg_full['payload'] and 'data' in msg_full['payload']['body']:
                            if msg_full['payload']['mimeType'] == 'text/plain':
                                msg_detail = base64.urlsafe_b64decode(msg_full['payload']['body']['data']).decode(
                                    'utf-8')
                            elif msg_full['payload']['mimeType'] == 'text/html':
                                html_content = base64.urlsafe_b64decode(msg_full['payload']['body']['data']).decode(
                                    'utf-8')
                                soup = BeautifulSoup(html_content, 'html.parser')
                                msg_detail = soup.get_text(separator='\n', strip=True)

                        attachment_count = 0
                        # 첨부파일 개수 확인
                        if 'parts' in msg_full['payload']:
                            for part in msg_full['payload']['parts']:
                                if 'filename' in part and part['filename']:
                                    attachment_count += 1

                        # 데이터베이스에 메일 정보 저장
                        sql = """
                        INSERT INTO mail_info (user_id, mailNum, title, sentBy, date, detail, isExistAttachment, attachmentCount)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """
                        cursor.execute(sql, (
                            user_email, next_mail_num, msg_subject, msg_from, msg_date,
                            msg_detail, 'Yes' if attachment_count > 0 else 'No', attachment_count
                        ))
                        conn.commit()  # 각 메일 저장 후 커밋
                        new_mails_saved_this_session += 1  # 새로 저장된 메일 수 증가
                        processed_count += 1  # 처리된 메일 수 증가
                        next_mail_num += 1  # 다음 메일을 위한 mailNum 증가

                        # 남은 시간 계산
                        elapsed_time = time.time() - start_time  # 경과 시간
                        avg_time_per_mail = elapsed_time / processed_count if processed_count > 0 else 0  # 메일당 평균 시간
                        remaining_mails = total_to_process - processed_count  # 남은 메일 수
                        estimated_remaining_time_seconds = remaining_mails * avg_time_per_mail  # 예상 남은 시간 (초)

                        # 초를 시:분:초 형식으로 변환
                        m, s = divmod(int(estimated_remaining_time_seconds), 60)
                        h, m = divmod(m, 60)
                        estimated_time_str = f"{h:02d}:{m:02d}:{s:02d}"

                        # 진행 상황 업데이트 이벤트 전송
                        yield f"data: {{\"status\": \"progress\", \"message\": \"메일 {processed_count}/{total_to_process} 저장 중: {msg_subject}\", \"total\": {total_to_process}, \"processed\": {processed_count}, \"saved_new\": {new_mails_saved_this_session}, \"estimated_time_remaining\": \"{estimated_time_str}\"}}\n\n"

                    except googleapiclient.errors.HttpError as error:
                        app_logger.error(f"Gmail API 호출 오류 (메시지 {msg_id}): {error}", exc_info=True)
                        yield f"data: {{\"status\": \"warning\", \"message\": \"메일 {msg_id} 처리 중 Gmail API 오류 발생: {error}\", \"total\": {total_to_process}, \"processed\": {processed_count}, \"saved_new\": {new_mails_saved_this_session}, \"estimated_time_remaining\": \"{estimated_time_str if 'estimated_time_str' in locals() else 'N/A'}\"}}\n\n"
                        if conn: conn.rollback()  # 오류 발생 시 롤백
                        continue  # 다음 메일로 계속 진행
                    except Exception as e:
                        app_logger.error(f"메일 {msg_id} 처리 중 예기치 않은 오류: {e}", exc_info=True)
                        yield f"data: {{\"status\": \"warning\", \"message\": \"메일 {msg_id} 처리 중 예상치 못한 오류 발생: {e}\", \"total\": {total_to_process}, \"processed\": {processed_count}, \"saved_new\": {new_mails_saved_this_session}, \"estimated_time_remaining\": \"{estimated_time_str if 'estimated_time_str' in locals() else 'N/A'}\"}}\n\n"
                        if conn: conn.rollback()  # 오류 발생 시 롤백
                        continue  # 다음 메일로 계속 진행
                    time.sleep(0.05)  # 서버 부하를 줄이기 위해 짧은 대기 시간

            # 모든 메일 처리가 완료되면 최종 완료 이벤트 전송
            yield f"data: {{\"status\": \"complete\", \"message\": \"모든 메일 처리가 완료되었습니다. 총 {new_mails_saved_this_session}개의 새로운 메일이 저장되었습니다.\", \"total\": {total_to_process}, \"processed\": {processed_count}, \"saved_new\": {new_mails_saved_this_session}, \"estimated_time_remaining\": \"00:00:00\"}}\n\n"

        except Exception as e:
            app_logger.error(f"메일 가져오기 중 치명적인 오류 발생: {e}", exc_info=True)
            # 치명적인 오류 발생 시 오류 이벤트 전송
            yield f"data: {{\"status\": \"error\", \"message\": \"메일 가져오기 중 치명적인 오류 발생: {e}\", \"total\": 0, \"processed\": 0, \"saved_new\": 0, \"estimated_time_remaining\": \"오류\"}}\n\n"
        finally:
            if conn: conn.close()  # DB 연결 종료
            email_fetch_stop_flags[user_email] = False  # 작업 완료/오류/중단 시 플래그 초기화

    return Response(stream_with_context(generate_events()), mimetype='text/event-stream')


# 메일 가져오기 중단 요청 라우트
@app.route('/stop_mail_fetch', methods=['POST'])
@login_required
def stop_mail_fetch():
    user_email = session.get('user_email')
    if user_email:
        global email_fetch_stop_flags
        # 해당 사용자의 중단 플래그를 True로 설정하여 진행 중인 작업을 중단시킵니다.
        email_fetch_stop_flags[user_email] = True
        app_logger.info(f"[{user_email}] 메일 가져오기 중단 요청 수신.")
        return jsonify({"status": "success", "message": "메일 가져오기 중단 요청이 접수되었습니다."})
    return jsonify({"status": "error", "message": "로그인되지 않은 사용자입니다."}), 401


# 저장된 이메일 보기 라우트
@app.route('/view_saved_emails')
@login_required
def view_saved_emails():
    user_email = session.get('user_email')
    conn = None
    emails = []
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            # mailNum을 기준으로 정렬하여 가져옵니다. (이제 mailNum이 ID 역할)
            sql = "SELECT mailNum, title, sentBy, date, isExistAttachment, attachmentCount FROM mail_info WHERE user_id = %s ORDER BY date DESC"
            cursor.execute(sql, (user_email,))
            emails = cursor.fetchall()
    except Exception as e:
        app_logger.error(f"저장된 이메일 조회 중 오류: {e}", exc_info=True)
        flash(f"저장된 이메일을 불러오는 데 실패했습니다: {e}", "error")
    finally:
        if conn: conn.close()
    return render_template('saved_emails.html', emails=emails)


# 특정 이메일 상세 정보 가져오기 라우트
@app.route('/get_email_detail/<int:mail_num>')
@login_required
def get_email_detail(mail_num):
    user_email = session.get('user_email')
    conn = None
    email_detail = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            # mailNum을 사용하여 특정 메일의 상세 정보를 조회합니다.
            sql = "SELECT title, sentBy, date, detail, isExistAttachment, attachmentCount FROM mail_info WHERE user_id = %s AND mailNum = %s"
            cursor.execute(sql, (user_email, mail_num))
            email_detail = cursor.fetchone()

        if email_detail:
            return jsonify(email_detail)
        else:
            return jsonify({"error": "메일을 찾을 수 없습니다."}), 404
    except Exception as e:
        app_logger.error(f"메일 상세 정보 조회 중 오류: {e}", exc_info=True)
        return jsonify({"error": f"메일 상세 정보 조회 중 오류 발생: {e}"}), 500
    finally:
        if conn: conn.close()


# 이메일 데이터를 Excel 파일로 내보내기 라우트
@app.route('/export_emails_to_excel')
@login_required
def export_emails_to_excel():
    user_email = session.get('user_email')
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            # mailNum을 '메일 ID'로 내보내기 위해 SQL 쿼리에서 별칭을 사용합니다.
            sql = "SELECT mailNum AS id, title, sentBy, date, detail, isExistAttachment, attachmentCount FROM mail_info WHERE user_id = %s ORDER BY date DESC"
            cursor.execute(sql, (user_email,))
            emails = cursor.fetchall()

        if not emails:
            flash("내보낼 이메일이 없습니다.", "info")
            return redirect(url_for('view_saved_emails'))

        df = pd.DataFrame(emails)
        # 컬럼명 한글로 변경
        df = df.rename(columns={
            'id': '메일 ID', 'title': '제목', 'sentBy': '보낸 사람', 'date': '날짜',
            'detail': '내용', 'isExistAttachment': '첨부파일 유무', 'attachmentCount': '첨부파일 개수'
        })

        output = io.BytesIO()
        # pandas의 ExcelWriter를 사용하여 DataFrame을 Excel 파일로 저장
        with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
            df.to_excel(writer, index=False, sheet_name='Saved Emails')
        output.seek(0)  # 파일 포인터를 시작으로 이동

        # 생성된 Excel 파일을 첨부파일 형태로 클라이언트에 전송
        return send_file(output, as_attachment=True, download_name=f'{datetime.today().strftime('%y%m%d%H%M%S')}_{user_email}.xlsx',
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    except Exception as e:
        app_logger.error(f"엑셀 내보내기 중 오류: {e}", exc_info=True)
        flash(f"엑셀 파일 내보내기 실패: {e}", "error")
        return redirect(url_for('view_saved_emails'))
    finally:
        if conn: conn.close()


# SSL 컨텍스트 설정 (개발용: 실제 배포 시에는 Nginx/Apache 같은 웹 서버에서 SSL을 처리해야 합니다.)
context = (CERT_PEM_PATH, KEY_PEM_PATH)


# --- API 라우트들 ---

# 대시보드 통계 데이터 API
@app.route('/api/stats')
@login_required
def get_dashboard_stats():
    user_email = session.get('user_email')
    conn = None

    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            # 총 메일 수
            cursor.execute("SELECT COUNT(*) as total FROM mail_info WHERE user_id = %s", (user_email,))
            total_emails = cursor.fetchone()['total']

            # 첨부파일 포함 메일 수
            cursor.execute(
                "SELECT COUNT(*) as attachment_count FROM mail_info WHERE user_id = %s AND isExistAttachment = 'Yes'",
                (user_email,))
            attachment_emails = cursor.fetchone()['attachment_count']

            # 오늘 받은 메일 수 (KST 기준)
            kst = pytz.timezone('Asia/Seoul')
            today_start = datetime.now(kst).replace(hour=0, minute=0, second=0, microsecond=0)
            cursor.execute("""
                SELECT COUNT(*) as today_count 
                FROM mail_info 
                WHERE user_id = %s AND date >= %s
            """, (user_email, today_start.strftime('%Y-%m-%d %H:%M:%S')))
            today_emails = cursor.fetchone()['today_count']

            # 이번 주 받은 메일 수
            week_start = today_start - timedelta(days=today_start.weekday())
            cursor.execute("""
                SELECT COUNT(*) as week_count 
                FROM mail_info 
                WHERE user_id = %s AND date >= %s
            """, (user_email, week_start.strftime('%Y-%m-%d %H:%M:%S')))
            week_emails = cursor.fetchone()['week_count']

            # 발신자별 통계 (상위 10명)
            cursor.execute("""
                SELECT sentBy, COUNT(*) as count 
                FROM mail_info 
                WHERE user_id = %s 
                GROUP BY sentBy 
                ORDER BY count DESC 
                LIMIT 10
            """, (user_email,))
            top_senders = cursor.fetchall()

            # 월별 메일 수 (최근 6개월)
            monthly_stats = []
            for i in range(6):
                current_date = datetime.now(kst).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                target_month = current_date - timedelta(days=30 * i)
                month_start = target_month.replace(day=1)

                # 다음 달의 첫째 날에서 하루 빼기 = 해당 월의 마지막 날
                if month_start.month == 12:
                    next_month = month_start.replace(year=month_start.year + 1, month=1)
                else:
                    next_month = month_start.replace(month=month_start.month + 1)
                month_end = next_month - timedelta(days=1)

                cursor.execute("""
                    SELECT COUNT(*) as count 
                    FROM mail_info 
                    WHERE user_id = %s AND date >= %s AND date <= %s
                """, (user_email, month_start.strftime('%Y-%m-%d'), month_end.strftime('%Y-%m-%d 23:59:59')))

                count = cursor.fetchone()['count']
                monthly_stats.append({
                    'month': month_start.strftime('%Y-%m'),
                    'month_name': f"{month_start.month}월",
                    'count': count
                })

            monthly_stats.reverse()  # 시간순 정렬

            # 시간대별 메일 수 (24시간)
            cursor.execute("""
                SELECT HOUR(date) as hour, COUNT(*) as count 
                FROM mail_info 
                WHERE user_id = %s AND date IS NOT NULL
                GROUP BY HOUR(date) 
                ORDER BY hour
            """, (user_email,))
            hourly_data = cursor.fetchall()

            # 24시간 데이터를 0부터 23까지 채우기
            hourly_dict = {row['hour']: row['count'] for row in hourly_data if row['hour'] is not None}
            hourly_stats = []
            for hour in range(24):
                hourly_stats.append({
                    'hour': f"{hour:02d}:00",
                    'count': hourly_dict.get(hour, 0)
                })

            # 카테고리별 통계
            cursor.execute("""
                SELECT 
                    COALESCE(category, '기타') as category, 
                    COUNT(*) as count 
                FROM mail_info 
                WHERE user_id = %s 
                GROUP BY COALESCE(category, '기타')
                ORDER BY count DESC
            """, (user_email,))
            category_stats = cursor.fetchall()

            # 요일별 통계
            cursor.execute("""
                SELECT 
                    DAYOFWEEK(date) as day_of_week,
                    COUNT(*) as count 
                FROM mail_info 
                WHERE user_id = %s AND date IS NOT NULL
                GROUP BY DAYOFWEEK(date)
                ORDER BY day_of_week
            """, (user_email,))
            weekday_data = cursor.fetchall()

            # 요일명으로 변환
            weekday_names = ['일', '월', '화', '수', '목', '금', '토']
            weekday_stats = []
            weekday_dict = {row['day_of_week']: row['count'] for row in weekday_data if row['day_of_week']}
            for day in range(1, 8):  # MySQL DAYOFWEEK: 1=일요일, 7=토요일
                weekday_stats.append({
                    'day': weekday_names[day - 1],
                    'count': weekday_dict.get(day, 0)
                })

            # 대략적인 저장 공간 계산 (문자 수 기반 추정)
            cursor.execute("""
                SELECT SUM(
                    COALESCE(LENGTH(title), 0) + 
                    COALESCE(LENGTH(sentBy), 0) + 
                    COALESCE(LENGTH(detail), 0)
                ) as total_chars 
                FROM mail_info 
                WHERE user_id = %s
            """, (user_email,))

            result = cursor.fetchone()
            total_chars = result['total_chars'] if result and result['total_chars'] else 0
            storage_mb = round(total_chars * 2 / (1024 * 1024), 2)  # UTF-8 대략 계산

            # 읽지 않은 메일 수 (임시로 전체의 15%로 가정)
            unread_emails = max(0, int(total_emails * 0.15))

            return jsonify({
                'status': 'success',
                'data': {
                    'totalEmails': total_emails,
                    'unreadEmails': unread_emails,
                    'todayEmails': today_emails,
                    'weekEmails': week_emails,
                    'attachmentEmails': attachment_emails,
                    'storageMB': storage_mb,
                    'topSenders': top_senders,
                    'monthlyStats': monthly_stats,
                    'hourlyStats': hourly_stats,
                    'categoryStats': category_stats,
                    'weekdayStats': weekday_stats,
                    'lastSync': '방금 전'
                }
            })

    except Exception as e:
        app_logger.error(f"통계 데이터 조회 중 오류: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500
    finally:
        if conn:
            conn.close()


# 최근 활동 로그 API
@app.route('/api/recent_activity')
@login_required
def get_recent_activity():
    user_email = session.get('user_email')

    # 실제로는 활동 로그 테이블이 필요하지만, 현재는 임시 데이터
    activities = [
        {
            'icon': 'sync',
            'iconClass': 'fas fa-sync',
            'text': '메일 데이터베이스가 업데이트되었습니다',
            'time': '5분 전',
            'type': 'sync'
        },
        {
            'icon': 'view',
            'iconClass': 'fas fa-tags',
            'text': '메일 자동 분류가 완료되었습니다',
            'time': '20분 전',
            'type': 'classify'
        },
        {
            'icon': 'export',
            'iconClass': 'fas fa-chart-line',
            'text': '통계 데이터를 조회했습니다',
            'time': '1시간 전',
            'type': 'view'
        }
    ]

    return jsonify({
        'status': 'success',
        'data': activities
    })


# 메일 검색 API
@app.route('/api/search_emails')
@login_required
def search_emails():
    user_email = session.get('user_email')
    query = request.args.get('q', '')
    sender = request.args.get('sender', '')
    date_from = request.args.get('date_from', '')
    date_to = request.args.get('date_to', '')
    has_attachment = request.args.get('has_attachment', '')

    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            # 동적 쿼리 생성
            where_conditions = ["user_id = %s"]
            params = [user_email]

            if query:
                where_conditions.append("(title LIKE %s OR detail LIKE %s)")
                params.extend([f'%{query}%', f'%{query}%'])

            if sender:
                where_conditions.append("sentBy LIKE %s")
                params.append(f'%{sender}%')

            if date_from:
                where_conditions.append("date >= %s")
                params.append(date_from)

            if date_to:
                where_conditions.append("date <= %s")
                params.append(date_to + ' 23:59:59')

            if has_attachment:
                where_conditions.append("isExistAttachment = %s")
                params.append('Yes' if has_attachment.lower() == 'true' else 'No')

            sql = f"""
                SELECT mailNum, title, sentBy, date, isExistAttachment, attachmentCount
                FROM mail_info 
                WHERE {' AND '.join(where_conditions)}
                ORDER BY date DESC
                LIMIT 100
            """

            cursor.execute(sql, params)
            results = cursor.fetchall()

            return jsonify({
                'status': 'success',
                'data': results,
                'count': len(results)
            })

    except Exception as e:
        app_logger.error(f"메일 검색 중 오류: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500
    finally:
        if conn:
            conn.close()


# --- 새로운 페이지 라우트들 ---

# 통계 분석 페이지
@app.route('/statistics')
@login_required
def statistics_page():
    return render_template('statistics.html', user_email=session.get('user_email'))



# 고급 검색 페이지
@app.route('/advanced_search')
@login_required
def advanced_search_page():
    return render_template('advanced_search.html', user_email=session.get('user_email'))


# 메일 분류 설정 페이지
@app.route('/classification_settings')
@login_required
def classification_settings():
    return render_template('classification_settings.html', user_email=session.get('user_email'))


# 사용자 설정 페이지
@app.route('/user_settings')
@login_required
def user_settings():
    return render_template('user_settings.html', user_email=session.get('user_email'))


# 메일 분류 실행 API
@app.route('/api/classify_emails', methods=['POST'])
@login_required
def classify_emails():
    user_email = session.get('user_email')
    classification_type = request.json.get('type', 'auto') if request.is_json else 'auto'

    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            # 간단한 키워드 기반 분류 규칙
            categories = {
                '업무': ['work', '업무', '회의', '미팅', '프로젝트', '보고서', 'meeting', 'project', '계약', '제안', '일정'],
                '쇼핑': ['쇼핑', '구매', '주문', '배송', '결제', 'shop', 'order', 'delivery', 'payment', '카트', '할인'],
                '소셜': ['facebook', 'twitter', 'instagram', 'linkedin', 'social', '친구', '초대', '팔로우'],
                '뉴스레터': ['newsletter', '뉴스레터', 'unsubscribe', '구독', 'news', '소식', '업데이트'],
                '금융': ['bank', '은행', '카드', '결제', '송금', '입금', 'payment', 'transaction', '대출', '투자'],
                '교육': ['교육', '강의', '수업', '학습', 'education', 'course', '세미나', '워크샵'],
                '여행': ['여행', '항공', '호텔', '예약', 'travel', 'flight', 'booking', '숙박']
            }

            # 분류되지 않은 메일들 또는 '기타'로 분류된 메일들 가져오기
            cursor.execute("""
                SELECT mailNum, title, sentBy, detail
                FROM mail_info 
                WHERE user_id = %s AND (category IS NULL OR category = '' OR category = '기타')
                LIMIT 500
            """, (user_email,))

            unclassified_mails = cursor.fetchall()
            classified_count = 0

            for mail in unclassified_mails:
                # 제목, 발신자, 내용을 합쳐서 분류 텍스트 생성
                mail_text = ""
                if mail['title']:
                    mail_text += mail['title'] + " "
                if mail['sentBy']:
                    mail_text += mail['sentBy'] + " "
                if mail['detail']:
                    mail_text += mail['detail'][:200] + " "  # 내용은 처음 200자만

                mail_text = mail_text.lower()

                assigned_category = '기타'
                max_matches = 0

                # 각 카테고리별로 키워드 매칭 점수 계산
                for category, keywords in categories.items():
                    matches = sum(1 for keyword in keywords if keyword.lower() in mail_text)
                    if matches > max_matches:
                        max_matches = matches
                        assigned_category = category

                # 최소 1개 이상의 키워드가 매칭된 경우만 분류
                if max_matches > 0:
                    cursor.execute("""
                        UPDATE mail_info 
                        SET category = %s 
                        WHERE user_id = %s AND mailNum = %s
                    """, (assigned_category, user_email, mail['mailNum']))
                    classified_count += 1

            conn.commit()

            return jsonify({
                'status': 'success',
                'message': f'{classified_count}개의 메일이 자동 분류되었습니다.',
                'classified_count': classified_count
            })

    except Exception as e:
        app_logger.error(f"메일 분류 중 오류: {e}", exc_info=True)
        if conn:
            conn.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500
    finally:
        if conn:
            conn.close()


# 분류된 메일 보기
@app.route('/view_classified_emails')
@login_required
def view_classified_emails():
    user_email = session.get('user_email')
    category = request.args.get('category', 'all')

    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            if category == 'all':
                cursor.execute("""
                    SELECT mailNum, title, sentBy, date, 
                           COALESCE(category, '기타') as category, 
                           isExistAttachment, attachmentCount
                    FROM mail_info 
                    WHERE user_id = %s 
                    ORDER BY date DESC
                    LIMIT 100
                """, (user_email,))
            else:
                cursor.execute("""
                    SELECT mailNum, title, sentBy, date, 
                           COALESCE(category, '기타') as category, 
                           isExistAttachment, attachmentCount
                    FROM mail_info 
                    WHERE user_id = %s AND COALESCE(category, '기타') = %s
                    ORDER BY date DESC
                    LIMIT 100
                """, (user_email, category))

            emails = cursor.fetchall()

            # 카테고리별 통계
            cursor.execute("""
                SELECT 
                    COALESCE(category, '기타') as category, 
                    COUNT(*) as count
                FROM mail_info 
                WHERE user_id = %s
                GROUP BY COALESCE(category, '기타')
                ORDER BY count DESC
            """, (user_email,))

            category_stats = cursor.fetchall()

            return render_template('classified_emails.html',
                                   emails=emails,
                                   category_stats=category_stats,
                                   selected_category=category,
                                   user_email=user_email)

    except Exception as e:
        app_logger.error(f"분류된 메일 조회 중 오류: {e}", exc_info=True)
        flash(f"분류된 메일을 불러오는 데 실패했습니다: {e}", "error")
        return redirect(url_for('index'))
    finally:
        if conn:
            conn.close()


# 데이터베이스 최적화 API
@app.route('/api/optimize_database', methods=['POST'])
@login_required
def optimize_database():
    user_email = session.get('user_email')
    conn = None

    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            # 중복 메일 제거 (제목과 발신자가 같고 날짜가 1분 이내인 경우)
            cursor.execute("""
                DELETE m1 FROM mail_info m1
                INNER JOIN mail_info m2 
                WHERE m1.mailNum > m2.mailNum
                AND m1.user_id = m2.user_id
                AND m1.user_id = %s
                AND m1.title = m2.title
                AND m1.sentBy = m2.sentBy
                AND ABS(TIMESTAMPDIFF(SECOND, m1.date, m2.date)) < 60
            """, (user_email,))

            removed_duplicates = cursor.rowcount

            # 빈 제목이나 내용인 메일 정리
            cursor.execute("""
                UPDATE mail_info 
                SET title = '(제목 없음)' 
                WHERE user_id = %s AND (title IS NULL OR title = '')
            """, (user_email,))

            # 인덱스 최적화 (필요한 경우)
            try:
                cursor.execute("ANALYZE TABLE mail_info")
            except:
                pass  # 일부 DB에서 지원하지 않을 수 있음

            conn.commit()

            return jsonify({
                'status': 'success',
                'message': f'데이터베이스 최적화가 완료되었습니다. {removed_duplicates}개의 중복 메일이 제거되었습니다.',
                'removed_duplicates': removed_duplicates
            })

    except Exception as e:
        app_logger.error(f"데이터베이스 최적화 중 오류: {e}", exc_info=True)
        if conn:
            conn.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500
    finally:
        if conn:
            conn.close()


# 백업 생성 API
@app.route('/api/create_backup', methods=['POST'])
@login_required
def create_backup():
    user_email = session.get('user_email')
    backup_type = request.json.get('type', 'full')  # full, emails_only, settings_only

    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            # 사용자의 모든 메일 데이터 가져오기
            cursor.execute("""
                SELECT * FROM mail_info WHERE user_id = %s ORDER BY date DESC
            """, (user_email,))

            emails = cursor.fetchall()

            # 백업 파일 생성
            backup_data = {
                'user_email': user_email,
                'backup_date': datetime.now().isoformat(),
                'backup_type': backup_type,
                'total_emails': len(emails),
                'emails': emails
            }

            # JSON 형태로 백업 데이터 생성
            import json
            backup_json = json.dumps(backup_data, ensure_ascii=False, indent=2, default=str)

            # 백업 파일명 생성
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            filename = f"gmail_backup_{user_email.split('@')[0]}_{timestamp}.json"

            # 메모리 내 파일 객체 생성
            backup_file = io.BytesIO(backup_json.encode('utf-8'))

            return send_file(
                backup_file,
                as_attachment=True,
                download_name=filename,
                mimetype='application/json'
            )

    except Exception as e:
        app_logger.error(f"백업 생성 중 오류: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500
    finally:
        if conn:
            conn.close()
if __name__ == '__main__':
    app_logger.info("Flask 앱을 HTTPS로 시작합니다 (개발용).")
    # debug=True는 개발 중에만 사용하고, 배포 시에는 False로 설정해야 합니다.
    app.run(debug=True, ssl_context=context, host='0.0.0.0', port=5000)