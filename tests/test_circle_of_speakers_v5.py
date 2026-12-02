"""Tests for pipe/circle_of_speakers_v5.py: the speaker call through Open WebUI's full chat route and
the tool-call loop. Open WebUI itself is not imported; its modules are replaced by stubs, so nothing
here touches a running instance."""

import asyncio
import importlib.util
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse

PIPE_FILE = Path(__file__).resolve().parents[1] / "pipe" / "circle_of_speakers_v5.py"


class ToolApprovalRequired(Exception):
    """Stand-in for open_webui.utils.tool_permissions.ToolApprovalRequired."""


class Recorder:
    """Stand-ins for the Open WebUI helpers the pipe calls; each records its calls."""

    def __init__(self):
        self.get_tools_calls = []
        self.executed = []
        self.tool_result = "sunny, 21 C"
        self.files = []
        self.embeds = []
        self.bare_calls = []

    async def get_tools(self, request, tool_ids, user, extra_params):
        self.get_tools_calls.append((list(tool_ids), extra_params))
        return {"get_weather": {"callable": None, "spec": {"name": "get_weather"}}}

    async def execute_tool_call(self, form_data, metadata, event_caller, tool_call, history=None):
        self.executed.append({"tool_call": dict(tool_call), "metadata": metadata, "messages": form_data["messages"]})
        if history is not None:
            history.append(tool_call)
        tool_call["status"] = "completed"
        return json.loads(tool_call["arguments"]), self.tool_result, metadata["tools"].get(tool_call["name"]), ""

    async def process_tool_result(self, request, name, result, tool_type, metadata=None, user=None):
        if isinstance(result, dict):
            result = json.dumps(result)
        return result, list(self.files), list(self.embeds)

    async def store_tool_result_image(self, request, image_url, metadata, user):
        return f"stored:{image_url}"

    async def get_system_oauth_token(self, request, user):
        return None

    async def generate_chat_completion(self, request, payload, user):
        self.bare_calls.append(payload)
        return {"choices": [{"message": {"content": "Peter, Paul"}}]}


@pytest.fixture()
def env(monkeypatch):
    """Load the pipe module against stubbed open_webui modules. Returns (module, recorder)."""
    recorder = Recorder()

    def module(name, **attrs):
        mod = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(mod, key, value)
        monkeypatch.setitem(sys.modules, name, mod)
        return mod

    module("open_webui")
    module("open_webui.env", CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS=1024)
    module("open_webui.models")
    module("open_webui.models.models", Models=SimpleNamespace())
    module("open_webui.models.users", Users=SimpleNamespace())
    module("open_webui.utils")
    module("open_webui.utils.chat", generate_chat_completion=recorder.generate_chat_completion)
    module(
        "open_webui.utils.middleware",
        execute_tool_call=recorder.execute_tool_call,
        process_tool_result=recorder.process_tool_result,
        store_tool_result_image=recorder.store_tool_result_image,
    )
    module("open_webui.utils.oauth", get_system_oauth_token=recorder.get_system_oauth_token)
    module("open_webui.utils.tool_permissions", ToolApprovalRequired=ToolApprovalRequired)
    module("open_webui.utils.tools", get_tools=recorder.get_tools)

    spec = importlib.util.spec_from_file_location("circle_of_speakers_v5_under_test", PIPE_FILE)
    pipe_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pipe_module)
    return pipe_module, recorder


def sse(*chunks):
    """A streaming chat-completions response made of the given chunk dicts, then [DONE]."""

    async def body():
        for chunk in chunks:
            yield f"data: {json.dumps(chunk)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(body(), media_type="text/event-stream")


def content_chunk(text):
    return {"choices": [{"delta": {"content": text}}]}


def tool_call_chunks(call_id="call_abc", name="get_weather", arguments='{"city": "Richland"}'):
    half = len(arguments) // 2
    return [
        {"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": call_id, "type": "function", "function": {"name": name, "arguments": arguments[:half]}}
        ]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": arguments[half:]}}]}}]},
    ]


