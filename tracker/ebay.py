"""eBay AU: find a purchase in My eBay and read its carrier and tracking number from "Track package".

The steps are the ones a person takes, in the eBay purchase account's Chrome profile:

1. open https://www.ebay.com.au/ (the home page)
2. My eBay
3. Purchases
4. search the order number (the one the Order bot saved from eBay's success page, e.g. 20-15492-00467)
5. the order's **Track package** button; no such button: the order has no tracking yet ("not shipped")
6. the page it opens shows "Package history" with the carrier and number:  Australia Post: UA8504075901000934502

An order with several packages has one Track package button each; every one is read. If a click on My eBay or
Purchases finds nothing, the Purchases page is opened by its address instead. eBay's sign-in or security check
stops the run with a message for the person at the PC.
"""
import logging
import re

from .amazon import Package, SignInNeeded, clean_tracking

log = logging.getLogger("trackingbot")

PURCHASES_URL = "/mye/myebay/purchase"
ORDER_NUMBER_RE = re.compile(r"^\d{2}-\d{5}-\d{5}$")
SIGN_IN_URL_RE = re.compile(r"(signin\.ebay|/signin/|eBayISAPI\.dll\?SignIn|/splashui/|/captcha)", re.I)
SECURITY_RE = re.compile(r"(pardon our interruption|verify (?:that )?you.re (?:a )?human|security measure|"
                         r"are you a robot)", re.I)
MY_EBAY = ["a:text-is('My eBay')", "button:text-is('My eBay')", "#gh-eb-My a", "a[href*='/mye/myebay/summary']",
           "a:has-text('My eBay')"]
PURCHASES = ["a:text-is('Purchases')", "a[href*='/mye/myebay/purchase']", "a:has-text('Purchases')"]
SEARCH_BOX = ["input[placeholder*='Search your orders' i]", "input[aria-label*='Search your orders' i]",
              "input[type=search]"]
SEARCH_BUTTON = ["button:text-is('Search')", "button[type=submit]:has-text('Search')"]
# "Package history", then "Australia Post: UA8504075901000934502".
HISTORY_RE = re.compile(r"Package history\s*\n*\s*([A-Za-z][A-Za-z .&'()-]{1,40}?)\s*:\s*((?=[A-Z0-9]*\d)[A-Z0-9]{8,40})\b")
CARRIER_NUMBER_RE = re.compile(r"(?m)^\s*([A-Za-z][A-Za-z .&'()-]{1,40}?)\s*:\s*((?=[A-Z0-9]*\d)[A-Z0-9]{8,40})\s*$")
NOT_FOUND_RE = re.compile(r"(no (?:orders?|results?) (?:found|match)|we couldn.t find|0 results)", re.I)

# Mark the order's own "Track package" buttons: the largest box around the order number that holds no other order
# number (the order's header line and its items), then the visible buttons whose text is exactly "Track package".
_TRACK_JS = r"""(number) => {
  const re = /\b\d{2}-\d{5}-\d{5}\b/g;
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  document.querySelectorAll('[data-orderbot-track]').forEach(e => e.removeAttribute('data-orderbot-track'));
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    if (!(node.nodeValue || '').includes(number)) continue;
    let el = node.parentElement, best = el;
    for (let k = 0; k < 12 && el; k++) {
      const nums = new Set((el.innerText || '').match(re) || []);
      if (nums.size > 1) break;
      best = el;
      el = el.parentElement;
    }
    const tracks = [...best.querySelectorAll('a, button, [role=button]')]
      .filter(b => vis(b) && /^track package$/i.test((b.innerText || '').trim()));
    tracks.forEach((b, i) => b.setAttribute('data-orderbot-track', String(i)));
    return {found: true, tracks: tracks.length};
  }
  return {found: false, tracks: 0};
}"""


def parse_package(text):
    """(carrier, tracking number) of the Package history shown ('' when the page shows none)."""
    text = text or ""
    m = HISTORY_RE.search(text) or CARRIER_NUMBER_RE.search(text)
    if not m:
        return "", ""
    return " ".join(m.group(1).split()), clean_tracking(m.group(2))


def first_visible(page, selectors, timeout=2500):
    for sel in selectors:
        loc = page.locator(sel).first
        try:
            loc.wait_for(state="visible", timeout=timeout)
            return loc
        except Exception:
            continue
    return None


