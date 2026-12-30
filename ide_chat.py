"""Local chat subset for editor clients. No model downloads or tool execution."""
import json
import os
import re
import time
from pathlib import Path
from uuid import uuid4

from resilient_pool import EmptyCompletion
from routing import preference
from usage import metered_dispatch, token_count


PRIVATE_DIR = Path(os.getenv("IDE_STATE_DIR") or Path(__file__).parent / ".runs" / "ide")
MAX_BODY = 512 * 1024
MAX_OUTPUT = 4096
ROLES = ("system", "developer", "user", "assistant", "tool")


class NoAnswer(RuntimeError):
    pass


def require(condition):
    if not condition:
        raise ValueError("Invalid local chat request")


def history(messages):
    require(isinstance(messages, list) and 1 <= len(messages) <= 256)
    result = []
    for row in messages:
        require(isinstance(row, dict) and row.get("role") in ROLES)
        role, text = row["role"], row.get("content")
        if isinstance(text, list):
            require(all(isinstance(x, dict) and x.get("type") == "text"
                        and isinstance(x.get("text"), str) for x in text))
            text = "\n".join(x["text"] for x in text)
        item = {"role": role, "content": text}
        if role == "assistant" and row.get("tool_calls"):
            require(text is None or isinstance(text, str))
            item["tool_calls"] = tool_calls(row["tool_calls"])
        else:
            require(isinstance(text, str) and text.strip())
        if role == "tool":
            require(isinstance(row.get("tool_call_id"), str) and row["tool_call_id"])
            item["tool_call_id"] = row["tool_call_id"]
        result.append(item)
    return result


def function_name(item):
    require(isinstance(item, dict) and item.get("type") == "function")
    function = item.get("function")
    require(isinstance(function, dict) and isinstance(function.get("name"), str)
            and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", function["name"]))
    return function["name"]


def tool_calls(items):
    require(isinstance(items, list) and 1 <= len(items) <= 64)
    calls = []
    seen = set()
    for item in items:
        name = function_name(item)
        ident = item.get("id")
        require(isinstance(ident, str) and ident and ident not in seen)
        seen.add(ident)
        arguments = item["function"].get("arguments")
        require(isinstance(arguments, str) and isinstance(json.loads(arguments), dict))
        calls.append(dict(type="function", id=ident, function=dict(name=name, arguments=arguments)))
    return calls


class Chat:
    def __init__(self, request, endpoints):
        require(isinstance(request, dict))
        self.model = request.get("model", "auto")
        require(isinstance(self.model, str) and (self.model == "auto" or self.model in endpoints))
        self.messages = history(request.get("messages"))
        self.limit = request.get("max_completion_tokens", request.get("max_tokens", 512))
        require(type(self.limit) is int and 1 <= self.limit <= MAX_OUTPUT)
        require(request.get("n", 1) == 1)
        self.stream = request.get("stream", False)
        require(type(self.stream) is bool)
        stream_options = request.get("stream_options") or {}
        require(isinstance(stream_options, dict))
        self.include_usage = stream_options.get("include_usage") is True
        self.options = {}
        for key, upper in (("temperature", 2), ("top_p", 1)):
            if key in request:
                require(type(request[key]) in (int, float) and 0 <= request[key] <= upper)
                self.options[key] = request[key]
        if request.get("stop"):
            stop = request["stop"]
            require(isinstance(stop, str) or (isinstance(stop, list)
                    and all(isinstance(s, str) for s in stop)))
            self.options["stop"] = stop
        if request.get("response_format") is not None:
            require(request["response_format"] in ({"type": "json_object"}, {"type": "text"}))
            self.options["response_format"] = request["response_format"]
        self.names = set()
        self.required = False
        if request.get("tools"):
            tools = request["tools"]
            require(isinstance(tools, list) and len(tools) <= 128)
            self.names = {function_name(t) for t in tools}
            require(len(self.names) == len(tools))
            choice = request.get("tool_choice", "auto")
            if choice == "none":
                self.names.clear()
            elif choice == "required":
                self.required = True
            elif choice != "auto":
                name = function_name(choice)
                require(name in self.names)
                self.names, self.required = {name}, True
            self.options.update(tools=tools, tool_choice=choice)
            if "parallel_tool_calls" in request:
                require(type(request["parallel_tool_calls"]) is bool)
                self.options["parallel_tool_calls"] = request["parallel_tool_calls"]
        else:
            require(request.get("tool_choice") in (None, "none"))
        self.prompt = next((msg["content"] for msg in reversed(self.messages) if msg["role"] == "user"), "")
        self.preferred = preference(self.prompt) if self.model == "auto" else self.model

    def parse(self, data):
        choice = data["choices"][0]
        msg = choice["message"]
        text = msg.get("content")
        require(text is None or isinstance(text, str))
        if text and "</think>" in text:
            text = text.rsplit("</think>", 1)[1].lstrip()
        output = {"role": "assistant", "content": text}
        finish = choice.get("finish_reason") or "stop"
        if msg.get("tool_calls"):
            calls = tool_calls(msg["tool_calls"])
            require(all(function_name(item) in self.names for item in calls))
            output["tool_calls"] = calls
            finish = "tool_calls"
        elif not (text or "").strip() or self.required:
            raise EmptyCompletion("Empty completion or missing required tool call")
        elif finish not in ("stop", "length"):
            raise ValueError("Unsupported completion")
        usage = data.get("usage") or {}
        counts = {key: token_count(usage.get(key)) for key in ("prompt_tokens", "completion_tokens")}
        if None not in counts.values():
            counts["total_tokens"] = sum(counts.values())
        else:
            counts = None
        return dict(message=output, finish=finish, usage=counts)


def infer(chat, endpoints, folder):
    result = {}

    def save(key, answer, role):
        result.update(answer, worker=role)

    tasks = {"chat": (chat.preferred, chat.prompt, chat.limit)}
    missing = metered_dispatch(tasks, endpoints, save, folder, messages=chat.messages, chat=chat,
                               interactive=True, verbose=False)
    if missing:
        raise NoAnswer("No local worker produced a usable answer")
    return result


def envelope(chat, result):
    common = dict(id="chatcmpl-" + uuid4().hex, created=int(time.time()), model=chat.model)
    message = result["message"]
    if not chat.stream:
        choice = dict(index=0, message=message, finish_reason=result["finish"])
        response = dict(common, object="chat.completion", choices=[choice])
        if result["usage"]:
            response["usage"] = result["usage"]
        return "application/json", json.dumps(response).encode()

    # Buffer the complete response so a failed worker cannot leak a partial answer.
    chunks = []

    def emit(choices, usage=None):
        data = dict(common, object="chat.completion.chunk", choices=choices)
        if chat.include_usage:
            data["usage"] = usage
        chunks.append("data: " + json.dumps(data) + "\n\n")

    def delta(part, reason=None):
        emit([dict(index=0, delta=part, finish_reason=reason)])

    delta({"role": "assistant"})
    if message["content"]:
        delta({"content": message["content"]})
    if "tool_calls" in message:
        delta({"tool_calls": [dict(call, index=i) for i, call in enumerate(message["tool_calls"])]})
    delta({}, result["finish"])
    if chat.include_usage and result["usage"]:
        emit([], result["usage"])
    chunks.append("data: [DONE]\n\n")
    return "text/event-stream", "".join(chunks).encode()
