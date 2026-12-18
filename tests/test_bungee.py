from bungee.actions import parse_action_line, parse_plan
from bungee.capture import ScreenState, UIElement
from bungee.cli import try_handle_meta_command
from bungee.config import Config
from bungee.instant import match_instant_command
from bungee.safety import assess_risk


def test_parse_action_lines():
    a1 = parse_action_line("click #3")
    assert a1 is not None and a1.kind == "click" and a1.args == {"element": 3, "button": "left"}

    a2 = parse_action_line("click 420 180 right")
    assert a2 is not None and a2.kind == "click" and a2.args == {"x": 420, "y": 180, "button": "right"}

    a3 = parse_action_line('type #2 "hello world"')
    assert a3 is not None and a3.kind == "type" and a3.args == {"element": 2, "text": "hello world"}

    a4 = parse_action_line("scroll down 8")
    assert a4 is not None and a4.kind == "scroll" and a4.args == {"direction": "down", "amount": 8}

    plan = parse_plan('```text\n- open "notepad"\nwait 500\ndone "Opened Notepad"\n```')
    assert [a.kind for a in plan] == ["open", "wait", "done"]


def test_instant_commands():
    assert match_instant_command("scroll down")[0].kind == "scroll"
    assert match_instant_command("next tab")[0].args["keys"] == "ctrl+tab"
    assert match_instant_command("open chrome")[0].args["target"] == "chrome"
    # Multi-step command should NOT be intercepted as instant
    assert match_instant_command("open chrome and search for weather") is None


def test_safety_gate():
    screen = ScreenState(
        png_bytes=b"",
        screen_width=1920,
        screen_height=1080,
        image_width=1280,
        image_height=720,
        scale_x=1.5,
        scale_y=1.5,
        elements=[
            UIElement(ref=1, control_type="Button", name="Delete Account", cx=100, cy=100, rect=(80, 90, 120, 110)),
            UIElement(ref=2, control_type="Edit", name="Password", cx=200, cy=200, rect=(150, 190, 250, 210), is_password=True),
            UIElement(ref=3, control_type="Button", name="Search", cx=300, cy=300, rect=(280, 290, 320, 310)),
        ],
    )
    assert assess_risk(parse_action_line("click #1"), screen) is not None
    assert assess_risk(parse_action_line('type #2 "secret"'), screen) is not None
    assert assess_risk(parse_action_line("click #3"), screen) is None
    assert assess_risk(parse_action_line("press alt+f4"), screen) is not None
    assert screen.image_to_screen(100, 200) == (150, 300)


def test_live_backend_switching(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"C:\\bin\\{name}")
    cfg = Config(backend="claude")
    assert cfg.active_model() == "sonnet"

    assert try_handle_meta_command("switch to gemini", cfg) is True
    assert cfg.backend == "gemini"
    assert cfg.active_model() == "gemini-3.5-flash-lite"

    assert try_handle_meta_command("/claude haiku", cfg) is True
    assert cfg.backend == "claude"
    assert cfg.active_model() == "haiku"

    assert try_handle_meta_command("use gemini", cfg) is True
    assert cfg.backend == "gemini"
    assert cfg.active_model() == "gemini-3.5-flash-lite"

    assert try_handle_meta_command("/dry-run", cfg) is True
    assert cfg.dry_run is True
    assert try_handle_meta_command("/live", cfg) is True
    assert cfg.dry_run is False

    assert try_handle_meta_command("open chrome", cfg) is False