class Route:
    """Stand-in for app.state.CHAT_COMPLETION_HANDLER: records each payload as received and answers
    with the next scripted response."""

    def __init__(self, *responses, tool_approval_mode="full"):
        self.responses = list(responses)
        self.payloads = []
        self.tool_approval_mode = tool_approval_mode

    async def __call__(self, request, form_data, user=None):
        self.payloads.append(json.loads(json.dumps(form_data)))
        # The real route leaves the metadata it built on request.state.
        request.state.metadata = {"params": {"tool_approval_mode": self.tool_approval_mode}}
        # The real route edits the messages it is given.
        form_data["messages"][0]["content"] = "EDITED BY ROUTE"
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def make_request(route):
    app = SimpleNamespace(state=SimpleNamespace(CHAT_COMPLETION_HANDLER=route, MODELS={"peter": {"id": "peter"}}))
    return Request({"type": "http", "app": app, "headers": [], "state": {"token": "t", "metadata": {"chat_id": "outer"}}})


USER = SimpleNamespace(id="user-1", role="admin", model_dump=lambda: {"id": "user-1"})
MESSAGES = [{"role": "system", "content": "You are Peter."}, {"role": "user", "content": "Weather?"}]
OUTER_METADATA = {"chat_id": "chat-1", "message_id": "msg-1", "session_id": "sess-1"}


def run_speaker(pipe, route, emitter=None, **kwargs):
    async def collect():
        events = []
        async for ev in pipe._query_speaker_streaming(
            "peter", MESSAGES, request=make_request(route), user=USER,
            event_emitter=emitter, metadata=OUTER_METADATA, **kwargs,
        ):
            events.append(ev)
        return events

    return asyncio.run(collect())


def test_tool_call_fragments_accumulate(env):
    pipe_module, _ = env
    pipe = pipe_module.Pipe()
    st = pipe._new_stream_state()
    emitted = []
    for chunk in tool_call_chunks():
        events, done = pipe._sse_data_events(json.dumps(chunk), st)
        emitted += events
        assert done is False
    assert emitted == []
    assert st["tool_calls"] == {0: {"id": "call_abc", "name": "get_weather", "arguments": '{"city": "Richland"}'}}