class EbayTracker:
    def __init__(self, base, helpers):
        """``helpers``: tracker.page (goto, settle, body_text, click_loc, pause)."""
        self.base = base.rstrip("/")
        self.h = helpers

    def guard(self, page):
        if SIGN_IN_URL_RE.search(page.url or "") or SECURITY_RE.search(self.h.body_text(page)[:600]):
            raise SignInNeeded("eBay asks to sign in or shows a security check: open the eBay purchase account's "
                               "Chrome profile on this PC (open_profile.bat \"<account>\" ebay), sign in, then run "
                               "Get tracking again")

    def open_purchases(self, page):
        """Home page -> My eBay -> Purchases, like a person; the Purchases address when a click finds nothing."""
        self.h.goto(page, self.base + "/")
        self.h.settle(page, 1500)
        self.guard(page)
        link = first_visible(page, MY_EBAY)
        if link is not None:
            log.info("      click My eBay")
            self.h.click_loc(page, link)
            self.h.settle(page, 1500)
            self.guard(page)
            link = first_visible(page, PURCHASES)
            if link is not None:
                log.info("      click Purchases")
                self.h.click_loc(page, link)
                self.h.settle(page, 1500)
                self.guard(page)
                if first_visible(page, SEARCH_BOX, 4000) is not None:
                    return
        log.info("      Purchases opened by its address")
        self.h.goto(page, self.base + PURCHASES_URL)
        self.h.settle(page, 1500)
        self.guard(page)

    def search_order(self, page, number):
        """Search the order number in Purchases; True when the order's card shows."""
        box = first_visible(page, SEARCH_BOX, 6000)
        if box is None:
            raise SignInNeeded("eBay's Purchases page has no 'Search your orders' box (signed out or the page "
                               "changed): sign in with open_profile.bat \"<account>\" ebay")
        self.h.click_loc(page, box)
        try:
            box.fill("")
        except Exception:
            pass
        box.press_sequentially(number, delay=70)
        self.h.pause(page, 400, 900)
        button = first_visible(page, SEARCH_BUTTON, 1500)
        if button is not None:
            self.h.click_loc(page, button)
        else:
            box.press("Enter")
        self.h.settle(page, 1500)
        for _ in range(6):  # the result list draws a moment after the search
            self.guard(page)
            if number in self.h.body_text(page):
                return True
            page.wait_for_timeout(2000)
        return False

    def read_order(self, page, number, customer=""):
        """Every package of one eBay order: a list of Package rows."""
        if not ORDER_NUMBER_RE.match(number or ""):
            return [Package(status="error", error=f"'{number}' is not an eBay order number")]
        log.info("    order %s: My eBay > Purchases", number)
        self.open_purchases(page)
        if not self.search_order(page, number):
            return [Package(status="error", error=f"order {number} is not in this eBay account's purchases")]
        found = page.evaluate(_TRACK_JS, number)
        count = int(found.get("tracks") or 0)
        log.info("    order %s: %d Track package button(s)", number, count)
        if not count:
            return [Package(status="not_shipped", error=f"order {number}: no Track package button yet")]
        rows, seen = [], set()
        for i in range(count):
            if i:  # back to the search result for the next package
                self.open_purchases(page)
                if not self.search_order(page, number):
                    break
                page.evaluate(_TRACK_JS, number)
            button = page.locator(f"[data-orderbot-track='{i}']").first
            log.info("    order %s: click Track package %d of %d", number, i + 1, count)
            tab, text = self.click_track(page, button)
            carrier, tracking = parse_package(text)
            if tab is not None:
                try:
                    tab.close()
                except Exception:
                    pass
            if tracking and tracking not in seen:
                seen.add(tracking)
                log.info("    order %s: package %d tracking %s, carrier %s", number, i + 1, tracking, carrier or "?")
                rows.append(Package(status="found", tracking_number=tracking, carrier=carrier, ship_name="", name_ok=""))
            elif not tracking:
                rows.append(Package(status="not_shipped", error=f"order {number}: package {i + 1} shows no tracking number"))
        return rows or [Package(status="not_shipped", error=f"order {number}: no tracking number yet")]

    def click_track(self, page, button):
        """Click Track package; the page opens in the same tab or a new one. Returns (new tab or None, its text)."""
        ctx = page.context
        before = list(ctx.pages)
        url = page.url
        self.h.click_loc(page, button)
        target, text = page, ""
        for _ in range(8):
            page.wait_for_timeout(1500)
            new = [p for p in ctx.pages if p not in before]
            target = new[0] if new else page
            try:
                text = self.h.body_text(target)
            except Exception:
                text = ""
            self.guard(target)
            if "Package history" in text or (target is not page) or page.url != url:
                self.h.settle(target, 1000)
                text = self.h.body_text(target)
                break
        return (target if target is not page else None), text
