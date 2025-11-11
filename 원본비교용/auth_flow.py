# src/auth_flow.py
import os
import json
from google_auth_oauthlib.flow import Flow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from .config import SCOPES, CLIENT_SECRET_FILE # Corrected: Relative import for config
import logging

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

def get_google_flow(redirect_uri):
    """Google OAuth 2.0 Flow 객체를 생성합니다."""
    if not os.path.exists(CLIENT_SECRET_FILE):
        logger.critical(f"'{CLIENT_SECRET_FILE}' 파일이 없습니다. Google Cloud Console에서 다운로드하여 프로젝트 루트에 두세요.")
        raise FileNotFoundError(f"'{CLIENT_SECRET_FILE}' 파일이 없습니다.")

    flow = Flow.from_client_secrets_file(
        CLIENT_SECRET_FILE,
        scopes=SCOPES,
        redirect_uri=redirect_uri
    )
    return flow

def refresh_credentials_if_expired(creds_json_str):
    """
    세션에 저장된 자격 증명을 JSON 문자열에서 로드하고, 만료되었으면 갱신합니다.
    갱신된 자격 증명 (JSON 문자열)과 Credentials 객체를 반환합니다.
    """
    try:
        creds = Credentials.from_authorized_user_info(json.loads(creds_json_str))
    except Exception as e:
        logger.error(f"자격 증명 로드 실패: {e}")
        return None, None # 유효하지 않은 JSON이거나 문제 발생 시 재로그인 유도

    if creds and creds.expired and creds.refresh_token:
        logger.debug("Credentials expired, attempting to refresh.")
        try:
            creds.refresh(Request())
            logger.info("Credentials refreshed.")
            return creds.to_json(), creds
        except Exception as e:
            logger.error(f"Credentials refresh failed: {e}")
            return None, None # 갱신 실패 시 재로그인 유도
    elif creds and creds.expired and not creds.refresh_token:
        logger.warning("Credentials expired and no refresh token, forcing re-login.")
        return None, None # 재로그인 필요

    return creds_json_str, creds # 갱신 필요 없으면 원래 값 반환