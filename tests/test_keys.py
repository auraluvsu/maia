from test_slash import Env


def make_app(tmp_path):
    """The app on the fake server; "slow ..." messages stream for about 12 s."""
    return Env(tmp_path).app


async def ready(app, pilot):
    while not app.engine.ready:
        await pilot.pause(0.1)
    await pilot.click("#prompt")


async def test_ctrl_q_stops_generation_but_keeps_app_running(tmp_path):
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(app, pilot)
        await pilot.press(*"slow go", "enter")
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
        await pilot.press(*"slow go", "enter")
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
