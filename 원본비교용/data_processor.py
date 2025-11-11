# src/data_processor.py
import email.utils
from base64 import urlsafe_b64decode
from bs4 import BeautifulSoup
from datetime import datetime
import logging

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

def parse_email_body(payload):
    """
    이메일 메시지 payload에서 순수 텍스트 본문을 추출합니다.
    text/plain을 우선하고, 없으면 text/html에서 HTML 태그를 제거합니다.
    """
    text_content = ""

    if payload.get('parts'):
        for part in payload['parts']:
            if part.get('mimeType') == 'text/plain' and part.get('body', {}).get('data'):
                try:
                    text_content = urlsafe_b64decode(part['body']['data']).decode('utf-8', errors='ignore')
                    return text_content
                except Exception as e:
                    logger.warning(f"text/plain decoding failed: {e}")
            elif part.get('mimeType') == 'text/html' and part.get('body', {}).get('data'):
                try:
                    html_content = urlsafe_b64decode(part['body']['data']).decode('utf-8', errors='ignore')
                    soup = BeautifulSoup(html_content, 'html.parser')
                    for script_or_style in soup(['script', 'style']):
                        script_or_style.extract()
                    temp_text = soup.get_text(separator='\n', strip=True)
                    if not text_content: # Only use HTML if plain text was not found
                        text_content = temp_text
                except Exception as e:
                    logger.warning(f"text/html decoding/parsing failed: {e}")

        if text_content:
            return text_content

    elif payload.get('body') and payload['body'].get('data'):
        data = payload['body']['data']
        mime_type = payload.get('mimeType')

        if mime_type == 'text/plain':
            try:
                text_content = urlsafe_b64decode(data).decode('utf-8', errors='ignore')
                return text_content
            except Exception as e:
                logger.warning(f"Root text/plain decoding failed: {e}")
        elif mime_type == 'text/html':
            try:
                html_content = urlsafe_b64decode(data).decode('utf-8', errors='ignore')
                soup = BeautifulSoup(html_content, 'html.parser')
                for script_or_style in soup(['script', 'style']):
                    script_or_style.extract()
                text_content = soup.get_text(separator='\n', strip=True)
                return text_content
            except Exception as e:
                logger.warning(f"Root text/html decoding/parsing failed: {e}")

    return text_content

def extract_email_info(msg_detail):
    """메일 상세 정보에서 필요한 헤더와 본문을 추출합니다."""
    headers = msg_detail['payload'].get('headers', [])
    subject = next((h['value'] for h in headers if h['name'] == 'Subject'), '(제목 없음)')
    sender = next((h['value'] for h in headers if h['name'] == 'From'), '(보낸 사람 없음)')
    date_str = next((h['value'] for h in headers if h['name'] == 'Date'), datetime.now().isoformat())

    try:
        date_obj = email.utils.parsedate_to_datetime(date_str)
        date_formatted = date_obj.strftime('%Y-%m-%d %H:%M:%S')
    except Exception:
        date_formatted = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        logger.warning(f"날짜 파싱 실패: '{date_str}' -> 현재 시간으로 대체.")

    attachment_count = 0
    parts_to_check = msg_detail['payload'].get('parts', [])
    if not parts_to_check and msg_detail['payload'].get('body', {}).get('attachmentId'):
        attachment_count = 1
    else:
        for part in parts_to_check:
            if part.get('filename') and part.get('body', {}).get('attachmentId'):
                attachment_count += 1
    is_exist_attachment = 'Yes' if attachment_count > 0 else 'No'

    detail = parse_email_body(msg_detail['payload'])
    return subject, sender, date_formatted, detail, is_exist_attachment, attachment_count