def test_speaker_without_tool_call_is_one_route_call(env):
    pipe_module, recorder = env
    route = Route(sse(content_chunk("Peace "), content_chunk("be with you."), {"choices": [], "usage": {
        "prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14}}))
    events = run_speaker(pipe_module.Pipe(), route, tool_ids=["weather"], filter_ids=["toggle_filter"])

    assert [e for e in events if not e.startswith("__")] == ["Peace ", "be with you."]
    assert events[-1] == '__USAGE_DATA__:{"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14}'
    assert len(route.payloads) == 1
    payload = route.payloads[0]
    assert payload["tool_ids"] == ["weather"] and payload["filter_ids"] == ["toggle_filter"]
    assert payload["model"] == "peter" and payload["messages"] == MESSAGES
    assert "chat_id" not in payload and "metadata" not in payload and "session_id" not in payload
    assert recorder.get_tools_calls == [] and recorder.executed == []


def test_speaker_without_tools_or_filters_sends_neither_key(env):
    pipe_module, _ = env
    route = Route(sse(content_chunk("Hello.")))
    run_speaker(pipe_module.Pipe(), route)
    assert "tool_ids" not in route.payloads[0] and "filter_ids" not in route.payloads[0]


def test_tool_call_is_run_and_speaker_called_again_with_result(env):
    pipe_module, recorder = env
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    route = Route(
        sse(*tool_call_chunks(), {"choices": [], "usage": usage}),
        sse(content_chunk("It is sunny."), {"choices": [], "usage": usage}),
    )
    events = run_speaker(pipe_module.Pipe(), route, tool_ids=["weather"])

    assert [e for e in events if not e.startswith("__")] == ["It is sunny."]
    assert events[-1] == '__USAGE_DATA__:{"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}'

    # Tools are loaded once, with the speaker's own ids, and act in the circle's chat and message.
    assert len(recorder.get_tools_calls) == 1
    tool_ids, extra_params = recorder.get_tools_calls[0]
    assert tool_ids == ["weather"]
    assert extra_params["__chat_id__"] == "chat-1" and extra_params["__message_id__"] == "msg-1"
    assert extra_params["__model__"] == {"id": "peter"}

    assert len(recorder.executed) == 1
    executed = recorder.executed[0]["tool_call"]
    assert executed["name"] == "get_weather" and json.loads(executed["arguments"]) == {"city": "Richland"}
    assert executed["call_id"] == "call_abc"

    # Second call: same unedited history, then the assistant's tool call and the tool's result.
    assert len(route.payloads) == 2
    second = route.payloads[1]
    assert second["tool_ids"] == ["weather"]
    assert second["messages"][:2] == MESSAGES
    assert second["messages"][2] == {
        "role": "assistant", "content": "",
        "tool_calls": [{"id": "call_abc", "type": "function",
                        "function": {"name": "get_weather", "arguments": '{"city": "Richland"}'}}],
    }
    assert second["messages"][3] == {"role": "tool", "tool_call_id": "call_abc", "content": "sunny, 21 C"}
    # The caller's list is not changed by the turn.
    assert MESSAGES == [{"role": "system", "content": "You are Peter."}, {"role": "user", "content": "Weather?"}]


def test_text_before_a_tool_call_is_kept_in_the_assistant_turn(env):
    pipe_module, _ = env
    route = Route(sse(content_chunk("Let me check. "), *tool_call_chunks()), sse(content_chunk("Sunny.")))
    events = run_speaker(pipe_module.Pipe(), route, tool_ids=["weather"])
    assert events == ["Let me check. ", "Sunny."]
    assert route.payloads[1]["messages"][2]["content"] == "Let me check. "


def test_tool_call_without_id_gets_one(env):
    pipe_module, _ = env
    route = Route(sse(*tool_call_chunks(call_id="")), sse(content_chunk("Sunny.")))
    run_speaker(pipe_module.Pipe(), route, tool_ids=["weather"])
    messages = route.payloads[1]["messages"]
    assert messages[2]["tool_calls"][0]["id"] == "call_0_0"
    assert messages[3]["tool_call_id"] == "call_0_0"


def test_tool_files_and_embeds_go_to_the_circle_reply(env):
    pipe_module, recorder = env
    recorder.files = [{"type": "image", "url": "data:image/png;base64,AAAA"}]
    recorder.embeds = ["<p>map</p>"]
    emitted = []

    async def emitter(event):
        emitted.append(event)

    route = Route(sse(*tool_call_chunks()), sse(content_chunk("Done.")))
    run_speaker(pipe_module.Pipe(), route, emitter=emitter, tool_ids=["weather"])
    assert emitted == [
        {"type": "files", "data": {"files": [{"type": "image", "url": "stored:data:image/png;base64,AAAA"}]}},
        {"type": "embeds", "data": {"embeds": ["<p>map</p>"]}},
    ]


def test_tool_error_is_returned_to_the_model(env):
    pipe_module, recorder = env

    async def failing(form_data, metadata, event_caller, tool_call, history=None):
        raise RuntimeError("tool module failed to load")

    pipe_module.execute_tool_call = failing
    route = Route(sse(*tool_call_chunks()), sse(content_chunk("I could not check.")))
    events = run_speaker(pipe_module.Pipe(), route, tool_ids=["weather"])
    assert events == ["I could not check."]
    assert json.loads(route.payloads[1]["messages"][3]["content"]) == {"error": "tool module failed to load"}


def test_route_error_is_shown_not_raised(env):
    pipe_module, _ = env
    route = Route(HTTPException(status_code=400, detail="Model not found"))
    events = run_speaker(pipe_module.Pipe(), route)
    assert events == ["❌ Error: Could not run OpenWebUI model peter - Model not found"]


def test_endless_tool_calls_stop_at_the_tool_round_limit(env):
    pipe_module, recorder = env
    pipe_module.CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS = 2
    route = Route(*[sse(*tool_call_chunks()) for _ in range(4)])
    events = run_speaker(pipe_module.Pipe(), route, tool_ids=["weather"])
    # Two tool rounds run; the third request for tools is refused.
    assert len(recorder.executed) == 2 and len(route.payloads) == 3
    assert events == ["❌ peter was still calling tools after 2 tool rounds; stopped."]


def test_no_tool_round_limit_when_open_webui_has_none(env):
    pipe_module, recorder = env
    pipe_module.CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS = None   # Open WebUI's value for -1
    route = Route(*[sse(*tool_call_chunks()) for _ in range(5)], sse(content_chunk("Sunny.")))
    events = run_speaker(pipe_module.Pipe(), route, tool_ids=["weather"])
    assert events == ["Sunny."] and len(recorder.executed) == 5


def test_tool_calls_run_under_the_approval_mode_the_route_resolved(env):
    pipe_module, recorder = env
    route = Route(sse(*tool_call_chunks()), sse(content_chunk("Sunny.")), tool_approval_mode="ask")
    run_speaker(pipe_module.Pipe(), route, tool_ids=["weather"])
    metadata = recorder.executed[0]["metadata"]
    assert metadata["params"]["tool_approval_mode"] == "ask"
    assert metadata["chat_id"] == "chat-1" and metadata["message_id"] == "msg-1"
    assert "get_weather" in metadata["tools"]


def test_tool_call_that_needs_approval_is_refused(env):
    pipe_module, _ = env

    async def needs_approval(form_data, metadata, event_caller, tool_call, history=None):
        raise ToolApprovalRequired

    pipe_module.execute_tool_call = needs_approval
    route = Route(sse(*tool_call_chunks()), sse(content_chunk("I may not.")), tool_approval_mode="ask")
    events = run_speaker(pipe_module.Pipe(), route, tool_ids=["weather"])
    assert events == ["I may not."]
    assert route.payloads[1]["messages"][3]["content"] == "Error: tool call was not approved."


def test_tool_call_id_reused_in_a_later_round_is_replaced(env):
    pipe_module, _ = env
    route = Route(sse(*tool_call_chunks(call_id="call_1")), sse(*tool_call_chunks(call_id="call_1")),
                  sse(content_chunk("Sunny.")))
    run_speaker(pipe_module.Pipe(), route, tool_ids=["weather"])
    messages = route.payloads[2]["messages"]
    assert [m["tool_call_id"] for m in messages if m["role"] == "tool"] == ["call_1", "call_1_0"]


def test_streamed_fragment_without_index_is_ignored(env):
    pipe_module, _ = env
    pipe = pipe_module.Pipe()
    st = pipe._new_stream_state()
    chunk = {"choices": [{"delta": {"tool_calls": [{"id": "x", "function": {"name": "f", "arguments": "{}"}}]}}]}
    pipe._sse_data_events(json.dumps(chunk), st)
    assert st["tool_calls"] == {}


def test_non_streaming_answer_with_tool_call(env):
    pipe_module, recorder = env
    route = Route(
        {"choices": [{"message": {"content": "", "tool_calls": [
            {"id": "call_x", "type": "function", "function": {"name": "get_weather", "arguments": "{}"}}
        ]}}]},
        {"choices": [{"message": {"content": "Sunny."}}]},
    )
    events = run_speaker(pipe_module.Pipe(), route, tool_ids=["weather"])
    assert events == ["Sunny."]
    assert recorder.executed[0]["tool_call"]["call_id"] == "call_x"


def test_model_meta_id_lookup(env):
    pipe_module, _ = env
    pipe = pipe_module.Pipe()
    pipe.available_models = [
        {"id": "peter", "name": "Peter", "meta": {"toolIds": ["weather"], "defaultFilterIds": None}},
        {"id": "broken", "name": "Broken"},
    ]
    assert pipe._get_model_meta_ids("peter", "toolIds") == ["weather"]
    assert pipe._get_model_meta_ids("Peter", "defaultFilterIds") == []
    with pytest.raises(ValueError):
        pipe._get_model_meta_ids("broken", "toolIds")
    with pytest.raises(ValueError):
        pipe._get_model_meta_ids("nobody", "toolIds")


def test_ordering_model_stays_on_the_bare_call(env):
    pipe_module, recorder = env
    route = Route()

    async def collect():
        return [ev async for ev in pipe_module.Pipe()._query_openwebui_model_streaming(
            "orderer", MESSAGES, request=make_request(route), user=USER)]

    assert asyncio.run(collect()) == ["Peter, Paul"]
    assert route.payloads == []
    assert recorder.bare_calls[0]["metadata"] == {} and "tool_ids" not in recorder.bare_calls[0]


def test_thinking_block_opens_on_its_own_line(env):
    pipe_module, _ = env
    pipe = pipe_module.Pipe()
    opening = pipe._thinking_block_open("Peter")
    # After text such as "Let me check." the block must still start a line, or Open WebUI shows the tags as text.
    assert opening.startswith("\n\n<details>\n")
    assert "<summary>💭 Peter's Thinking</summary>" in opening
    assert ("Let me check." + opening).splitlines()[2] == "<details>"
    assert pipe.THINKING_BLOCK_CLOSE == "\n\n</details>\n\n"
