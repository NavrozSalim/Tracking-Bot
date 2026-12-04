"""track.py for an eBay AU account in a real Chrome: the home page, My eBay, Purchases (search your orders), the order
card with "Track package" and the Package history page are local copies built from the live pages."""
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import openpyxl
import pytest

pw = pytest.importorskip("playwright.sync_api")

import tracker.page as base  # noqa: E402
from tests.test_real_amazon import browser, fast_settle  # noqa: E402,F401  (the module's Chrome)

import track  # noqa: E402

SHIPPED = "20-15492-00467"        # Tracking available, one package
NOT_YET = "11-15516-71305"        # Awaiting postage: no Track package button
TWO = "12-34567-89012"            # two packages
NEW_TAB = "13-00000-00001"        # Track package opens in a new tab
STRANGER = "99-99999-99999"       # not in this account

HOME = ("<html><body><div class='gh'>G'day Afraz! <a href='/mye/myebay/summary'>My eBay</a> <a>Sell</a> "
        "<a>Watchlist</a></div><h1>Top shows curated just for you</h1></body></html>")
SUMMARY = ("<html><body><h1>My eBay</h1><nav><a>Summary</a><a>Recently viewed</a><a>Bids &amp; offers</a>"
           "<a href='/mye/myebay/purchase'>Purchases</a><a>Saved feed</a></nav></body></html>")
SIGN_IN = "<html><body><h1>Hello</h1><p>Sign in to continue</p><input type='password'></body></html>"
TRACK = {
    "UA": ("Australia Post", "UA8504075901000934502"),
    "CP": ("Couriers Please", "CPAPS1234567890"),
}


def card(number, status, items):
    """One order card: header strip with the order number, then one row per item (with its buttons)."""
    rows = "".join(
        f"<div class='item'><b>Est. delivery Tue 15 Dec</b><p>{title}</p>"
        + (f"<a class='btn' {tgt} href='/trk/{code}'>Track package</a>" if code else "")
        + "<a class='btn'>Leave Feedback</a><a class='btn'>More actions</a></div>"
        for title, code, tgt in items)
    return (f"<div class='order'><div class='hdr'>{status} Order date: 03 Dec, 2026 &bull; Order total: AU $59.95 "
            f"&bull; Order number: {number} <a>View order details</a></div>{rows}</div>")


ORDERS = {
    SHIPPED: card(SHIPPED, "Tracking available", [("Pool Snooker Billiard Table Balls", "UA", "")]),
    NOT_YET: card(NOT_YET, "Awaiting postage", [("2Player Basketball Arcade Game", None, "")]),
    TWO: card(TWO, "Tracking available", [("Wall Mount", "UA", ""), ("TV Bracket", "CP", "")]),
    NEW_TAB: card(NEW_TAB, "Tracking available", [("Chair", "UA", "target='_blank'")]),
}


def purchases(search=""):
    shown = [c for n, c in ORDERS.items() if not search or n == search]
    body = "".join(shown) if shown else "<p>No orders found for that search.</p>"
    return ("<html><body><h1>Purchases</h1><input type='search' placeholder='Search your orders' id='q' "
            f"value='{search}'><button onclick=\"location.href='/mye/myebay/purchase?q=' + "
            "encodeURIComponent(document.getElementById('q').value)\">Search</button>"
            f"<h2>Orders</h2>{body}</body></html>")


def tracking_page(code):
    carrier, number = TRACK[code]
    return (f"<html><body><h1>Tracking</h1><p>Delivery</p><div class='box'><h3>Package history</h3>"
            f"<p>{carrier}: <a href='#'>{number}</a></p><p>Fri 4 Dec Item processed at sorting facility</p>"
            "</div></body></html>")


@pytest.fixture
def session_factory(browser, monkeypatch):  # noqa: F811
    monkeypatch.setattr(base, "settle", fast_settle)
    monkeypatch.setattr(base, "PAUSE_MIN_MS", 1)
    monkeypatch.setattr(base, "PAUSE_MAX_MS", 2)
    state = {"signed_out": False, "visited": []}

    def handler(route):
        u = urlparse(route.request.url)
        path = u.path
        state["visited"].append(path)
        if "signin.ebay" in u.netloc:
            return route.fulfill(status=200, content_type="text/html", body=SIGN_IN)
        if state["signed_out"] and path in ("/", "/mye/myebay/summary", "/mye/myebay/purchase"):
            return route.fulfill(status=302, headers={"location": "https://signin.ebay.com.au/signin/"}, body="")
        if path == "/":
            body = HOME
        elif path == "/mye/myebay/summary":
            body = SUMMARY
        elif path == "/mye/myebay/purchase":
            body = purchases(parse_qs(u.query).get("q", [""])[0])
        elif path.startswith("/trk/"):
            body = tracking_page(path.rsplit("/", 1)[1])
        else:
            return route.fulfill(status=404, content_type="text/html", body="<html><body>not here</body></html>")
        return route.fulfill(status=200, content_type="text/html", body=body)

    class Session:
        def __init__(self, account):
            self.account = account

        def __enter__(self):
            self.ctx = browser.new_context()
            self.ctx.route("**/*", handler)
            return self

        def __exit__(self, *exc):
            self.ctx.close()

        def new_page(self):
            pg = self.ctx.new_page()
            pg.set_default_timeout(5000)
            return pg

    Session.state = state
    return Session


