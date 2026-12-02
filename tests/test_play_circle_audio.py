"""Tests for action/play_circle_audio.py: splitting a circle reply into the takes that are read aloud.
Open WebUI itself is not imported; its modules are replaced by stubs, so nothing here touches a running
instance or a TTS engine."""

import importlib.util
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ACTION_FILE = Path(__file__).resolve().parents[1] / "action" / "play_circle_audio.py"

AVATAR = "/api/v1/models/model/profile/image?id={id}&width=60"


def thinking(name: str, text: str) -> str:
    """A thinking block as pipe 5.0 writes it."""
    return f"\n\n<details>\n<summary>💭 {name}'s Thinking</summary>\n\n{text}\n\n</details>\n\n"


def heading(name: str, model_id: str) -> str:
    return f"![{name}]({AVATAR.format(id=model_id)}) **{name}**:\n"


@pytest.fixture()
def action(monkeypatch):
    def module(name, **attrs):
        mod = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(mod, key, value)
        monkeypatch.setitem(sys.modules, name, mod)

    module("open_webui")
    module("open_webui.env", AIOHTTP_CLIENT_SESSION_SSL=None, ENABLE_FORWARD_USER_INFO_HEADERS=False)
    module("open_webui.models")
    module("open_webui.models.config", Config=object)
    module("open_webui.models.models", Models=object)
    module("open_webui.routers")
    module("open_webui.routers.audio", get_available_voices=None)
    module("open_webui.utils")
    module("open_webui.utils.access_control", has_permission=None)
    module("open_webui.utils.headers", include_user_info_headers=None)
    module("open_webui.utils.session_pool", get_session=None)

    spec = importlib.util.spec_from_file_location("play_circle_audio_under_test", ACTION_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Action()


def test_single_thinking_block_is_not_read(action):
    content = heading("Peter", "peter") + thinking("Peter", "Let me consider.") + "Grace to you.\n\n---\n\n"
    speakers = action._extract_speakers(content)
    assert speakers == [{"name": "Peter", "dialogue": "Grace to you.", "model_id": "peter"}]


def test_every_thinking_block_of_a_tool_turn_is_left_out(action):
    content = (
        heading("test", "test")
        + thinking("test", "First thought.")
        + "Let's get you that quail."
        + thinking("test", "Wrong bird, search again.")
        + "Let me try again."
        + thinking("test", "That one is right.")
        + "There you go.\n\n---\n\n"
    )
    dialogue = action._extract_speakers(content)[0]["dialogue"]
    assert "Thinking" not in dialogue and "thought" not in dialogue and "Wrong bird" not in dialogue
    assert dialogue.split() == "Let's get you that quail. Let me try again. There you go.".split()


def test_text_before_the_first_thinking_block_is_kept(action):
    content = heading("Paul", "paul") + "One moment." + thinking("Paul", "Hmm.") + "Here it is.\n"
    dialogue = action._extract_speakers(content)[0]["dialogue"]
    assert dialogue.split() == ["One", "moment.", "Here", "it", "is."]


def test_block_glued_to_text_as_stored_before_pipe_5_fix(action):
    content = heading("test", "test") + "A quail!<details>\n<summary>💭 test's Thinking</summary>\n\nHm.\n\n</details>\n\nDone.\n"
    dialogue = action._extract_speakers(content)[0]["dialogue"]
    assert dialogue.split() == ["A", "quail!", "Done."]


def test_separator_or_bold_label_inside_reasoning_does_not_end_the_take(action):
    reasoning = "Plan:\n---\n**Key points**:\nbe brief"
    content = heading("Peter", "peter") + thinking("Peter", reasoning) + "The answer.\n\n---\n\n" + heading("Paul", "paul") + "Amen.\n"
    speakers = action._extract_speakers(content)
    assert [(s["name"], s["dialogue"]) for s in speakers] == [("Peter", "The answer."), ("Paul", "Amen.")]


def test_unclosed_thinking_block_is_dropped_to_the_end_of_the_take(action):
    content = heading("Peter", "peter") + "Said this.\n\n<details>\n<summary>💭 Peter's Thinking</summary>\n\nstopped mid-thought"
    assert action._extract_speakers(content)[0]["dialogue"] == "Said this."


def test_details_block_written_by_the_speaker_is_kept(action):
    content = heading("Peter", "peter") + "<details>\n<summary>Sources</summary>\n\nActs 2\n\n</details>\n\nRead it.\n"
    dialogue = action._extract_speakers(content)[0]["dialogue"]
    assert "Acts 2" in dialogue and "Read it." in dialogue


def test_block_in_the_4_0_format_without_a_leading_blank_line(action):
    content = heading("Peter", "peter") + "<details>\n<summary>💭 Peter's Thinking</summary>\n\nHm.\n\n</details>\n\nPeace.\n\n---\n\n"
    assert action._extract_speakers(content)[0]["dialogue"] == "Peace."


def test_heading_without_avatar_and_thinking(action):
    content = "**Peter:**\n" + thinking("Peter", "Hm.") + "Peace.\n\n---\n\n**Paul:**\n" + thinking("Paul", "Well.") + "Amen.\n"
    speakers = action._extract_speakers(content)
    assert [(s["name"], s["dialogue"]) for s in speakers] == [("Peter", "Peace."), ("Paul", "Amen.")]


def test_details_tag_mentioned_inside_reasoning_does_not_end_the_block(action):
    content = heading("Peter", "peter") + thinking("Peter", "HTML has a </details> tag. Secret plan.") + "The answer.\n"
    assert action._extract_speakers(content)[0]["dialogue"] == "The answer."


def test_block_left_open_by_a_failed_speaker_does_not_swallow_the_next_speaker(action):
    content = (
        heading("Peter", "peter")
        + "\n\n<details>\n<summary>💭 Peter's Thinking</summary>\n\nhalf a thought"
        + "❌ **Peter Error**: boom\n\n"
        + heading("Paul", "paul")
        + thinking("Paul", "Paul's private reasoning.")
        + "Amen.\n\n---\n\n"
    )
    speakers = action._extract_speakers(content)
    assert [(s["name"], s["dialogue"]) for s in speakers] == [("Paul", "Amen.")]



# ---- browser side: the generated JavaScript, run in node with stand-ins for the page ----------------

BROWSER_STUBS = """
const log = [];
class Audio {
    constructor() { this.paused = true; this.src = ''; this.currentTime = 0; this.listeners = {}; created.push(this); }
    addEventListener(name, fn) { this.listeners[name] = fn; }
    play() { this.paused = false; log.push('play'); return Promise.resolve(); }
    pause() { this.paused = true; }
    end() { this.paused = true; this.listeners.ended(); }
}
const created = [];
const window = { addEventListener() {} };
const document = { querySelectorAll() { return []; }, contains() { return false; }, getElementById() { return null; } };
const URL = { createObjectURL() { return 'blob:' + Math.random(); }, revokeObjectURL() {} };
class Blob { constructor() {} }
const atob = (s) => Buffer.from(s, 'base64').toString('binary');
console.warn = () => {}; console.error = () => {};
const run = (code) => new Function('window', 'document', 'URL', 'Blob', 'atob', 'Audio', 'console',
    'return (async () => {' + code + '})()')(window, document, URL, Blob, atob, Audio, console);
"""


def run_in_browser_stub(script: str) -> dict:
    """Run a node script that has the stubs above in scope and prints one JSON object."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    done = subprocess.run([node, "-e", BROWSER_STUBS + script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_press_plays_clips_in_order_on_the_queues_own_player_then_goes_idle(action):
    """Open WebUI 0.13.4 removed the id from the chat page's hidden audio element; the stub page has no
    such element at all, so this only passes when the queue owns its player."""
    js = json.dumps
    result = run_in_browser_stub(f"""
    (async () => {{
        const toggled = await run({js(action._toggle_js("r1"))});
        await run({js(action._queue_init_js(idle_icon_url="data:,"))});
        const first = await run({js(action._enqueue_js("r1", "QUJD", "audio/mpeg", 0))});
        const second = await run({js(action._enqueue_js("r1", "QUJD", "audio/mpeg", 0))});
        const q = window.circleAudioQueue;
        const playingAfterFirst = q.isPlaying;
        created[0].end();
        const queuedAfterFirstEnded = q.queue.length;
        created[0].end();
        console.log(JSON.stringify({{toggled, first, second, playingAfterFirst, queuedAfterFirstEnded,
            plays: log.length, players: created.length, playingAtEnd: q.isPlaying}}));
    }})();
    """)
    assert result == {
        "toggled": "started", "first": True, "second": True, "playingAfterFirst": True,
        "queuedAfterFirstEnded": 0, "plays": 2, "players": 1, "playingAtEnd": False,
    }


def test_press_while_playing_stops(action):
    js = json.dumps
    result = run_in_browser_stub(f"""
    (async () => {{
        await run({js(action._toggle_js("r1"))});
        await run({js(action._queue_init_js(idle_icon_url="data:,"))});
        await run({js(action._enqueue_js("r1", "QUJD", "audio/mpeg", 0))});
        const second = await run({js(action._toggle_js("r2"))});
        const refused = await run({js(action._enqueue_js("r1", "QUJD", "audio/mpeg", 0))});
        console.log(JSON.stringify({{second, refused, playing: window.circleAudioQueue.isPlaying}}));
    }})();
    """)
    assert result == {"second": "stopped", "refused": False, "playing": False}


def test_queue_left_without_a_player_by_an_older_version_is_replaced_on_the_next_press(action):
    """A tab where 3.3 ran on Open WebUI 0.13.4+: the queue object exists, its audio is null and two
    items are stuck in it. The press must start a run and play, not report an error."""
    js = json.dumps
    result = run_in_browser_stub(f"""
    (async () => {{
        window.circleAudioQueue = {{ audio: null, queue: ['blob:x', 800], isPlaying: false,
            stop() {{ this.audio.pause(); }} }};
        const toggled = await run({js(action._toggle_js("r1"))});
        await run({js(action._queue_init_js(idle_icon_url="data:,"))});
        const queued = await run({js(action._enqueue_js("r1", "QUJD", "audio/mpeg", 800))});
        console.log(JSON.stringify({{toggled, queued, plays: log.length, players: created.length}}));
    }})();
    """)
    assert result == {"toggled": "started", "queued": True, "plays": 1, "players": 1}
