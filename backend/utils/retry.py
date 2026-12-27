import logging
import time

logger = logging.getLogger("datalens")


def call_with_retry(fn, label: str, max_retries: int = 5, base_delay: float = 2.0):
    """Runs fn(), retrying with exponential backoff when Gemini returns a 429 rate-limit error."""
    delay = base_delay
    for attempt in range(max_retries):
        try:
            return fn()
        except Exception as e:  # the SDK raises several exception types for quota errors
            if "429" in str(e) and attempt < max_retries - 1:
                logger.warning("Rate limit (429) during %s, retrying in %.0fs (attempt %d/%d)",
                               label, delay, attempt + 1, max_retries)
                time.sleep(delay)
                delay *= 2
            else:
                raise
