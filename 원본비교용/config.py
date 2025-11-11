# your_project_root/src/config.py

import os

# 이 파일이 있는 디렉토리(src)의 절대 경로를 기준으로 프로젝트 루트 디렉토리를 계산합니다.
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# Google OAuth 설정
CLIENT_SECRET_FILE = os.path.join(BASE_DIR, 'client_id.json')
SCOPES = [
    'https://www.googleapis.com/auth/gmail.readonly',
    'openid',
    'https://www.googleapis.com/auth/userinfo.email'
]

# SSL 인증서 경로 (certs 폴더 이름이나 위치가 다르면 조정하세요)
CERT_PEM_PATH = os.path.join(BASE_DIR, 'certs', 'cert.pem')
KEY_PEM_PATH = os.path.join(BASE_DIR, 'certs', 'key.pem')

# 데이터베이스 설정 (!!! 실제 MySQL 사용자 이름, 비밀번호, 데이터베이스 이름으로 변경하세요 !!!)
DB_CONFIG = {
    'host': os.environ.get('DB_HOST', '10.50.131.18'),
    'user': os.environ.get('DB_USER', 'root'), # 예시 값. 실제 값으로 변경
    'password': os.environ.get('DB_PASSWORD', 'admin'), # 예시 값. 실제 값으로 변경
    'database': os.environ.get('DB_NAME', 'maildb'), # 예시 값. 실제 값으로 변경
    'charset': 'utf8mb4'
}

# 템플릿 및 정적 파일 폴더 경로
TEMPLATES_FOLDER_PATH = os.path.join(BASE_DIR, 'templates')
STATIC_FOLDER_PATH = os.path.join(BASE_DIR, 'static')