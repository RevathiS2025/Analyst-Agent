"""Task 3.1: Groq client that waits and retries when the free tier says "slow down"."""
import re
import time

from groq import APIError, Groq, RateLimitError

MAX_RETRIES = 3
JITTER_SECONDS = 1.0
DEFAULT_WAIT_SECONDS = 10.0  # used only when Groq does not say how long to wait


class AiError(Exception):
    """The AI service failed. The report still goes out, marked 'Analysis incomplete'."""


def make_client(cfg):
    return Groq(api_key=cfg.groq_api_key)


def wait_seconds(error):
    """How long Groq asked us to wait: the retry-after header, else the 'try again in 7.66s' text."""
    response = getattr(error, "response", None)
    header = response.headers.get("retry-after") if response is not None else None
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    text = str(error)
    ms = re.search(r"try again in ([\d.]+)ms", text)
    if ms:
        return float(ms.group(1)) / 1000
    m = re.search(r"try again in (?:(\d+)m(?!s))?(?:([\d.]+)s)?", text)
    if m and (m.group(1) or m.group(2)):
        return int(m.group(1) or 0) * 60 + float(m.group(2) or 0)
    return DEFAULT_WAIT_SECONDS


def chat(client, sleep=time.sleep, **kwargs):
    """client.chat.completions.create(**kwargs), retrying up to 3 times on a rate limit."""
    for attempt in range(MAX_RETRIES + 1):
        try:
            return client.chat.completions.create(**kwargs)
        except RateLimitError as e:
            if attempt == MAX_RETRIES:
                raise AiError(f"Groq is still rate limiting after {MAX_RETRIES} retries.") from None
            wait = wait_seconds(e) + JITTER_SECONDS
            print(f"  Groq asked us to wait. Sleeping {wait:.1f}s (retry {attempt + 1} of {MAX_RETRIES}).")
            sleep(wait)
        except APIError as e:
            raise AiError(f"Groq request failed: {e}") from None
