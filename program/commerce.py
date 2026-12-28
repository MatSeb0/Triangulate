"""The sources of commerce: shops read from their public list of results, public databases of
recalled products, and the trade statistics of the UN. web.py offers them beside the other connected sources, with the
same client, name, pace, refusals and record. Each one has the form that connect.search asks for: search(ask, query, n).

A shop has no interface here: its page of results is asked for as any page, and a small parser reads its list.
- A price is written with its currency and the moment when it was read. It is the one that the shop shows to a visitor from
  where this computer is.
- A page without a list that the parser knows is "no-list", never "no products": the shop changed it, or draws it in the browser.
- A refusal (any error but 404, a CAPTCHA with any status, a login) closes the shop for the run. No other address of it is tried.

Off, and why:
- alibaba: its public search answers this client with a CAPTCHA. Its list was never seen, so it has no parser.
- The recalls of Canada: their file is served only whole (over 12 MB), not a part of it.
"""

from __future__ import annotations

import functools
import html
import json
import os
import re
import threading
import types
from urllib.parse import quote, unquote, urlsplit

import apis
import connect
import doors
import fetch_page
import net

LAYER = "commerce"
SHOP_S, SEARCHES = 4.0, 8                # seconds between two requests to a shop; searches of one shop in a run
MORE = {"aliexpress": 20}                # the shops with another number of searches
# Off by default, of these sources and of the others: they refused programs or gave noise. To switch one on, take its name out.
OFF = frozenset({"amazon-uk", "amazon-us", "made-in-china", "searxng-openaire", "tavily"})
PAGE_BYTES, CARD_CHARS = 5_000_000, 40_000
NO_LIST = "no-list"

# ---------------------------------------------------------------- the shops and their addresses

# shop -> (its hosts, the paths that are a front page, a search, a category or a list of any kind)
SHOPS = {
    "amazon": (r"amazon\.(?:com|ca|de|fr|it|es|nl|se|pl|in|ae|sa|sg|eg|co\.(?:uk|jp|za)|com\.(?:au|br|mx|tr|be))",
               r"/?$|(?:/-/\w+)?(?:/(?!dp/|gp/)[^/]+)?/s(?:/|$)|/gp/(?:aw/s|search)(?:/|$)|/b(?:/|$)|/[^/]+/b/|.*/(?:bestsellers|zgbs|new-releases|movers-and-shakers)(?:/|$)|/stores/"),
    "aliexpress": (r"aliexpress\.(?:com|us)", r"/?$|/(?:w|wholesale|category|popular|gcp|store|promotion|ssr)(?:/|$)"),
    "alibaba": (r"alibaba\.com", r"/?$|/(?:trade/search|showroom|catalog|countrysearch|premium)(?:/|$)|/product/filter"),
    "made-in-china": (r"made-in-china\.com",
                      r"/?$|/(?:products-search|multi-search|catlist|manufacturers|suppliers)(?:/|$)|.*-Catalog(?:/|\.|$)|/product-list"),
}


def shop_of(host: object) -> str | None:
    """The shop to which a host belongs, with all its countries and sellers."""
    for name, (hosts, _lists) in SHOPS.items():
        if re.search(r"(?:^|\.)" + hosts + r"$", str(host or "").lower()):
            return name
    return None


def is_list(url: str) -> bool:
    """True for the front page, a search, a category or a list of one of these shops: not the page of one product."""
    try:
        parts = urlsplit(url)
        shop = shop_of(parts.hostname)
    except ValueError:
        return False
    return shop is not None and re.match(SHOPS[shop][1], parts.path, re.I) is not None


# ---------------------------------------------------------------- prices and text

