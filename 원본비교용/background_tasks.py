# src/background_tasks.py
import threading
import queue
import json
import time
import logging

from googleapiclient.errors import HttpError
from google.oauth2.credentials import Credentials

from .db_utils import delete_user_data, save_to_db  # Corrected: Relative imports
from .gmail_api import build_gmail_service, fetch_message_detail  # Corrected: Relative imports
from .data_processor import extract_email_info  # Corrected: Relative imports

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Global dictionaries (to be managed by app.py)
user_progress_queues = {}
stop_flags = {}


def fetch_emails_and_save_db_background(user_id, creds_json_str, max_emails_to_fetch):
    current_user_queue = user_progress_queues.get(user_id)

    try:
        creds = Credentials.from_authorized_user_info(json.loads(creds_json_str))
    except Exception as e:
        if current_user_queue:
            current_user_queue.put(json.dumps({"type": "critical_error", "text": f"자격 증명 로드 실패: {e}"}))
            current_user_queue.put("[DONE]")
        logger.error(f"[{user_id}] 백그라운드 작업 시작 시 자격 증명 로드 실패: {e}")
        return

    if current_user_queue:
        current_user_queue.put(json.dumps({"type": "info", "text": "메일 수집 시작: 초기화 중..."}))

    logger.info(f"--- 메일 수집 시작: {user_id} (최대 {max_emails_to_fetch}건) ---")

    process_start_time = time.time()
    processed_item_times = []

    try:
        if stop_flags.get(user_id) == True:
            if current_user_queue:
                current_user_queue.put(json.dumps({"type": "info", "text": f"[{user_id}] 중지 요청이 감지되어 작업을 시작하지 않습니다."}))
                current_user_queue.put("[DONE]")
            logger.info(f"[{user_id}] 중지 요청 감지, 작업 시작 안 함.")
            return

        if not delete_user_data(user_id):
            if current_user_queue:
                current_user_queue.put(
                    json.dumps({"type": "error", "text": f"[{user_id}] 기존 데이터 삭제에 실패했습니다. 메일 수집 작업을 중단합니다."}))
                current_user_queue.put("[DONE]")
            logger.error(f"[{user_id}] 기존 데이터 삭제에 실패했습니다. 메일 수집 작업을 중단합니다.")
            return

        service = build_gmail_service(creds)

        messages = []
        next_page_token = None
        current_fetched_count = 0

        while current_fetched_count < max_emails_to_fetch and stop_flags.get(user_id) != True:
            try:
                api_fetch_limit = min(max_emails_to_fetch - current_fetched_count, 500)
                if api_fetch_limit <= 0:
                    break

                results = service.users().messages().list(
                    userId='me',
                    pageToken=next_page_token,
                    maxResults=api_fetch_limit,
                ).execute()

                messages_batch = results.get('messages', [])
                if not messages_batch:
                    break

                messages.extend(messages_batch)
                current_fetched_count += len(messages_batch)
                next_page_token = results.get('nextPageToken')

                if current_user_queue:
                    current_user_queue.put(
                        json.dumps({'type': 'info', 'text': f'{current_fetched_count}개의 메일 목록을 가져왔습니다...'}))
                logger.info(f"[{user_id}] {current_fetched_count}개의 메일 목록을 가져왔습니다...")

                if not next_page_token:
                    break

                time.sleep(0.1)

            except HttpError as api_error:
                if api_error.resp.status == 429:
                    if current_user_queue:
                        current_user_queue.put(
                            json.dumps({'type': 'warning', 'text': 'Gmail API 할당량을 초과했습니다. 잠시 후 재시도합니다...'}))
                    logger.warning(f"[{user_id}] Gmail API 할당량 초과. 5초 대기 후 재시도.")
                    time.sleep(5)
                    continue
                else:
                    if current_user_queue:
                        current_user_queue.put(
                            json.dumps({'type': 'error', 'text': f'Gmail API 목록 조회 오류: {api_error}'}))
                    logger.error(f"[{user_id}] Gmail API 목록 조회 오류: {api_error}")
                    raise api_error

        total_messages_to_process = len(messages)
        records = []

        if current_user_queue:
            if total_messages_to_process > 0:
                current_user_queue.put(
                    json.dumps(
                        {"type": "info", "text": f"[{user_id}] 총 {total_messages_to_process}건의 메일 상세 정보 처리 시작..."}))
            else:
                current_user_queue.put(json.dumps({"type": "info", "text": f"[{user_id}] 수집할 메일이 없습니다. (0건)"}))

        logger.info(f"[{user_id}] 총 {total_messages_to_process}건의 메일 상세 정보 처리 시작...")

        if total_messages_to_process == 0:
            if current_user_queue:
                current_user_queue.put(json.dumps(
                    {"type": "progress", "current": 0, "total": 0, "text": "수집할 메일이 없습니다.", "remaining_time": 0}))
                current_user_queue.put(json.dumps({"type": "info", "text": f"--- [{user_id}] 모든 메일 처리 완료. (0건) ---"}))
                current_user_queue.put("[DONE]")
            logger.info(f"--- [{user_id}] 모든 메일 처리 완료. (0건) ---")
            return

        for idx, msg in enumerate(messages, start=1):
            if stop_flags.get(user_id) == True:
                if current_user_queue:
                    current_user_queue.put(json.dumps(
                        {"type": "info", "text": f"[{user_id}] 중지 요청이 감지되어 작업을 중단합니다. (처리된 메일: {idx - 1}건)"}))
                    current_user_queue.put("[STOPPED]")
                    current_user_queue.put("[DONE]")
                logger.info(f"[{user_id}] 중지 요청 감지, 작업 중단. (처리된 메일: {idx - 1}건)")
                break

            item_start_time = time.time()

            try:
                msg_detail = fetch_message_detail(service, msg['id'])
                subject, sender, date_formatted, detail, is_exist_attachment, attachment_count = extract_email_info(
                    msg_detail)

                records.append((
                    user_id,
                    idx,
                    subject,
                    sender,
                    date_formatted,
                    detail,
                    is_exist_attachment,
                    attachment_count
                ))

                item_end_time = time.time()
                processed_item_times.append(item_end_time - item_start_time)

                estimated_remaining_seconds = 0
                if processed_item_times:
                    avg_time_per_item = sum(processed_item_times) / len(processed_item_times)
                    remaining_items = total_messages_to_process - idx
                    estimated_remaining_seconds = remaining_items * avg_time_per_item

                if current_user_queue:
                    progress_data = {
                        "type": "progress",
                        "current": idx,
                        "total": total_messages_to_process,
                        "text": f"메일 {idx}/{total_messages_to_process} 처리 중...",
                        "remaining_time": estimated_remaining_seconds
                    }
                    current_user_queue.put(json.dumps(progress_data))
                logger.info(f"[{user_id}] 메일 {idx}/{total_messages_to_process} 처리 중...")
            except HttpError as api_error:
                if api_error.resp.status == 429:
                    if current_user_queue:
                        current_user_queue.put(json.dumps({'type': 'warning',
                                                           'text': f'개별 메일 조회 중 할당량 초과. 잠시 후 재시도합니다. (현재 {idx}/{total_messages_to_process}건)'}))
                    logger.warning(f"[{user_id}] 개별 메일 조회 중 할당량 초과. 5초 대기 후 재시도.")
                    time.sleep(5)
                    continue
                else:
                    if current_user_queue:
                        current_user_queue.put(json.dumps({'type': 'error',
                                                           'text': f'메일 상세 정보 가져오기 오류 (ID: {msg.get("id", "Unknown")}): {api_error}'}))
                    logger.error(f"[{user_id}] 메일 상세 정보 가져오기 오류 (ID: {msg.get('id', 'Unknown')}): {api_error}")
                    continue
            except Exception as e:
                if current_user_queue:
                    current_user_queue.put(json.dumps({"type": "warning",
                                                       "text": f"메일 ID {msg.get('id', 'Unknown')} 상세 정보 처리 실패: {e}. 이 메일은 건너뜁니다."}))
                logger.warning(f"메일 ID {msg.get('id', 'Unknown')} 상세 정보 처리 실패: {e}. 이 메일은 건너뜁니다.")
                continue

        if stop_flags.get(user_id) != True:
            if not save_to_db(records):
                if current_user_queue:
                    current_user_queue.put(json.dumps({"type": "error", "text": f"[{user_id}] 최종 메일 DB 저장에 실패했습니다."}))
                    current_user_queue.put("[DONE]")
                logger.error(f"[{user_id}] 최종 메일 DB 저장에 실패했습니다.")
                return

            if current_user_queue:
                current_user_queue.put(json.dumps(
                    {"type": "info", "text": f"--- [{user_id}] 모든 메일 처리 완료. 총 {len(records)}건 데이터베이스에 저장됨. ---"}))
                current_user_queue.put("[DONE]")
            logger.info(f"--- [{user_id}] 모든 메일 처리 완료. 총 {len(records)}건 데이터베이스에 저장됨. ---")
        else:
            if current_user_queue:
                current_user_queue.put("[DONE]")
            logger.info(f"[{user_id}] 메일 수집 작업이 사용자 요청으로 중단되었습니다.")


    except Exception as e:
        if current_user_queue:
            current_user_queue.put(json.dumps({"type": "critical_error", "text": f"메일 수집 작업 중 치명적인 오류 발생: {e}"}))
            current_user_queue.put("[DONE]")
        logger.critical(f"메일 수집 작업 중 치명적인 오류 발생: {e}", exc_info=True)
    finally:
        if user_id in stop_flags:
            del stop_flags[user_id]
        logger.info(f"--- 메일 수집 종료: {user_id} ---")