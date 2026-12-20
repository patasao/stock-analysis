import plotly.graph_objects as go
from plotly.subplots import make_subplots

from dashboard import plotly_display


def test_make_touch_friendly_fixes_every_axis_and_legend():
    fig = make_subplots(rows=2, cols=1)
    fig.add_trace(go.Scatter(x=[1, 2], y=[1, 2]), row=1, col=1)
    fig.add_trace(go.Scatter(x=[1, 2], y=[2, 1]), row=2, col=1)
    plotly_display.make_touch_friendly(fig)
    for axis in ("xaxis", "xaxis2", "yaxis", "yaxis2"):
        assert fig.layout[axis].fixedrange is True
    assert fig.layout.legend.itemclick is False
    assert fig.layout.legend.itemdoubleclick is False


def test_mobile_user_agents(monkeypatch):
    cases = {
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148 Safari/604.1": True,
        "Mozilla/5.0 (Linux; Android 15; Pixel 9) Chrome/131.0 Mobile Safari/537.36": True,
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0 Safari/537.36": False,
    }
    for ua, expected in cases.items():
        class Ctx:
            headers = {"User-Agent": ua}
        monkeypatch.setattr(plotly_display.st, "context", Ctx)
        assert plotly_display.is_touch_device() is expected