_SIGNS = (("US$", "USD"), ("AR$", "ARS"), ("AU$", "AUD"), ("CA$", "CAD"), ("NZ$", "NZD"), ("HK$", "HKD"), ("MX$", "MXN"), ("R$", "BRL"), ("A$", "AUD"),
          ("C$", "CAD"), ("S$", "SGD"), ("€", "EUR"), ("£", "GBP"), ("₹", "INR"), ("₩", "KRW"), ("₺", "TRY"), ("zł", "PLN"))
_CODES = frozenset("AED ARS AUD BRL CAD CHF CLP CNY COP CZK DKK EUR GBP HKD HUF IDR ILS INR JPY KRW MXN MYR NOK NZD PEN PHP PLN "
                   "RON SAR SEK SGD THB TRY TWD UAH USD UYU VND ZAR".split())
_AMOUNT = re.compile(r"\d(?:[\d.,'\u00a0\u202f ]*\d)?")


def _amount(text: str) -> str:
    """1,234.50, 1.234,50 or 1 234,50 as 1234.50. A last sign before one or two digits is the decimal one; before three, it
    separates thousands, unless what goes before is 0."""
    text = re.sub(r"[\s']", "", text)
    cents = re.search(r"[.,](\d{1,2})$", text) or re.search(r"(?<=^0)[.,](\d+)$", text)
    whole = re.sub(r"\D", "", text[:cents.start()] if cents else text)
    return whole + ("." + cents.group(1).ljust(2, "0") if cents else "")


def price(text: object, dollar: str | None = None) -> str | None:
    """A price or a range as "USD 5.50 to 7.00". dollar is the currency that a bare $ means there. None when there is no
    amount or its currency is not known: a figure without its currency is not a price."""
    text = str(text or "")
    code = next((word for word in re.findall(r"(?<![A-Z])[A-Z]{3}(?![A-Z])", text) if word in _CODES), None)
    code = code or next((code for sign, code in _SIGNS if sign in re.sub(r"\s", "", text)), None) or (dollar if "$" in text else None)
    amounts = list(dict.fromkeys(_amount(m.group(0)) for m in _AMOUNT.finditer(text)))[:2]
    return "%s %s" % (code, " to ".join(amounts)) if code and amounts else None


