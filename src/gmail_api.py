# src/gmail_api.py
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import logging

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

def build_gmail_service(credentials):
    """
    제공된 자격 증명을 사용하여 Gmail API 서비스 객체를 빌드합니다.
    """
    return build('gmail', 'v1', credentials=credentials)

def get_gmail_total_count(service):
    """
    Gmail 계정의 총 메일 개수를 가져옵니다.
    """
    try:
        results = service.users().messages().list(userId='me', includeSpamTrash=False, maxResults=1).execute()
        count = results.get('resultSizeEstimate', 0)
        logger.info(f"Gmail Total Count: {count}")
        return count
    except HttpError as api_error:
        logger.error(f"Gmail API에서 메일 개수를 가져오는 중 HttpError 발생: {api_error}")
        raise # Flask 앱에서 flash 메시지를 처리하도록 예외 다시 발생
    except Exception as e:
        logger.error(f"Gmail API에서 메일 개수를 가져오는 중 일반 오류 발생: {e}")
        raise

def fetch_message_detail(service, msg_id):
    """메일 ID로 메일 상세 정보를 가져옵니다."""
    return service.users().messages().get(userId='me', id=msg_id, format='full').execute()