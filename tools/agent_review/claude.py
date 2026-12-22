"""Ask Claude once: no tools, no retry, no fallback."""

import json
import threading
from pathlib import Path

from tools.agent_review import settings, verdict
from tools.agent_review.web import Trouble
from tools.agent_review.web import ask as request

PROMPT = Path(__file__).with_name("prompt.md")
CUT_OFF = "Claude's answer was cut off"
STOPS = {"max_tokens": CUT_OFF, "refusal": "Claude refused to answer"}


def ask(key: str, change: str) -> str:
    """The text of Claude's answer, or Trouble unless the right model finished it in time."""
    result: list[bytes | Trouble] = []

    def work() -> None:
        try:
            result.append(_request(key, change))
        except Trouble as trouble:
            result.append(trouble)
        except Exception:  # left alone, Python would print it, and it may quote the change
            result.append(Trouble("the request to Claude failed"))

    # A socket's timeout covers one read, so a slow answer could go on for ever. The wait
    # here covers all of it. The thread is a daemon, so it ends with the program.
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(settings.ANSWER_SECONDS)
    if not result:
        raise Trouble("Claude took too long to answer")
    if isinstance(result[0], Trouble):
        raise result[0]
    return _answer(result[0])


def _request(key: str, change: str) -> bytes:
    headers = {"x-api-key": key, "anthropic-version": settings.CLAUDE_VERSION}
    shape = {"type": "json_schema", "schema": verdict.SCHEMA}
    payload = {
        "model": settings.MODEL,
        "max_tokens": settings.MAX_TOKENS,
        "stream": True,
        "system": PROMPT.read_text(encoding="utf-8"),
        "messages": [{"role": "user", "content": change}],
        "output_config": {"effort": settings.EFFORT, "format": shape},
    }
    with request("Claude", "POST", settings.CLAUDE, headers, payload) as response:
        stream = response.read(settings.MOST_STREAM + 1)
    if len(stream) > settings.MOST_STREAM:
        raise Trouble("Claude's answer was too long")
    return stream


def _answer(stream: bytes) -> str:
    lines = stream.decode("utf-8").split("\n")
    events = [json.loads(line.removeprefix("data:")) for line in lines if line.startswith("data:")]
    kinds = [event["type"] for event in events]
    if "error" in kinds:
        raise Trouble("Claude's answer broke off with an error")
    if "message_start" not in kinds or "message_stop" not in kinds:
        raise Trouble(CUT_OFF)
    stop, texts = None, {}
    for kind, event in zip(kinds, events, strict=True):
        if kind == "message_start" and event["message"]["model"] != settings.MODEL:
            raise Trouble("another model answered")
        if kind == "message_delta":
            stop = event["delta"]["stop_reason"]
        if kind == "content_block_start" and event["content_block"]["type"] == "text":
            texts[event["index"]] = event["content_block"]["text"]
        if kind == "content_block_delta" and event["delta"]["type"] == "text_delta":
            texts[event["index"]] += event["delta"]["text"]
    if stop != "end_turn":
        raise Trouble(STOPS.get(stop, "Claude did not finish its answer"))
    if not texts:
        raise Trouble("Claude's answer held no text")
    return texts[max(texts)]