def test_refract_ui_states_and_themes(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr("shutil.which", lambda name: f"C:\\bin\\{name}")
    from bungee.ui import BungeeWebApp, _find_dock_html, load_saved_state, needs_onboarding

    assert _find_dock_html().exists()
    assert needs_onboarding() is True

    app = BungeeWebApp(Config(backend="gemini", dry_run=True), theme="daylight")
    assert app.theme_name == "daylight"
    assert app.view_state == "wizard"

    app.finish_wizard({
        "backend": "gemini",
        "dryRun": True,
        "geminiAuth": "api_key",
        "claudeAuth": "subscription",
        "openaiAuth": "api_key",
        "geminiKey": "test-gemini-key-456",
        "openaiKey": "test-openai-key-789",
        "ollamaUrl": "http://127.0.0.1:11434",
    })
    assert app.view_state == "idle"
    assert needs_onboarding() is False
    assert load_saved_state()["gemini_api_key"] == "test-gemini-key-456"
    assert load_saved_state()["openai_auth"] == "api_key"

    from bungee.planner import resolve_gemini_api_key, resolve_openai_api_key
    assert resolve_gemini_api_key(Config()) == "test-gemini-key-456"
    assert resolve_openai_api_key(Config()) == "test-openai-key-789"

    app.set_view("listening")
    assert app.view_state == "listening"
    app.set_view("acting")
    assert app.view_state == "acting"
    app.set_view("mini")
    assert app.view_state == "mini"

    app.toggle_theme("twilight")
    assert app.theme_name == "twilight"

    app.switch_backend("claude")
    assert app.config.backend == "claude"
    app.switch_backend("openai")
    assert app.config.backend == "openai"
    app.switch_backend("gemini")
    assert app.config.backend == "gemini"

    monkeypatch.setattr("bungee.ui.list_ollama_models", lambda _cfg: ["qwen2.5vl:7b", "gemma3:12b"])
    app.switch_backend("ollama")
    assert app.config.backend == "ollama"
    assert app.config.ollama_model == "qwen2.5vl:7b"

    # Verify barge-in preemption stops the active task's StopSignal and advances generation
    from bungee.safety import StopSignal
    old_stop = StopSignal()
    app._active_stop = old_stop
    gen1 = app._task_gen
    gen2 = app._interrupt_active_task("barge-in")
    assert gen2 == gen1 + 1
    assert old_stop.is_stopped is True


def test_electron_bridge_commands(monkeypatch, tmp_path):
    import io
    import json

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr("shutil.which", lambda name: f"C:\\bin\\{name}")
    from bungee.bridge import BungeeBridge
    from bungee.voice import HotkeyController

    monkeypatch.setattr(HotkeyController, "start", lambda self: None)
    monkeypatch.setattr(HotkeyController, "stop", lambda self: None)

    buf = io.StringIO()
    bridge = BungeeBridge(Config(backend="gemini", dry_run=True), out_stream=buf)

    bridge.handle_command({"cmd": "set_setting", "args": {"key": "autoHide", "value": True}})
    assert bridge.auto_hide is True

    bridge.handle_command({"cmd": "set_setting", "args": {"key": "theme", "value": "twilight"}})
    assert bridge.theme == "twilight"

    bridge.handle_command(
        {
            "cmd": "save_provider",
            "args": {"provider": "gemini", "auth": "api_key", "apiKey": "demo-key-123"},
        }
    )
    assert bridge.config.gemini_api_key == "demo-key-123"

    bridge.handle_command({"cmd": "switch_backend", "args": {"name": "claude"}})
    assert bridge.config.backend == "claude"

    lines = [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]
    state_events = [e for e in lines if e["type"] == "state"]
    assert len(state_events) >= 4
    last = state_events[-1]["data"]
    assert last["backend"] == "claude"
    assert last["autoHide"] is True
    assert last["theme"] == "twilight"
    assert last["hasGeminiKey"] is True


def test_agent_loop_stops_early_on_done_and_loops(monkeypatch):
    from bungee.actions import parse_plan
    from bungee.planner import run_agent_task

    dummy_screen = ScreenState(
        png_bytes=b"",
        screen_width=1920,
        screen_height=1080,
        image_width=1024,
        image_height=576,
        scale_x=1.875,
        scale_y=1.875,
        elements=[],
    )
    captures = {"count": 0}

    def fake_capture(max_width=1024):
        captures["count"] += 1
        return dummy_screen

    monkeypatch.setattr("bungee.planner.capture_screen", fake_capture)
    monkeypatch.setattr("bungee.planner.time.sleep", lambda _s: None)
    monkeypatch.setattr(
        "bungee.planner.execute_action",
        lambda act, _scr, **_kw: (act.kind != "done", f"ok:{act.kind}"),
    )

    # 1) Single-turn action + done should stop after 1 capture (never burning max_steps)
    monkeypatch.setattr(
        "bungee.planner.plan_next_actions",
        lambda *_a, **_kw: (parse_plan('open "chrome"\ndone "Opened Chrome"'), ""),
    )
    run_agent_task("open chrome", Config(max_steps=10), log=lambda _m: None)
    assert captures["count"] == 1

    # 2) Repeated wait-only turns should stop at step 2 instead of looping to 10
    captures["count"] = 0
    monkeypatch.setattr(
        "bungee.planner.plan_next_actions",
        lambda *_a, **_kw: (parse_plan("wait 500"), ""),
    )
    run_agent_task("check status", Config(max_steps=10), log=lambda _m: None)
    assert captures["count"] == 2

    # 3) Repeated identical multi-action plan should stop early instead of looping to 10
    captures["count"] = 0
    monkeypatch.setattr(
        "bungee.planner.plan_next_actions",
        lambda *_a, **_kw: (parse_plan('click 100 100\ntype "hi"'), ""),
    )
    run_agent_task("say hi", Config(max_steps=10), log=lambda _m: None)
    assert captures["count"] == 3







