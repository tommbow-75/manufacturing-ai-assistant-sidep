"""Smoke test of the dashboard page (ticket 09): with the API and the database both down,
the page still renders all four sections, each showing why it has no data.

Streamlit's AppTest runs dashboard/app.py in-process. Both sources are really down
(ports nothing listens on); nothing inside the page is mocked. The page itself with
real data is checked by the browser screenshots in .scratch/tickets/evidence/.
"""

import socket
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[2] / "dashboard" / "app.py")


def closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_with_api_and_database_down_every_section_says_why_and_the_page_still_renders(monkeypatch):
    monkeypatch.setenv("API_URL", f"http://127.0.0.1:{closed_port()}")
    monkeypatch.setenv("MYSQL_HOST", "127.0.0.1")
    monkeypatch.setenv("MYSQL_PORT", str(closed_port()))
    monkeypatch.setenv("MYSQL_USER", "nobody")
    monkeypatch.setenv("MYSQL_PASSWORD", "not-a-real-password")
    monkeypatch.setenv("MYSQL_DATABASE", "factory")

    at = AppTest.from_file(APP, default_timeout=30).run()

    assert not at.exception
    assert [h.value for h in at.header] == ["1. 機台狀態", "2. 故障率趨勢", "3. SPC 管制圖與功率 Cpk", "4. 漂移指標"]
    warnings = [w.value for w in at.warning]
    assert len(warnings) == 4  # one per section
    assert all("資料庫無法使用" in w for w in warnings[:3])
    assert "漂移指標無法取得" in warnings[3] and "cannot reach the prediction API" in warnings[3]
    assert not any("not-a-real-password" in w for w in warnings)
