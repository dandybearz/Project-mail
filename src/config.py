import os

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# Google OAuth 설정
CLIENT_SECRET_FILE = os.path.join(BASE_DIR, 'client_id.json')
SCOPES = [
    'https://www.googleapis.com/auth/gmail.readonly',
    'openid',
    'https://www.googleapis.com/auth/userinfo.email'
]

# 데이터베이스 설정
DB_CONFIG = {
    'host': os.environ.get('DB_HOST', '127.0.0.1'),
    'user': os.environ.get('DB_USER', 'root'), 
    'password': os.environ.get('DB_PASSWORD', 'admin'),
    'database': os.environ.get('DB_NAME', 'maildb'),
    'charset': 'utf8mb4'
}