def _text(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", markup)).split())


def _first(pattern: str, text: str) -> str | None:
    found = re.search(pattern, text, re.S)
    return _text(found.group(1)) if found else None


def _about(ask, cost: str | None, *more) -> str:
    """The price first, with its moment: the list for the author cuts what is long."""
    seen = ask.client.env.now().strftime("%Y-%m-%d %H:%M UTC")
    return " | ".join(["%s (read %s)" % (cost or "price not shown", seen), *filter(None, more)])


# ---------------------------------------------------------------- one request


def _fetch(ask, url: str, accept: str) -> net.Result:
    """The answer of an address of the source, or connect.Stop. A refusal ends the source for the run."""
    if ask.gate is not None:
        ask.gate(ask.calls.min_interval_s)
    if not ask.calls.take(ask.client.env):
        raise connect.Stop(apis._result("over-budget"))
    result = ask.client.get(url, purpose="search", api=ask.source.id, accept=accept, max_bytes=PAGE_BYTES)
    end, shop = urlsplit(result.final_url or url), shop_of(urlsplit(url).hostname)
    failure = connect._spent(result, ask.client.env) or apis._failure(result)
    away = shop_of(end.hostname) != shop if shop else end.hostname not in ask.source.entry["hosts"]
    door = shop and re.search(r"(?:^|\.)(?:login|passport)\.|/(?:login|signin|ap/signin|errors/validatecaptcha)", "%s%s" % (
        end.hostname, end.path), re.I)
    if away or door or failure and (failure.outcome == "refused" or shop and result.outcome == "http-error" and
                                    failure.outcome != "not-found") or (
            result.outcome == "http-error" and result.status not in (404, 410) and
            fetch_page.challenge(403, result.headers, result.body)):         # a check for people, with any status
        ask.calls.close()
        raise connect.Stop(apis._result("refused"))
    if failure is not None:
        raise connect.Stop(failure)
    return result


def _data(ask, url: str, form: str) -> object:
    body = _fetch(ask, url, connect._FORMS[form]).body
    if connect._PAGE.match(body):                            # a page for people where data are asked for: a door
        ask.calls.close()
        raise connect.Stop(apis._result("refused"))
    return connect._parse(body.removeprefix(b"\xef\xbb\xbf"), form)


def _once(ask, name: str, url: str, form: str) -> object:
    """A file that every query of a run reads whole: it is asked for once."""
    place = os.path.join(ask.client.store.run, "commerce", re.sub(r"[^\w-]", "", name) + "." + form)
    try:
        with open(place, "rb") as handle:
            return connect._parse(handle.read(), form)
    except FileNotFoundError:
        pass
    body = _fetch(ask, url, connect._FORMS[form]).body.removeprefix(b"\xef\xbb\xbf")
    value = connect._parse(body, form)
    os.makedirs(os.path.dirname(place), exist_ok=True)
    new = "%s.%d.%d" % (place, os.getpid(), threading.get_ident())
    with open(new, "wb") as handle:
        handle.write(body)
    os.replace(new, place)
    return value


# ---------------------------------------------------------------- the shops

# Marks of the pages with which these shops stop programs, sent with status 200 too.
_DOOR = re.compile(r"sufei-punish|x5secdata|/errors/validatecaptcha|_____tmd_____|<title>\s*(?:robot check|captcha)", re.I)


def _shop_search(address, cards, ask, query: str, n: int):
    """The products of the list. address(words) gives the page of results; cards(page, url, ask) reads it."""
    words = re.findall(r"[\w'+.-]*\w", query)[:8]
    url = address([word.replace("'", "") for word in words])
    result = _fetch(ask, url, "text/html,application/xhtml+xml")
    page = result.body.decode("utf-8", "replace")
    try:
        found = [card for card in cards(page, result.final_url or url, ask) if card["url"] and card["title"]]
    except (ValueError, KeyError, TypeError, AttributeError):
        found = []
    if not found:
        about = fetch_page.convert(result.body, content_type="text/html", headers=dict(result.headers), env=ask.client.env,
                                   pdftotext=None, timeout_s=15.0, max_output=100_000)
        if _DOOR.search(page) or about.challenge_page or about.login_wall or doors.is_door(
                about.title, [block.text for block in about.blocks[:doors.FIRST_LINES]], about.text_chars, url, result.final_url or url):
            ask.calls.close()
            raise connect.Stop(apis._result("refused"))
        raise connect.Stop(apis._result(NO_LIST))
    yield from found


def _aliexpress_address(words: list) -> str:
    return "https://www.aliexpress.com/w/wholesale-%s.html" % quote("-".join(words).lower())


def _aliexpress(page: str, _url: str, ask):
    """The list stands in the page as JSON, for the script that draws it."""
    start = re.search(r'"itemList"\s*:\s*(?=\{)', page)
    rows = json.JSONDecoder().raw_decode(page, start.end())[0]["content"] if start else []
    for row in rows:
        if not isinstance(row, dict) or not re.fullmatch(r"\d{6,20}", str(row.get("productId"))):
            continue
        sale = (row.get("prices") or {}).get("salePrice") or {}
        code, least = sale.get("currencyCode"), sale.get("minPrice")
        cost = "%s %s" % (code, ("%.2f" % least).removesuffix(".00")) if code in _CODES and isinstance(
            least, (int, float)) else price(sale.get("formattedPrice"))
        stars, sold = row.get("evaluation") or {}, (row.get("trade") or {}).get("tradeDesc")
        sent = re.search(r'"shipFrom":"([A-Z]{2})"', unquote(str(((row.get("trace") or {}).get("pdpParams") or {}).get("pdp_cdi"))))
        yield connect.item(
            url="https://www.aliexpress.com/item/%s.html" % row["productId"], title=(row.get("title") or {}).get("displayTitle"),
            description=_about(ask, cost, stars.get("starRating") and "%s of 5, %s ratings" % (
                stars["starRating"], stars.get("evalNumber") or "?"), sold, sent and "ships from " + sent.group(1),
                "advertisement" if row.get("productType") == "ad" else None))


def _amazon_address(site: str, words: list) -> str:
    small = [word.lower() for word in words]
    if small[:2] in (["best", "sellers"], ["best", "seller"]):
        return "https://www.%s/gp/bestsellers%s" % (site, "/" + quote("-".join(small[2:])) if small[2:] else "")
    return "https://www.%s/s?k=%s" % (site, "+".join(quote(word) for word in words))


def _amazon(dollar: str, page: str, url: str, ask):
    """The cards of a search or, of a list of best sellers, those with their place in it."""
    ranked = "/gp/bestsellers" in url or "/zgbs/" in url
    sign = r'<div[^>]*\bid="gridItemRoot"' if ranked else r'<div[^>]*\bdata-component-type="s-search-result"'
    for card in re.split("(?=%s)" % sign, page)[1:]:
        card = card[:CARD_CHARS]
        asin = re.search(r'\bdata-asin="([A-Z0-9]{10})"', card)
        if asin is None:
            continue
        title = _first(r'<div class="[^"]*line-clamp[^"]*">(.*?)</div>', card) if ranked else (
            _first(r'<h2[^>]*\baria-label="([^"]*)"', card) or _first(r"<h2[^>]*>(.*?)</h2>", card))
        title = re.sub(r"^Sponsored Ad\W+", "", title or "")
        # The hidden text of a price may come without its decimal sign ("$1399" for 13.99): its parts are read instead.
        shown = re.search(r'<span class="a-price"[^>]*>.*?a-price-symbol">([^<]*)<.*?a-price-whole">([\d.,\s]*)(.*?)</span>\s*</span>',
                          card, re.S)
        cost = None
        if shown:
            cents = re.search(r'a-price-fraction">(\d+)', shown.group(3) + card[shown.end():shown.end() + 80])
            cost = price("%s%s%s" % (html.unescape(shown.group(1)), re.sub(r"\D", "", shown.group(2)),
                                     "." + cents.group(1) if cents else ""), dollar)
        stars, many = _first(r">([\d.,]+) out of 5 stars<", card), _first(r'aria-label="(?:[^"]*, )?([\d.,]+K?) ratings?"', card)
        yield connect.item(
            url="https://%s/dp/%s" % (urlsplit(url).hostname, asin.group(1)), title=title,
            description=_about(ask, cost, ranked and "best seller " + (_first(r'zg-bdg-text">([^<]*)<', card) or "?"),
                               stars and "%s of 5, %s ratings" % (stars, many or "?"),
                               _first(r">\s*([\d.,]+K?\+ bought in past month)\s*<", card),
                               "advertisement" if "/sspa/" in card or re.search(r">\s*Sponsored\s*<", card) else None))


def _made_in_china_address(words: list) -> str:
    return "https://www.made-in-china.com/products-search/hot-china-products/%s.html" % quote("_".join(w.capitalize() for w in words))


def _made_in_china(page: str, _url: str, ask):
    for card in re.split(r'(?=<h2 class="product-name")', page)[1:]:
        card = card[:CARD_CHARS]
        link = re.search(r'<a\b[^>]*\bhref="(https://[\w.-]+\.made-in-china\.com/product/[^"?#\s]+)', card)
        if link is None:
            continue
        least = _first(r'<span class="attribute">([^/]*?(?:</span>\s*)+)<span class="moq-text"', card) or _first(
            r'moq-new[^>]*>(.*?)<span class="moq-text"', card)
        rated = re.search(r'evaluation-rate">\s*<span>([\d.]+)</span>\s*/\s*([\d.]+)', card)
        yield connect.item(
            url=link.group(1), title=_first(r"<h2[^>]*>(.*?)</h2>", card),
            description=_about(ask, price(_first(r'class="price"[^>]*>(.*?)</strong>', card)), least and "minimum order " + least,
                               _first(r"icon-coordinate[^>]*></i>([^<]*)<", card),
                               rated and "supplier rated %s of %s" % rated.groups()))


# ---------------------------------------------------------------- recalled products

REPORTS = 8                              # weekly reports of the European Union that one run reads


def _nearest(query: str, rows: list) -> list:
    """Of [(text, item)], the items with at least half of the words, those with more words first."""
    asked = [word.casefold() for word in connect.words(query)]
    scored = [(connect.shared(asked, text), item) for text, item in rows]
    return [item for score, item in sorted(scored, key=lambda pair: -pair[0]) if score >= max(1, (len(asked) + 1) // 2)]


def _recalls_au(ask, query: str, n: int):
    rows = []
    for one in _once(ask, "recalls-au", "https://www.productsafety.gov.au/rss/feed.xml/psa_recall", "xml").iter("item"):
        about, day = one.findtext("description") or "", re.search(r'datetime="(\d{4}-\d\d-\d\d)', one.findtext("description") or "")
        parts = [_first(r"%s</h3>\s*(.*?)</div>" % name, about) for name in ("Product description", "Reason the product is recalled")]
        kinds = ", ".join(kind.text or "" for kind in one.iter("category"))
        rows.append((" ".join([one.findtext("title") or "", kinds, parts[0] or ""]), connect.item(
            url=(one.findtext("link") or "").strip(), title=one.findtext("title"), day=day and day.group(1),
            description=" | ".join(filter(None, [parts[1], kinds, parts[0]])))))
    yield from _nearest(query, rows)


def _recalls_uk(ask, query: str, n: int):
    answer = _data(ask, "https://www.gov.uk/api/search.json?filter_format=product_safety_alert_report_recall&count=%d&fields=title,"
                   "link,description,public_timestamp&q=%s" % (n, quote(query, safe="")), "json")
    for row in connect.rows(answer, "results"):
        yield connect.item(url="https://www.gov.uk" + row["link"], title=row.get("title"), day=row.get("public_timestamp"),
                           description=row.get("description"))


def _recalls_eu(ask, query: str, n: int):
    base, rows = "https://ec.europa.eu/safety-gate-alerts/api/download/weeklyReport/", []
    reports = [(one.findtext("URL") or "").strip() for one in _once(ask, "recalls-eu", base + "list/xml/en", "xml").iter("weeklyReport")]
    if not reports:
        raise ValueError("no reports")
    ended = None
    for url in reports[:REPORTS]:                            # the newest is the first
        number = re.match(re.escape(base) + r"detail/xml/(\d+)\?", url)
        try:
            report = _once(ask, "recalls-eu-" + number.group(1), quote(url, safe=":/?&=,%"), "xml")
        except (connect.Stop, connect.OutOfTime) as stop:    # what the other reports hold stays
            ended = stop
            break
        for one in report.iter("notifications"):
            has = {part.tag: " ".join((part.text or "").split()) for part in one}
            day = "-".join(reversed(has.get("publicationDate", "").split("-")))
            rows.append((" ".join(has.get(name, "") for name in ("product", "name", "category", "description", "brand")), connect.item(
                url=has.get("reference"), title=" - ".join(filter(None, (has.get("product"), has.get("brand"), has.get("name")))), day=day,
                description=" | ".join(filter(None, [
                    "%s: %s" % (has.get("level"), has.get("riskType")), "made in " + (has.get("countryOfOrigin") or "unknown country"),
                    has.get("onlineTrader") and "sold on " + has["onlineTrader"].strip(" /"), has.get("danger")])))))
    yield from _nearest(query, rows)
    if ended is not None:
        raise ended


def _recalls_us(ask, query: str, n: int):
    """Its titles are searched for the exact words, so they go cut to three, and then to two if that gave nothing."""
    for text in connect.shorter(query, (3, 2)):
        rows = connect.rows(_data(ask, "https://www.saferproducts.gov/RestWebServices/Recall?format=json&RecallTitle="
                                  + quote(text, safe=""), "json"))
        for row in sorted(rows, key=lambda row: str(row.get("RecallDate")), reverse=True):
            def names(field: str, key: str = "Name") -> str:
                return ", ".join(str(one.get(key)) for one in row.get(field) or [] if one.get(key))
            yield connect.item(url=row.get("URL"), title=row.get("Title"),
                               day=row.get("RecallDate"), description=" | ".join(filter(None, [
                                   "units: " + (names("Products", "NumberOfUnits") or "?"), "made in " + (
                                       names("ManufacturerCountries", "Country") or "?"), names("Hazards"), names("Injuries")])))
        if rows:
            return


# ---------------------------------------------------------------- trade between countries

_SAME = {"us": "usa", "united states": "usa", "uk": "united kingdom", "vietnam": "viet nam", "south korea": "rep. of korea",
         "russia": "russian federation", "turkey": "türkiye", "czech republic": "czechia", "hong kong": "china, hong kong sar",
         "bolivia": "bolivia (plurinational state of)"}
_HS = re.compile(r"\bHS\s*(\d{6}|\d{4}|\d{2})\b", re.I)


def _countries(names: dict, text: str) -> list[tuple[int, int, str]]:
    """[(place, code, name)] of the countries that a text names, in order; the longest name wins."""
    found, text = [], text.casefold()
    for name in sorted({**names, **_SAME}, key=len, reverse=True):
        for m in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text):
            code = names.get(_SAME.get(name, name))
            if code is not None:
                found.append((m.start(), code, _SAME.get(name, name)))
                text = text[:m.start()] + " " * len(name) + text[m.end():]
    return sorted(found)


def _comtrade(ask, query: str, n: int):
    """One product and one year between a country and another, or the world: "HS 0901 Germany imports from Brazil 2024". The words
    "from" and "to" before a country say which one sells and which one buys, whatever their order."""
    base = "https://comtradeapi.un.org/"
    rows = _once(ask, "un-comtrade", base + "files/v1/app/reference/Reporters.json", "json")["results"]
    names = {str(row["text"]).casefold(): row["reporterCode"] for row in rows if not row.get("entryExpiredDate")}
    code = _HS.search(query).group(1)
    rest = _HS.sub(" ", query)
    named, year = _countries(names, rest), re.search(r"\b(?:19|20)\d\d\b", rest)
    flow = "X" if re.search(r"\bexport", rest, re.I) else "M"
    sides = {side: next((one for one in named if re.search(r"\b(?:%s)\s+(?:the\s+)?$" % before, rest.casefold()[:one[0]])), None)
             for side, before in (("M", "to|into"), ("X", "from"))}
    free = [one for one in named if one not in sides.values()]
    first = sides[flow] or (free.pop(0) if free else None)
    other = sides["M" if flow == "X" else "X"] or (free.pop(0) if free else None)
    if first is None:                                        # "imports from China": who buys is not said
        raise connect.Stop(apis._result("not-found"))
    last, partner = ask.client.env.now().year - 1, other[1:] if other else (0, "the world")
    for period in [int(year.group(0))] if year else [last, last - 1]:
        url = "%spublic/v1/preview/C/A/HS?reporterCode=%d&period=%d&partnerCode=%d&cmdCode=%s&flowCode=%s" % (
            base, first[1], period, partner[0], code, flow)
        given = connect.rows(_data(ask, url, "json"), "data")
        for row in given:
            yield connect.item(url=url, day=str(period), title="HS %s: %s of %s, %s %s, %d" % (
                code, "exports" if flow == "X" else "imports", first[2].title(), "to" if flow == "X" else "from", partner[1].title(),
                period), description="USD %s%s" % (format(round(row["primaryValue"]), ","), ", quantity %s%s" % (
                    format(round(row["qty"]), ","), " (estimated by the UN)" if row.get("isQtyEstimated") else "") if row.get("qty") else ""))
        if given:
            return


# ---------------------------------------------------------------- the list of sources

_VISITOR = "prices as shown to a visitor from where this computer is"


def _shop(name: str, host: str, address, cards, *holds: str) -> connect.Source:
    return _source(name, [host], MORE.get(name, SEARCHES), SHOP_S, functools.partial(_shop_search, address, cards), None, *holds)


def _source(name: str, hosts: list, calls: int, interval: float, search, wants, *holds: str) -> connect.Source:
    entry = {"id": name, "layer": LAYER, "hosts": hosts, "budget": {"max_calls": calls, "min_interval_s": interval}, "good_for": holds}
    module = types.SimpleNamespace(search=search, wants=wants or (lambda _query: True))
    return connect.Source(name, entry, module, (LAYER,))


def _sources() -> list[connect.Source]:
    found = [_shop("aliexpress", "www.aliexpress.com", _aliexpress_address, _aliexpress,
                   "products of sellers in China and elsewhere, one by one, with direct link, price, sold, rating", _VISITOR)]
    for name, site, dollar, where in (("amazon-au", "amazon.com.au", "AUD", "Australia"), ("amazon-uk", "amazon.co.uk", "GBP", "United "
                                      "Kingdom"), ("amazon-us", "amazon.com", "USD", "United States")):
        found.append(_shop(name, "www." + site, functools.partial(_amazon_address, site), functools.partial(_amazon, dollar),
                           "products on sale in %s, with direct link, price, rating" % where, "the words 'best sellers', or 'best sellers "
                           "home garden', give the list of a department", _VISITOR))
    found.append(_shop("made-in-china", "www.made-in-china.com", _made_in_china_address, _made_in_china,
                       "wholesale products of makers in China, with direct link, price, minimum order"))
    found += [
        _source("recalls-au", ["www.productsafety.gov.au"], 4, 1.0, _recalls_au, None, "the latest 100 recalls of products in Australia"),
        _source("recalls-uk", ["www.gov.uk"], 20, 1.0, _recalls_uk, None, "recalls and safety reports of products in the United Kingdom"),
        _source("recalls-eu", ["ec.europa.eu"], 2 * REPORTS, 1.0, _recalls_eu, None,
                "alerts on dangerous products in the European Union (Safety Gate), only those of the latest %d weeks" % REPORTS),
        _source("recalls-us", ["www.saferproducts.gov"], 20, 1.0, _recalls_us, None,
                "recalls of products in the United States (CPSC), with units sold, origin and injuries; one or two words of the title"),
        _source("un-comtrade", ["comtradeapi.un.org"], 20, 5.0, _comtrade, lambda query: _HS.search(query) is not None,
                "official trade between countries, by customs code: write 'HS 0901 Germany imports from Brazil 2024'"),
    ]
    return found


SOURCES = _sources()


def of_shop(shop: str) -> list[str]:
    """The sources of a shop, one for each country: a refusal in one closes them all."""
    return [source.id for source in SOURCES if shop_of(source.entry["hosts"][0]) == shop]


def calls_of(host: str) -> dict[str, int]:
    """{source: the searches that it may make in a run} of the source of this site or, if it has none that is on, of all those of
    its shop."""
    mine = [source for source in SOURCES if source.id in of_shop(shop_of(host)) and source.id not in OFF]
    own = [source for source in mine if ("." + host).endswith(source.entry["hosts"][0].removeprefix("www"))]
    return {source.id: source.entry["budget"]["max_calls"] for source in own or mine}
