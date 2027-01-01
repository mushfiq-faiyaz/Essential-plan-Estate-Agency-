import os
import threading
import time
import requests
from dotenv import load_dotenv

load_dotenv()

DEFAULT_REPORT_URL = "https://ranfie-chat-assistant-admin-panel.vercel.app/api/reports"
ACTIVE_WINDOW_SECONDS = 300  # 5 minutes
REPORT_INTERVAL_SECONDS = 180  # 3 minutes
REQUEST_TIMEOUT_SECONDS = 5.0
MAX_UNANSWERED_QUEUE = 100
MAX_ERROR_TYPES = 50

_lock = threading.Lock()
_active_sessions: dict[str, float] = {}
_in_flight_chats: int = 0
_messages_answered: int = 0
_leads_collected: int = 0
_unanswered_questions: list[str] = []
_errors: dict[str, int] = {}
_reporter_started: bool = False


def _get_bot_key() -> str:
    return os.getenv("RELAYOPS_BOT_KEY", "").strip()


def _get_report_url() -> str:
    return os.getenv("RELAYOPS_REPORT_URL", "").strip() or DEFAULT_REPORT_URL


def record_chat_start(session_key: str) -> None:
    """Mark a chat session as active and increment in-flight chat count."""
    global _in_flight_chats
    now = time.time()
    with _lock:
        if session_key:
            _active_sessions[session_key] = now
        _in_flight_chats += 1


def record_chat_end(session_key: str) -> None:
    """Update last activity timestamp and decrement in-flight chat count."""
    global _in_flight_chats
    now = time.time()
    with _lock:
        if session_key:
            _active_sessions[session_key] = now
        if _in_flight_chats > 0:
            _in_flight_chats -= 1


def record_message_answered() -> None:
    """Increment the count of answered messages."""
    global _messages_answered
    with _lock:
        _messages_answered += 1


def record_unanswered_question(question: str) -> None:
    """Record a question the chatbot could not answer."""
    q = (question or "").strip()
    if not q:
        return
    q = q[:300]
    with _lock:
        if len(_unanswered_questions) < MAX_UNANSWERED_QUEUE:
            _unanswered_questions.append(q)


def record_error(message: str) -> None:
    """Record an error message and increment its occurrence count."""
    msg = (message or "").strip()
    if not msg:
        return
    msg = msg[:200]
    with _lock:
        if msg in _errors:
            _errors[msg] += 1
        elif len(_errors) < MAX_ERROR_TYPES:
            _errors[msg] = 1


def _snapshot_payload() -> tuple[dict, int, int, dict[str, int]]:
    """Build the report payload without clearing counters yet."""
    now = time.time()
    with _lock:
        # Prune expired active sessions
        stale = [k for k, ts in _active_sessions.items() if now - ts > ACTIVE_WINDOW_SECONDS]
        for k in stale:
            del _active_sessions[k]

        active_chats = max(len(_active_sessions), _in_flight_chats)
        msg_count = _messages_answered
        leads_count = _leads_collected
        unanswered_list = list(_unanswered_questions)
        errors_dict = dict(_errors)

    payload = {
        "activeChats": active_chats,
        "messagesAnswered": msg_count,
        "leadsCollected": leads_count,
        "unansweredQuestions": unanswered_list,
        "errors": [{"message": m, "count": c} for m, c in errors_dict.items()],
    }
    return payload, msg_count, len(unanswered_list), errors_dict


def _commit_sent(msg_count: int, unanswered_count: int, errors_dict: dict[str, int]) -> None:
    """Subtract successfully reported counts from the pending buffers."""
    global _messages_answered, _unanswered_questions
    with _lock:
        _messages_answered = max(0, _messages_answered - msg_count)
        if unanswered_count > 0:
            _unanswered_questions = _unanswered_questions[unanswered_count:]
        for msg, cnt in errors_dict.items():
            if msg in _errors:
                remaining = _errors[msg] - cnt
                if remaining <= 0:
                    del _errors[msg]
                else:
                    _errors[msg] = remaining


def send_report_once() -> bool:
    """Send a single telemetry report to RelayOps. Never raises."""
    bot_key = _get_bot_key()
    if not bot_key:
        return False

    payload, msg_count, unanswered_count, errors_dict = _snapshot_payload()
    url = _get_report_url()

    try:
        resp = requests.post(
            url,
            json=payload,
            headers={
                "Content-Type": "application/json",
                "X-Bot-Key": bot_key,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        if 200 <= resp.status_code < 300:
            _commit_sent(msg_count, unanswered_count, errors_dict)
            return True
        print(f"⚠️ RelayOps report returned status {resp.status_code}")
        return False
    except Exception as e:
        print(f"⚠️ RelayOps report failed (bot unaffected): {e}")
        return False


def _reporter_loop(interval_seconds: int) -> None:
    # Short initial delay so startup finishes cleanly before first check-in
    time.sleep(10)
    while True:
        try:
            send_report_once()
        except Exception:
            pass
        time.sleep(interval_seconds)


def start_reporter(interval_seconds: int = REPORT_INTERVAL_SECONDS) -> None:
    """Start the background RelayOps reporting thread (idempotent)."""
    global _reporter_started
    with _lock:
        if _reporter_started:
            return
        _reporter_started = True

    thread = threading.Thread(
        target=_reporter_loop,
        args=(interval_seconds,),
        daemon=True,
        name="RelayOpsReporter",
    )
    thread.start()
