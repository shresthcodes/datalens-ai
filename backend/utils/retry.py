import logging
import os
import re
import time

logger = logging.getLogger("datalens")

# Per-request timeout for Gemini calls, so a stuck call cannot hold a worker forever
GEMINI_TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "30"))
REQUEST_OPTIONS = {"timeout": GEMINI_TIMEOUT_SECONDS}


class QuotaExceededError(Exception):
    """Gemini's daily quota is used up; retrying now cannot help."""

    def __init__(self, retry_after_seconds: int | None = None):
        self.retry_after_seconds = retry_after_seconds
        wait = f" Please try again in about {max(1, round(retry_after_seconds / 60))} minutes." if retry_after_seconds else " Please try again later."
        super().__init__("The AI service has reached its daily usage limit." + wait)


def _daily_quota_retry_after(message: str) -> int | None | bool:
    """Returns retry seconds (or True) if the error is a per-day quota error, else False."""
    if "429" not in message or not re.search(r"per ?day", message, re.IGNORECASE):
        return False
    match = re.search(r"retry_delay\s*\{\s*seconds:\s*(\d+)", message)
    return int(match.group(1)) if match else True


def call_with_retry(fn, label: str, max_retries: int = 4, base_delay: float = 2.0):
    """
    Runs fn(), retrying with exponential backoff on short-term 429 rate limits.
    A daily-quota 429 fails immediately with QuotaExceededError.
    """
    delay = base_delay
    for attempt in range(max_retries):
        try:
            return fn()
        except Exception as e:  # the SDK raises several exception types for quota errors
            message = str(e)
            daily = _daily_quota_retry_after(message)
            if daily is not False:
                logger.warning("Gemini daily quota exceeded during %s", label)
                raise QuotaExceededError(daily if isinstance(daily, int) and daily is not True else None) from e
            if "429" in message and attempt < max_retries - 1:
                logger.warning("Rate limit (429) during %s, retrying in %.0fs (attempt %d/%d)",
                               label, delay, attempt + 1, max_retries)
                time.sleep(delay)
                delay *= 2
            else:
                raise
