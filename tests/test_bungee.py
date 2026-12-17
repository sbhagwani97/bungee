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
    assert cfg.active_model() == "gemini-2.5-flash"

    assert try_handle_meta_command("/claude haiku", cfg) is True
    assert cfg.backend == "claude"
    assert cfg.active_model() == "haiku"

    assert try_handle_meta_command("use gemini", cfg) is True
    assert cfg.backend == "gemini"
    assert cfg.active_model() == "gemini-2.5-flash"

    assert try_handle_meta_command("/dry-run", cfg) is True
    assert cfg.dry_run is True
    assert try_handle_meta_command("/live", cfg) is True
    assert cfg.dry_run is False

    assert try_handle_meta_command("open chrome", cfg) is False


def test_refract_ui_states_and_themes(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"C:\\bin\\{name}")
    from bungee.ui import BungeeOverlayApp

    app = BungeeOverlayApp(Config(backend="gemini", dry_run=True), theme="daylight")
    try:
        app.root.update()
        assert app._logo_img is not None
        assert app.theme_name == "daylight"
        assert app.view_state == "idle"

        app._set_view("listening")
        app.root.update()
        assert app.view_state == "listening"

        app._set_view("acting")
        app.root.update()
        assert app.view_state == "acting"

        app._set_view("safety")
        app.root.update()
        assert app.view_state == "safety"

        app._set_view("mini")
        app.root.update()
        assert app.view_state == "mini"

        app._toggle_theme("twilight")
        app.root.update()
        assert app.theme_name == "twilight"

        app._switch_backend("claude")
        assert app.config.backend == "claude"
        app._switch_backend("gemini")
        assert app.config.backend == "gemini"
    finally:
        app._quit()


def test_onboarding_wizard_steps(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from bungee.onboarding import BungeeOnboardingWizard, load_saved_state, needs_onboarding

    assert needs_onboarding() is True
    cfg = Config(backend="gemini", dry_run=False)
    wiz = BungeeOnboardingWizard(cfg, theme="daylight")
    try:
        wiz.root.update()
        assert wiz.step == 0
        wiz._next_step()
        wiz.root.update()
        assert wiz.step == 1
        wiz.gemini_key_var.set("test-gemini-key-123")
        wiz._set_default_backend("claude")
        assert cfg.backend == "claude"
        wiz._next_step()
        wiz.root.update()
        assert wiz.step == 2
        wiz._next_step()
    finally:
        try:
            wiz.root.destroy()
        except Exception:
            pass

    assert wiz.completed is True
    assert needs_onboarding() is False
    saved = load_saved_state()
    assert saved["onboarding_done"] is True
    assert saved["backend"] == "claude"
    assert saved["gemini_api_key"] == "test-gemini-key-123"
    from bungee.planner import resolve_gemini_api_key
    assert resolve_gemini_api_key(Config()) == "test-gemini-key-123"




