# Speaker filters and tools

Applies to `pipe/circle_of_speakers_v5.py` (5.0). `pipe/circle_of_speakers.py` (4.0) calls every
speaker with the bare model call: no filters run for the speaker and its tools are never offered.

## What a speaker gets

Each speaker is an Open WebUI model. In 5.0 a speaker runs with what is set on **its own** model
in Admin Panel → Models, whatever the circle model itself has:

| Set on the speaker model | Effect in a circle |
| --- | --- |
| Filters (attached to the model, or global) | Run on every call to that speaker. Inlet and stream filters change the request and the stream. Outlet filters run for their side effects only: an outlet edit to the text is not applied to the circle reply. |
| Toggle filters in **Default Filters** | Switched on for the speaker. Toggle filters not in that list stay off. |
| Tools | Offered to the speaker; when the speaker calls one, it runs and the speaker continues with the result. |
| Knowledge | Retrieved for the speaker only when its function calling is `legacy`. With the default (`native`) it is not used. |
| Parameters, including the admin-wide defaults | Applied as in a normal chat with that model. |

The ordering model is not a speaker: it stays on the bare call, with no filters and no tools.

## How it works

1. For each speaker the Function calls Open WebUI's full chat route in-process
   (`app.state.CHAT_COMPLETION_HANDLER`), as the chatting user, with the speaker's `meta.toolIds` as
   `tool_ids` and `meta.defaultFilterIds` as `filter_ids`, and without a chat id.
2. The route runs the speaker model's filters and gives the model the specs of its tools.
3. Without a chat id the route does not run tool calls; it streams them back. The Function runs
   them with Open WebUI's own helpers (`get_tools`, `execute_tool_call`, `process_tool_result`),
   adds the results to the speaker's messages and calls the speaker again, until it answers or has
   used `CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS` tool rounds (Open WebUI's own setting).
4. Files and embeds a tool returns are attached to the circle's reply.

## What to expect

- **Filters run once per model call.** A speaker turn in which the speaker calls a tool is two
  calls (more if it calls tools again), so that speaker's filters run that many times.
- **A filter on both the circle model and a speaker runs for both.** A memory filter on a speaker
  adds its own memories to that speaker's request, next to the memory context the circle already
  passes down in the round context ([prompt-layout.md](prompt-layout.md)).
- **Speaker calls carry no chat id**, as before. A filter that keeps per-chat state sees every
  speaker call as a call without a chat.
- **Function calling `legacy`** on a speaker model: Open WebUI picks and runs the tools itself
  before the model call, so the Function has nothing to run.
- **Built-in tools** (web search, code interpreter and the rest) are not offered to speakers; Open
  WebUI only adds them to calls that come from a browser session.
- **MCP servers** attached to a speaker are offered to the model by the route, but the Function
  cannot run their calls; the speaker is told the tool was not found.
- **Tool search** (Admin setting, off by default): with it on, Open WebUI gives the model search
  tools in place of large tool specs; the Function cannot run those calls.
- **Tool permissions** (Admin setting, off by default): the Function applies the approval mode Open
  WebUI resolves for the call. A circle cannot stop and ask, so a tool call that needs approval is
  refused and the speaker is told so.
- **Changing a speaker's tools or Default Filters** takes effect after a valve save or a Function
  toggle, like any other change to the speaker models. Filters attached to the model apply at once.

## Tests

`tests/test_circle_of_speakers_v5.py` covers the speaker call and the tool loop with Open WebUI's
modules replaced by stubs. Run from the repo root:

```sh
python3 -m pytest tests -q
```
