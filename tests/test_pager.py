"""Pages for long lists: pager.js is on the TS and WL pages, for admins and clients, and the sizes agree."""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from app import create_app

JS = Path(__file__).resolve().parent.parent / "app" / "static" / "js"


@pytest.mark.parametrize("page", ["/", "/wl"])
def test_pager_is_loaded_before_the_lists(monkeypatch, tmp_path, page):
    monkeypatch.setenv("APP_CONFIG_LOCAL", str(tmp_path / "none.ini"))
    monkeypatch.delenv("APP_MODE", raising=False)
    c = create_app().test_client()
    html = c.get(page).data.decode()
    assert html.count("js/pager.js") == 1
    assert html.index("js/pager.js") < html.index("js/app.js") < html.index("js/history.js")
    assert c.get("/static/js/pager.js").status_code == 200


def test_sizes_and_threshold():
    pager = (JS / "pager.js").read_text(encoding="utf-8")
    listing = (JS / "data_listing.js").read_text(encoding="utf-8")
    assert "const SIZES = [20, 50, 100, 200, 500];" in pager
    assert "const PAGE_SIZES = [20, 50, 100, 200, 500];" in listing
    assert re.search(r"const MIN_ROWS = 200;", pager)
    assert 'data-pager="off"' in listing          # it has its own pages


def test_activity_log_asks_for_what_the_server_allows():
    from app.services import activity_log
    import inspect
    assert "p.set('limit', '5000')" in (JS / "security_admin.js").read_text(encoding="utf-8")
    assert "5000" in inspect.getsource(activity_log.read)
