import stat
import sys
import textwrap

from aurora.app import AuroraApp
from aurora.config import Config

SLOW = textwrap.dedent(
    """\
    #!{py}
    import sys, time, signal
    stop = False
    def h(*a):
        global stop; stop = True
    signal.signal(signal.SIGINT, h)
    sys.stdout.write("banner\\n\\n> "); sys.stdout.flush()
    for line in sys.stdin:
        stop = False
        if line.strip() == "/clear":
            sys.stdout.write("\\n> "); sys.stdout.flush(); continue
        for i in range(600):
            if stop: break
            sys.stdout.write(f"w{{i}} "); sys.stdout.flush(); time.sleep(0.02)
        sys.stdout.write("\\n\\n> "); sys.stdout.flush()
    """
)


def make_app(tmp_path):
    exe = tmp_path / "slowllama"
    exe.write_text(SLOW.format(py=sys.executable))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    model = tmp_path / "m.gguf"
    model.write_text("x")
    return AuroraApp(Config(cli_bin=str(exe), cli_subcommand="", model_path=str(model)))


async def ready(app, pilot):
    while not app.engine.ready:
        await pilot.pause(0.1)
    await pilot.click("#prompt")


async def test_ctrl_q_stops_generation_but_keeps_app_running(tmp_path):
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(app, pilot)
        await pilot.press(*"go", "enter")
        await pilot.pause(0.5)
        assert not app._gen.is_finished
        await pilot.press("ctrl+q")
        await pilot.pause(0.5)
        assert app._gen.is_finished
        assert app.is_running
        assert "[stopped]" in app.query(".assistant").last()._answer._markdown


async def test_ctrl_c_quits(tmp_path):
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(app, pilot)
        await pilot.press("ctrl+c")
        await pilot.pause(0.5)
        assert not app.is_running


async def test_ctrl_l_clears_chat(tmp_path):
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(app, pilot)
        await pilot.press(*"go", "enter")
        await pilot.pause(0.5)
        await pilot.press("ctrl+l")
        await pilot.pause(1)
        assert len(app.query("#chat > *")) == 0
        assert app._gen.is_finished


async def test_footer_only_shows_the_palette_hint(tmp_path):
    from textual.widgets._footer import FooterKey

    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(app, pilot)
        assert [k.key for k in app.query(FooterKey)] == ["ctrl+p"]