def make_run(tmp_path, orders):
    wb = openpyxl.Workbook()
    wb.active.append(["order_ref", "invoice", "vendor", "vendor_order_number", "customer_name", "purchased_at"])
    for o in orders:
        wb.active.append(o)
    wb.save(tmp_path / "orders.xlsx")
    (tmp_path / "accounts.json").write_text(json.dumps(
        {"au": {"ebay_au": [{"name": "eBay AU", "chrome_profile": "Profile 2"}]}}))
    return SimpleNamespace(orders=str(tmp_path / "orders.xlsx"), accounts_file=str(tmp_path / "accounts.json"),
                           account="eBay AU", output_dir=str(tmp_path / "out"), config="")


def results(tmp_path):
    rows = list(openpyxl.load_workbook(tmp_path / "out" / "tracking-done.xlsx").active.iter_rows(values_only=True))
    return [{k: ("" if v is None else v) for k, v in zip(rows[0], r)} for r in rows[1:]]


def test_ebay_tracking_steps_and_every_kind_of_order(tmp_path, session_factory):
    args = make_run(tmp_path, [
        ["u1", "K1", "ebay_au", SHIPPED, "Jess Johnstone", ""],
        ["u2", "K2", "ebay_au", NOT_YET, "Jess Johnstone", ""],
        ["u3", "K3", "ebay_au", TWO, "Jess Johnstone", ""],
        ["u4", "K4", "ebay_au", NEW_TAB, "Jess Johnstone", ""],
        ["u5", "K5", "ebay_au", STRANGER, "Jess Johnstone", ""],
        ["u6", "K6", "ebay_au", "503-1234567-1234567", "Jess Johnstone", ""],
    ])
    assert track.run(args, session_factory=session_factory, helpers=base) == 0
    got = [(r["order_ref"], r["status"], r["tracking_number"], r["carrier"]) for r in results(tmp_path)]
    assert got == [
        ("u1", "found", "UA8504075901000934502", "Australia Post"),
        ("u2", "not_shipped", "", ""),
        ("u3", "found", "UA8504075901000934502", "Australia Post"),
        ("u3", "found", "CPAPS1234567890", "Couriers Please"),
        ("u4", "found", "UA8504075901000934502", "Australia Post"),
        ("u5", "error", "", ""),
        ("u6", "error", "", ""),
    ]
    visited = session_factory.state["visited"]
    # The steps of a person: home page, My eBay, Purchases (reached by clicking, not by typing its address).
    assert visited[:3] == ["/", "/mye/myebay/summary", "/mye/myebay/purchase"]


def test_ebay_signed_out_stops_the_run(tmp_path, session_factory):
    args = make_run(tmp_path, [["u1", "K1", "ebay_au", SHIPPED, "Jess Johnstone", ""],
                               ["u2", "K2", "ebay_au", TWO, "Jess Johnstone", ""]])
    orig = session_factory.__enter__

    def signed_out(self):
        out = orig(self)
        session_factory.state["signed_out"] = True
        return out
    session_factory.__enter__ = signed_out
    assert track.run(args, session_factory=session_factory, helpers=base) == 1
    rows = results(tmp_path)
    assert [r["status"] for r in rows] == ["error", "error"] and "sign in" in rows[1]["error"].lower()


def test_ebay_purchases_opened_by_address_when_my_ebay_is_not_found(tmp_path, session_factory):
    args = make_run(tmp_path, [["u1", "K1", "ebay_au", SHIPPED, "Jess Johnstone", ""]])
    import tracker.ebay as te
    old = te.MY_EBAY
    te.MY_EBAY = ["a:text-is('No such link')"]
    try:
        assert track.run(args, session_factory=session_factory, helpers=base) == 0
    finally:
        te.MY_EBAY = old
    assert results(tmp_path)[0]["tracking_number"] == "UA8504075901000934502"
    assert session_factory.state["visited"][:2] == ["/", "/mye/myebay/purchase"]
