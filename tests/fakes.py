"""Fake Groq pieces shared by the phase tests, so the AI loops can be tested without a live call."""
import json
from types import SimpleNamespace

import httpx
from groq import RateLimitError


def rate_limit_error(retry_after):
    response = httpx.Response(429, headers={"retry-after": retry_after}, request=httpx.Request("POST", "http://x"))
    return RateLimitError("rate limited", response=response, body=None)


class FakeClient:
    """client.chat.completions.create(...) plays back a list of replies or errors (the last one repeats)."""
    def __init__(self, script):
        self.script, self.calls = list(script), 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls += 1
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        return item


def reply(name, **args):
    call = SimpleNamespace(id=f"c{name}", function=SimpleNamespace(name=name, arguments=json.dumps(args)))
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[call]))])
