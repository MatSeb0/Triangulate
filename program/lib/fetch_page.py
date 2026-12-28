"""Page conversion for fetch: HTML, PDF and plain text to blocks, hidden text, typed dates and page tests.

Pure helpers: nothing here writes a file or opens a connection. A page is untrusted data, so the HTML
reader is one linear scan without recursion, every pattern is fixed, and convert never raises on content.
"""

from __future__ import annotations

import codecs
import html
import json
import re
from collections import deque
from dataclasses import dataclass, field
from datetime import timedelta
from email.utils import parsedate_to_datetime

import captions
import facts
import streamed
import textcache
import urls

DATE_KINDS = ("published", "modified")
UNKNOWN_DATE = {"value": None, "method": "unknown"}

HTML_TYPES = ("text/html", "application/xhtml+xml")
TEXT_TYPES = ("text/plain", "text/markdown", "text/x-markdown")
JSON_TYPES = ("application/json", "text/json")
# Data files, read line by line as they are written: that is how an agent's page reader shows them.
TABLE_TYPES = ("text/csv", "application/csv", "text/tab-separated-values")
XML_TYPES = ("application/xml", "text/xml")
_XML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
# A JSON answer is read to this depth and to this many lines; the rest is left out.
JSON_MAX_DEPTH = 40
JSON_MAX_LINES = 20000
PDF_TYPES = ("application/pdf", "application/x-pdf")
SNIFF_TYPES = ("", "application/octet-stream", "binary/octet-stream")

# Statuses on which a page can be a challenge rather than an answer.
CHALLENGE_STATUSES = (401, 403, 429, 503)

# Structural limits of the reader. They bound work on hostile pages and do not change what a normal
# page yields: a page deeper than MAX_DEPTH or with more than MAX_TAGS tags has the excess treated as
# hidden text (kept for the scan, never cached).
MAX_TAGS = 400000
MAX_DEPTH = 4096
MAX_NAME_CHARS = 64
MAX_ATTRS = 64
MAX_ATTR_CHARS = 8192
MAX_FIELD_CHARS = 2000
MAX_LINK_CHARS = 4000
MAX_JSONLD_CHARS = 1048576
MAX_JSONLD_NODES = 20000
IMPLIED_SCAN = 64
SNIFF_BYTES = 1024
CHALLENGE_SCAN_BYTES = 65536
TIME_TEXT_CHARS = 200
DATE_VALUE_CHARS = 100
VISIBLE_DATE_BLOCKS = 40
VISIBLE_DATE_SPAN = 60
VISIBLE_DATE_LINE_CHARS = 200
VISIBLE_DATE_GAP = 15
DATE_SLACK_DAYS = 1

VOID_TAGS = frozenset((
    "area", "base", "basefont", "bgsound", "br", "col", "embed", "frame", "hr", "img", "input", "keygen",
    "link", "meta", "param", "source", "track", "wbr"))
# Elements whose content is not markup: it runs to the matching end tag.
RAWTEXT_TAGS = ("script", "style", "noscript", "iframe", "noembed", "noframes", "textarea", "title")
# The end tag must be followed by HTML whitespace, '/' or '>': '</scripts>' does not end a script.
_RAWTEXT_END = {name: re.compile("</" + name + "(?=[\t\n\f\r />])", re.IGNORECASE) for name in RAWTEXT_TAGS}
# Elements that start and end a block of text.
BLOCK_TAGS = frozenset((
    "address", "article", "aside", "blockquote", "body", "caption", "center", "dd", "details", "dialog", "dir",
    "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6",
    "head", "header", "hgroup", "hr", "html", "legend", "li", "listing", "main", "menu", "nav", "ol", "p", "pre",
    "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul"))
# Table boundaries that end a row block; cells inside a row are joined into one block.
ROW_BOUNDARY_TAGS = frozenset(("tr", "table", "thead", "tbody", "tfoot", "caption"))
CELL_TAGS = frozenset(("td", "th"))
HEADING_TAGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
LIST_TAGS = frozenset(("ul", "ol", "dl", "menu", "dir"))
ITEM_TAGS = frozenset(("li", "dd", "dt"))
# Elements whose visible text counts as page content (not navigation or chrome) for the app-shell test.
CONTENT_TAGS = frozenset(("p", "li", "dd", "td", "th", "pre", "blockquote", "article", "main"))
# A start tag of one of these closes an open paragraph.
P_CLOSERS = frozenset((
    "address", "article", "aside", "blockquote", "center", "details", "dialog", "dir", "div", "dl", "fieldset",
    "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hgroup", "hr",
    "main", "menu", "nav", "ol", "p", "pre", "section", "summary", "table", "ul"))
FOREIGN_TAGS = frozenset(("svg", "math"))
# Elements that HTML parsing treats as special: an end tag of an ordinary element never closes one, and
# the implied end of a list item stops at one (other than address, div and p).
SPECIAL_TAGS = frozenset((
    "address", "applet", "article", "aside", "blockquote", "body", "button", "caption", "center", "colgroup",
    "dd", "details", "dir", "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "frameset",
    "h1", "h2", "h3", "h4", "h5", "h6", "head", "header", "hgroup", "html", "li", "listing", "main", "marquee",
    "menu", "nav", "object", "ol", "p", "pre", "search", "section", "select", "summary", "table", "tbody", "td",
    "template", "tfoot", "th", "thead", "tr", "ul", "xmp"))
# Elements that bound the scope in which an end tag looks for its element, in general and for table parts.
SCOPE_TAGS = frozenset(("applet", "caption", "html", "table", "td", "th", "marquee", "object", "template"))
TABLE_SCOPE_TAGS = frozenset(("html", "table", "template"))
TABLE_PART_TAGS = frozenset(("table", "tbody", "thead", "tfoot", "tr", "td", "th", "caption"))
# End tags that never close anything: content after them still belongs to the open elements.
INERT_END_TAGS = frozenset(("body", "html"))
# A superscript that opens with a number, signed or not: an exponent or the number of a note.
_SUPERSCRIPT = re.compile("[-+\u2212\u2013]?\\d")
_SIGN = re.compile("\\s*[-+\u2212\u2013]\\s*")
# A figure, also with the mark that closes its sentence or clause, where a note number would read as decimals.
_FIGURE_END = re.compile(r"\d[.,:]?\Z")
_ITEM_STOPS = SPECIAL_TAGS - frozenset(("address", "div", "p", "li"))
_DEF_STOPS = SPECIAL_TAGS - frozenset(("address", "div", "p", "dd", "dt"))

# App-shell markers: a root container that the page's scripts fill, left empty in the served markup.
ROOT_IDS = frozenset(("root", "app", "__next", "__nuxt", "___gatsby", "app-root", "application", "main-app"))
ROOT_TAGS = frozenset(("app-root",))
NOSCRIPT_PHRASES = (
    "enable javascript", "javascript is required", "javascript is disabled", "requires javascript",
    "turn on javascript", "javascript must be enabled", "activate javascript", "javascript enabled",
    "habilita javascript", "activa javascript", "activez javascript", "javascript aktivieren")

# Challenge markers: generic words of challenge pages and CAPTCHAs; no site or vendor names.
CHALLENGE_PHRASES = (
    "captcha", "verify you are human", "verify that you are human", "verifying you are human",
    "are you a robot", "not a robot", "are you human", "checking your browser", "checking if the site connection",
    "just a moment", "enable javascript and cookies to continue", "human verification", "bot verification",
    "press and hold", "unusual traffic from your", "security check to access")
CHALLENGE_HEADER_VALUE = "challenge"
# A page with more text than this is an article, whatever it says about signing in.
ARTICLE_CHARS = 2000
# More than the abstract of a study with its references, and less than most whole studies.
ABSTRACT_CHARS = 40000
# Challenges that come with status 200. Articles write about challenges and ordinary pages protect their
# forms, so a mark in the markup is needed and a sentence that is the title, or opens one of the first lines.
CHALLENGE_SENTENCES = (
    "verify you are human", "verify that you are human", "verifying you are human", "checking your browser",
    "checking if the site connection", "enable javascript and cookies to continue", "human verification",
    "bot verification", "security check to access", "complete the captcha", "solve the captcha", "solve this captcha",
    "enter the characters you see", "our systems have detected unusual traffic from your",
    "verifica que eres humano", "demuestra que no eres un robot", "v\u00e9rifiez que vous \u00eates humain",
    "best\u00e4tigen sie, dass sie ein mensch sind")
CHALLENGE_TITLES = CHALLENGE_SENTENCES + ("just a moment", "are you a robot", "are you human")
CHALLENGE_FIRST_BLOCKS = 3
_CHALLENGE_MARK = re.compile(r"captcha|challenge[-_](?:form|platform|running|stage|error|page|container|body|wrapper)")
_CHALLENGE_LINE = re.compile(r"\W*(?:please )?(?:%s)" % "|".join(map(re.escape, CHALLENGE_SENTENCES)))
_CHALLENGE_TITLE = re.compile(r"\W*(?:please )?(?:%s)(?: to continue| before accessing \S+)?\W*(?:\Z|[|\u2013\u2014-] )"
                              % "|".join(map(re.escape, CHALLENGE_TITLES)))
# A check without a word, which a script solves and sends by itself: a page with no more text than this, where nobody sees a field, one
# waits empty for the solution and another names the challenge.
CHALLENGE_BARE_CHARS = 200
_SOLUTION_FIELD = re.compile(r"(?:\A|.*[-_])(?:solution|answer|response|proof)(?:[-_]|\Z)")
# A page that holds a cookie notice and less than this much other text gave no document.
NOTICE_REST_CHARS = 200
_NOTICE_TEXT = re.compile(
    r"\bcookies?\b|\bconsent|legitimate interest|\bour (?:\d+ )?partners\b|personal data|your privacy|\btrack(?:er|ing)"
    r"|datos personales|nuestros (?:\d+ )?socios|consentimiento|tu privacidad|su privacidad"
    r"|donn\u00e9es personnelles|nos (?:\d+ )?partenaires|consentement|personenbezogene|einwilligung")
# The whole label of a button of a notice.
_NOTICE_BUTTON = re.compile(
    r"(?:i )?(?:accept|allow|agree|reject|refuse|decline|deny)(?: to)?(?: all)?(?: cookies)?(?: and (?:continue|close))?"
    r"|manage (?:my )?(?:options|preferences|choices|cookies)|(?:cookie|privacy) settings|(?:only|strictly) necessary(?: cookies)?"
    r"|(?:aceptar|rechazar|aceitar|rejeitar|accetta|rifiuta)(?: (?:todo|todas|todos|tudo|tutto|tutti))?(?: las| os)?(?: cookies)?"
    r"(?: y continuar| e continuar)?|configurar(?: cookies)?|tout accepter|tout refuser|(?:accepter|refuser)(?: tout)?"
    r"(?: et continuer)?|continuer sans accepter|(?:alle(?: cookies)? )?(?:akzeptieren|ablehnen|zulassen)(?: und weiter)?"
    r"|zustimmen(?: und weiter)?|einverstanden|(?:alles )?(?:accepteren|weigeren)|akkoord")
# Signs that a page may stand before a login, a payment or a subscription: the archive is never asked past
# one, so the lists are wide on purpose. No letter may come before a sign.
_ACCESS_SIGN = re.compile(r"(?<![^\W\d_])(?:"
    r"log[ _-]?(?:in|on)(?![^\W\d_])|sign[ _-]?(?:in|on|up)(?![^\W\d_])|register(?![^\W\d_])|registration|my account"
    r"|members?(?:hip|[ -]only| area)|log[ -]?g?a in|logg inn|log ind|password|paywall|premium|free trial"
    r"|pay(?:ment|ing)?(?![^\W\d_])|paid(?![^\W\d_])|purchase|buy now|unlock|subscri|resubscri"
    r"|inici\w* (?:de )?sesi\u00f3n|acced|ingres[ae]r?(?![^\W\d_])|identif\u00edcate|reg\u00edstr|registr|mi cuenta|contrase\u00f1a"
    r"|suscr|pag(?:ar|o|ue|os|amento)(?![^\W\d_])|socios"
    r"|iniciar sess\u00e3o|entrar|fazer login|cadastr|minha conta|senha|assin[ae]|subscrev"
    r"|se connecter|connect(?:ez-vous|e-toi)|connexion|s[\u2019']identifier|s[\u2019']inscrire|mon compte|mot de passe|r\u00e9serv\u00e9 aux"
    r"|abonn|abos?(?![^\W\d_])|(?:digital|online|jahres|monats|probe|pur|plus|print)abos?(?![^\W\d_])|payant|payer|paiement"
    r"|anmeld|melde\w* (?:sie sich|dich) an|einlog|eingeloggt|registrier|mein konto|passwort|kennwort|bezahl|zahlen|kostenpflichtig|kaufen"
    r"|accesso|area riservata|abbon|a pagamento|inlog|aanmeld|mijn account|wachtwoord|betaal"
    r"|zalog|logowan|prenumer|abonament|subskryp|has\u0142o|p\u0159ihl\u00e1|p\u0159edplat|prihl\u00e1s|predplat|bejelentkez|el\u0151fizet"
    r"|kirjaudu|tilaa|autentific|conectare|giri\u015f|oturum|abone|\u00fcye|masuk|berlangganan|\u0111\u0103ng nh\u1eadp"
    r"|\u0432\u043e\u0439\u0442\u0438|\u0432\u0445\u043e\u0434|\u0440\u0435\u0433\u0438\u0441\u0442\u0440|\u043f\u043e\u0434\u043f\u0438\u0441|\u043f\u0456\u0434\u043f\u0438\u0441|\u0443\u0432\u0456\u0439\u0442\u0438"
    r"|\u03c3\u03cd\u03bd\u03b4\u03b5\u03c3\u03b7|\u03c3\u03c5\u03bd\u03b4\u03c1\u03bf\u03bc)"
    r"|\u30ed\u30b0\u30a4\u30f3|\u30b5\u30a4\u30f3\u30a4\u30f3|\u4f1a\u54e1|\u8cfc\u8aad|\u6709\u6599|\u767b\u5f55|\u767b\u9304|\u767b\u5165|\u8ba2\u9605|\u8a02\u95b1|\u4ed8\u8d39|\u4ed8\u8cbb|\u4f1a\u5458|\u6703\u54e1"
    r"|\ub85c\uadf8\uc778|\uad6c\ub3c5|\uc720\ub8cc|\u062a\u0633\u062c\u064a\u0644 \u0627\u0644\u062f\u062e\u0648\u0644|\u0627\u0634\u062a\u0631\u0627\u0643|\u05d4\u05ea\u05d7\u05d1\u05e8|\u05de\u05e0\u05d5\u05d9"
    r"|[$\u20ac\u00a3\u00a5\u20b9\u20bd\u20a9\u20aa\u20ba\u20b4\u20ab\u0e3f]\s?\d|\d\s?[$\u20ac\u00a3\u00a5\u20b9\u20bd\u20a9\u20aa\u20ba\u20b4\u20ab\u0e3f\u5143\u5186]"
    r"|\d\s?(?:euros?|eur|usd|gbp|chf|dollars?|d\u00f3lares|pesos|reais|kr|z\u0142|pln|k\u010d|czk|sek|nok|dkk|ft|huf|lei|ron|tl|\u0440\u0443\u0431)(?![^\W\d_])"
    r"|(?<![^\W\d_])(?:eur|usd|gbp|chf|ars|brl|mxn|sek|nok|dkk|pln)\s?\d")
# A front page asks for a login or a payment when an access sign is left on it that is not recognisably a menu, a footer,
# a newsletter, a price or a headline. Lists of requests let real ones through, so the
# lists below name what is harmless; what they do not know leaves the page in doubt.
_EXTRA_SIGN = re.compile(r"(?<![^\W\d_])(?:registered|logged[ -]in|signed[ -]in|soci[oa]?s?|s\u00f3cios?|membres?"
    r"|membr[oi]s?|mitglied\w*|accounts?|\w*konto|\w*kontos|(?:una|tu|su|mi) cuenta|(?:un|votre"
    r"|mon) compte|(?:uma|sua|minha) conta|loggen|angemeldet|log back in"
    r"|\u0432\u043e\u0439\u0434\u0438\u0442\u0435|\u0430\u0432\u0442\u043e\u0440\u0438\u0437\w+"
    r"|\u0443\u0432\u0456\u0439\u0434\u0456\u0442\u044c"
    r"|\u0430\u0431\u043e\u043d\u0435\u043d\u0442\w*|abonent\w*"
    r"|\u03c3\u03c5\u03bd\u03b4\u03b5\u03b8\w+|abonad[oa]s?|registad[oa]s?|registrad[oa]s?"
    r"|registrat[oi]|enregistr\u00e9e?s?|connect\u00e9e?s?|inscri\w+|iscri\w+)(?![^\W\d_])"
    r"|\u6ce8\u518c|\u8a3b\u518a|\u8d26\u53f7|\u5e33\u865f|\u5e10\u53f7|\u8d26\u6237|\u5e10\u6237|\u5e33\u6236"
    r"|\u6e38\u5ba2|\u904a\u5ba2|\u626b\u7801|\u6383\u78bc|\u5bc6\u7801|\u5bc6\u78bc|\u8ba2\u6237|\u8a02\u6236"
    r"|(?<![^\W\d_])vip(?![^\W\d_])|\u8d2d\u4e70|\u8cfc\u8cb7|\u652f\u4ed8")
# Words that say that the content is closed, with or without an access sign.
_GATE = re.compile(r"(?<![^\W\d_])(?:"
    r"(?:free|remaining|more|complimentary) (?:articles?|stories|story|views|reads)|(?:article|story|reading|monthly"
    r"|free) limit"
    r"|day pass|pas[es] di[a\u00e1]rio|passe? di\u00e1rio|tagespass|pass journ\u00e9e|d\u00e9bloqu\w+|desbloqu\w+"
    r"|sblocc\w+|entsperr\w+|freischalt\w+"
    r"|you(?:[\u2019']ve| have)(?: \w+){0,2} (?:read|used|reached|run out|hit)|\d+[ -]day (?:trial|pass)"
    r"|trial (?:period|offer)|access denied|not authori[sz]ed"
    r"|(?:ya )?(?:le\u00edste|has le\u00eddo|agotaste|has agotado|alcanzaste|has alcanzado|llegaste al)|(?:prueba"
    r"|suscripci\u00f3n) gratuita|prueba gratis"
    r"|sie haben(?: \w+){0,6} (?:gelesen|erreicht|aufgebraucht|verbraucht)|probe(?:abo|monat|zeit|phase)\w*"
    r"|vous avez(?: \w+){0,2} (?:lu|atteint|\u00e9puis\u00e9|utilis\u00e9|consult\u00e9)|il vous reste|essai gratuit"
    r"|(?:devez|devoir|faut|merci d[\u2019']) \u00eatre connect\w+|acc\u00e8s refus\u00e9"
    r"|voc\u00ea(?: j\u00e1)? (?:leu|atingiu|usou|esgotou)|(?:teste|per\u00edodo) (?:gr\u00e1tis|gratuito|de teste)"
    r"|hai(?: gi\u00e0)? (?:letto|raggiunto|esaurito|usato)|prova gratuita|acceso denegado|accesso negato"
    r"|acesso negado"
    r"|unlimited|(?:session|subscription|access|trial|membership|pass)(?: \w+){0,2} (?:expired|ended)|(?:keep"
    r"|continue|finish|resume) reading"
    r"|to (?:read|continue|view|access|unlock|see|watch) (?:this(?! (?:week|weekend|month|year|summer|winter|spring"
    r"|autumn))|it|more|all|(?:the|our) (?:full|rest|whole|complete|article|story|content|page|post))"
    r"|(?:this|these|our|the full|the rest of the|full) (?:articles?|stor(?:y|ies)|contents?|posts?|pages?|texts?"
    r"|sections?)(?: \w+){0,4}? (?:available|reserved|restricted|limited|locked|only|exclusive)"
    r"|(?:exclusive|reserved|restricted|only) (?:to|for) (?:our |paying |registered |logged)|(?:full|complete"
    r"|digital|all) access"
    r"|(?:seguir|sigue|segu\u00ed|continuar|contin\u00faa) leyendo|para (?:leer|ver|acceder a"
    r"|desbloquear) (?:est[ea]|esa|ese|el resto|el (?:art\u00edculo|contenido|texto)|la (?:nota|noticia)|m\u00e1s"
    r"|todo)"
    r"|(?:art\u00edculos?|notas?|noticias|lecturas) (?:gratis|gratuit[oa]s?)"
    r"|l\u00edmite (?:mensual )?de (?:art\u00edculos|notas|noticias|lecturas)|ilimitad[oa]s?"
    r"|(?:sesi\u00f3n|suscripci\u00f3n|acceso|prueba)(?: \w+){0,2} (?:caducad|expir|vencid|venci\u00f3|caduc\u00f3"
    r"|terminad)\w*|exclusiv[oa]s? para"
    r"|(?:contenido|art\u00edculo|nota)(?: \w+)? (?:de pago|exclusiv[oa]|restringid[oa]|bloquead[oa]|cerrad[oa])"
    r"|(?:solo|s\u00f3lo|\u00fanicamente) para (?:suscr|soci|usuari|lector|registr|abonad)\w*"
    r"|acceso (?:completo|total|exclusivo|restringido|digital)"
    r"|weiterlesen|weiterzulesen|um (?:dies\w*|den|das|die|alle\w*|mehr|hier) [^.!?|]{0,60}?(?:lesen|sehen|ansehen"
    r"|anzusehen)(?![^\W\d_])|(?:freien?|kostenlosen?|gratis)[ -]?(?:artikeln?|beitr\u00e4gen?)"
    r"|(?:limit|kontingent) (?:an|f\u00fcr|von)|unbegrenzt\w*|(?:sitzung|abo|abonnement|zugang"
    r"|testphase)(?: \w+){0,2} abgelaufen|eingeloggt|vorbehalten"
    r"|(?:nur|exklusiv|ausschlie\u00dflich) (?:f\u00fcr|mit) (?:unsere |ein\w* )?(?:abo|mitglied|registr|angemeld"
    r"|kund|plus|premium|digital|leser|nutzer)\w*|(?:voll\w*|digital\w*|ganz\w*) (?:zugriff|zugang)|(?:inhalt"
    r"|artikel|beitrag|seite)(?: \w+){0,2} gesperrt|(?:bezahl|plus|premium)[ -]?(?:inhalte?|artikel)"
    r"|(?:poursuivre|continuer|reprendre) (?:la|votre|ma|\u00e0|cette) (?:lecture|lire)|lire la suite|pour (?:lire"
    r"|voir|acc\u00e9der \u00e0|d\u00e9bloquer) (?:cet|cette|ce|la suite|la totalit\u00e9|l[\u2019']article"
    r"|le contenu)"
    r"|articles? (?:gratuits?|offerts?|payants?|r\u00e9serv\u00e9s?|exclusifs?)|limite (?:d[\u2019']articles"
    r"|mensuelle)|illimit\u00e9e?s?|(?:session|abonnement|acc\u00e8s)(?: \w+){0,3} expir\u00e9e?"
    r"|(?:r\u00e9serv\u00e9e?s?|exclusivement|uniquement) (?:\u00e0|aux?|pour)|acc\u00e8s (?:complet|int\u00e9gral"
    r"|r\u00e9serv\u00e9|restreint|num\u00e9rique)|contenus? (?:payants?|exclusifs?|verrouill\u00e9s?"
    r"|r\u00e9serv\u00e9s?)"
    r"|continua(?:re)? (?:a leggere|la lettura)|per (?:leggere|vedere|accedere a|sbloccare) (?:quest|il resto|tutt"
    r"|il contenuto|l[\u2019'])\w*|articoli gratuiti|limite (?:di articoli|mensile)"
    r"|illimitat[oaie]|(?:sessione|abbonamento|accesso)(?: \w+){0,2} scadut[oa]|riservat[oaie] (?:a|ai|agli|alle)"
    r"|solo per (?:gli|i|le)? ?(?:abbon|utent|soc|iscritt|lettor)\w*"
    r"|accesso (?:completo|riservato|illimitato)|contenut[oi] (?:esclusiv|bloccat|riservat|a pagamento|premium)\w*"
    r"|continu(?:ar|e) (?:lendo|a ler|a leitura)|para (?:ler|ver|acessar|aceder a|desbloquear) (?:est[ea]|esse|essa"
    r"|o (?:artigo|conte\u00fado|texto|resto)|a (?:mat\u00e9ria|not\u00edcia|\u00edntegra)|mais)"
    r"|(?:artigos|mat\u00e9rias|not\u00edcias) (?:gr\u00e1tis|gratuit[oa]s)|limite (?:mensal )?de (?:artigos"
    r"|mat\u00e9rias|not\u00edcias)|(?:sess\u00e3o|assinatura|acesso)(?: \w+){0,2} (?:expir|terminou|encerr)\w*"
    r"|(?:s\u00f3|apenas|somente|exclusiv[oa]s?) para (?:assin|s\u00f3ci|usu\u00e1ri|utilizad|leitor|cadastr"
    r"|quem)\w*|acesso (?:completo|total|restrito|exclusivo|digital)|conte\u00fados? (?:exclusiv|fechad|restrit|pag"
    r"|bloquead)[oa]s?)"
    r"|[\u540e\u5f8c](?:\u5373\u53ef|\u4fbf\u53ef|\u53ef\u4ee5|\u624d\u53ef\u4ee5?|\u65b9\u53ef|\u53ef|\u624d\u80fd"
    r"|\u518d)?(?:\u514d\u8d39|\u514d\u8cbb|\u7ee7\u7eed|\u7e7c\u7e8c)?(?:\u53ef\u89c1|\u53ef\u898b|\u9605\u8bfb"
    r"|\u95b1\u8b80|\u67e5\u770b|\u6d4f\u89c8|\u700f\u89bd|\u89c2\u770b|\u89c0\u770b)"
    r"|(?:\u767b\u5f55|\u767b\u9304|\u767b\u5165|\u6ce8\u518c|\u8a3b\u518a|\u4f1a\u5458|\u6703\u54e1|\u4ed8\u8d39"
    r"|\u4ed8\u8cbb|\u8ba2\u9605|\u8a02\u95b1)(?:\u8005|\u7528\u6237|\u7528\u6236)?(?:\u624d\u80fd|\u624d\u53ef"
    r"|\u5373\u53ef|\u65b9\u53ef|\u53ef\u89c1|\u53ef\u898b|\u53ef\u8bfb|\u53ef\u770b|\u4e13\u4eab|\u5c08\u4eab"
    r"|\u4e13\u5c5e|\u5c08\u5c6c|\u9650\u5b9a)"
    r"|(?:\u65e0\u6cd5|\u7121\u6cd5|\u4e0d\u80fd|\u672a\u80fd)(?:\u67e5\u770b|\u6d4f\u89c8|\u700f\u89bd|\u9605\u8bfb"
    r"|\u95b1\u8b80|\u8bbf\u95ee|\u8a2a\u554f|\u89c2\u770b|\u89c0\u770b)|(?:\u4ec5|\u50c5|\u53ea)(?:\u9650"
    r"|\u4f9b(?!\u53c2\u8003|\u53c3\u8003)|\u5bf9|\u5c0d|\u5411)|(?:\u5269\u4f59|\u5269\u9918).{0,6}(?:\u7bc7|\u6b21"
    r"|\u9605\u8bfb|\u95b1\u8b80)|\u8bd5\u8bfb|\u8a66\u8b80|\u6743\u9650|\u6b0a\u9650|(?:\u989d\u5ea6|\u984d\u5ea6"
    r"|\u6b21\u6570|\u6b21\u6578)|\u5df2\u7528\u5b8c|\u89e3\u9501|\u89e3\u9396|\u5df2\u8fc7\u671f|\u5df2\u904e\u671f"
    r"|\u5df2\u5230\u671f"
    r"|(?:\u4ed8\u8d39|\u4ed8\u8cbb|\u6536\u8d39|\u6536\u8cbb|\u4f1a\u5458|\u6703\u54e1)(?:\u5185\u5bb9|\u5167\u5bb9"
    r"|\u6587\u7ae0|\u9605\u8bfb|\u95b1\u8b80)|(?:\u7ee7\u7eed|\u7e7c\u7e8c)(?:\u9605\u8bfb|\u95b1\u8b80)"
    r"|(?:\u9605\u8bfb|\u95b1\u8b80|\u67e5\u770b)(?:\u5168\u6587|\u5b8c\u6574|\u5269)|(?:\u672c\u6587|\u6b64\u6587"
    r"|\u5185\u5bb9|\u5167\u5bb9)(?:\u5df2|\u88ab)(?:\u9690\u85cf|\u96b1\u85cf|\u9501|\u9396)")
# A word for what a page holds and one for the terms of seeing it, in one sentence, say the same as a gate.
_CONTENT_WORD = re.compile(r"(?<![^\W\d_])(?:read|reading|articles?|stor(?:y|ies)|contents?|texts?|journalism|leer"
    r"|lee|lees|le\u00e9|le\u00eddo|leyendo|lecturas?|art\u00edculos?|contenidos?|notas?"
    r"|noticias|periodismo"
    r"|lesen|lies|liest|texten?|artikeln?|inhalten?|beitrag|beitr\u00e4gen?|journalismus|lire|lisez|lectures?"
    r"|contenus?|textes?|d\u00e9couvrir|journalisme"
    r"|ler|leia|leituras?|artigos?|conte\u00fados?|mat\u00e9rias?|textos?|reportage(?:m|ns)|jornalismo|leggere|leggi"
    r"|lettur[ae]|articol[oi]|contenut[oi]|test[oi]|giornalismo)(?![^\W\d_])"
    r"|\u6587\u7ae0|\u5185\u5bb9|\u5167\u5bb9|\u5168\u6587|\u6b63\u6587|\u9605\u8bfb|\u95b1\u8b80|\u6d4f\u89c8"
    r"|\u700f\u89bd|\u67e5\u770b|\u5168\u7ad9")
_TERMS = re.compile(r"(?<![^\W\d_])(?:trial|accounts?|support (?:us|our|local|independent|quality)|everything we"
    r"|allowance|quota|remaining|requires?|required|without (?:limits?|restrictions?)|ad-free"
    r"|(?:una|tu|su) cuenta|apoy[a\u00e1e]|sin (?:l\u00edmites?|restricciones)|requiere|restan|quedan|todo el"
    r"|l\u00edmite"
    r"|\w*konto|ohne (?:einschr\u00e4nkung\w*|limit\w*|werbung)|unterst\u00fctz\w+|testen|ben\u00f6tig\w+"
    r"|erforderlich|werbefrei"
    r"|reste|restants?|(?:un|votre) compte|soutene[zr]|sans (?:limites?|restrictions?)|gratuitement"
    r"|int\u00e9gralit\u00e9|essai|n\u00e9cessite|requis\w*|limite"
    r"|(?:uma|sua) conta|apoie|sem limites?|restam|gratuitamente|torne-se|sostien[ei]|senza limiti|restano"
    r"|diventa)(?![^\W\d_])"
    r"|\u514d\u8d39|\u514d\u8cbb|\u989d\u5ea6|\u984d\u5ea6|\u8bd5\u7528|\u8a66\u7528|\u5f00\u901a|\u958b\u901a"
    r"|\u652f\u6301\u6211\u4eec|\u652f\u6301\u6211\u5011|\u65e0\u9650|\u7121\u9650|\u7545[\u8bfb\u4eab]"
    r"|\u66a2[\u8b80\u4eab]|\u4f1a\u5458|\u6703\u54e1")
# What the name of a link to an article says, and no request.
_READ_ON = re.compile(r"(?:(?:continue|keep) reading|read (?:more|on|the full (?:article|story))|(?:seguir|sigue"
    r"|continuar) leyendo|weiterlesen|zum weiterlesen"
    r"|(?:lire la suite|continuer la lecture)|continua a leggere|continu(?:ar|e) lendo|(?:\u7ee7\u7eed"
    r"|\u7e7c\u7e8c)(?:\u9605\u8bfb|\u95b1\u8b80)|(?:\u9605\u8bfb|\u95b1\u8b80|\u67e5\u770b)\u5168\u6587)(?=\W|\Z)")
_MENU = re.compile(r"(?:"
    r"(?:log|sign)[ -]?(?:in|on|up|out|off)(?: (?:to|into) (?:your|my) account)?|(?:my |your )?(?:account|profile)"
    r"|register(?: now| free)?|registration"
    r"|join(?: now| us| free)?|subscribe(?: now| today)?|subscriptions?|subscribers?|(?:members?"
    r"|subscribers?) (?:area|login|log in|sign in)|members?|membership"
    r"|create (?:an |a )?(?:free )?account"
    r"|inici(?:ar?|o de) sesi\u00f3n|ingres(?:ar?|e)|acced(?:er?|a)|acceso|entrar|reg\u00edstr(?:ate|ese)"
    r"|registr(?:arse|ate|ar|o)|suscr\u00edb(?:ete|ase)|suscrib(?:irse|ite|ir|irme)"
    r"|suscripci(?:\u00f3n|ones)|suscriptores|(?:mi|crear|crear una|crea tu) cuenta|mi perfil|identif\u00edcate"
    r"|(?:hazte )?soci[oa]s?"
    r"|iniciar sess\u00e3o|(?:fazer|fa\u00e7a) login|cadastr(?:e-se|o|ar)|regist(?:e-se|ar|o)|(?:criar|minha) conta"
    r"|assin(?:e|ar|aturas?|antes?)(?: j\u00e1| agora)?|subscrever"
    r"|se connecter|connexion|connectez-vous|s[\u2019']identifier|s[\u2019']inscrire|inscri(?:ption|vez-vous)|(?:mon"
    r"|cr\u00e9er un|cr\u00e9er mon) compte|s[\u2019']abonner|abonnez-vous"
    r"|abonnements?|je m[\u2019']abonne|espace (?:abonn\u00e9s?|client|membres?)"
    r"|accedi|accesso|registra(?:ti|zione)|abbona(?:ti|mento|menti)|area (?:riservata|personale|clienti|utente)"
    r"|il mio account"
    r"|(?:jetzt )?(?:anmelden|einloggen|registrieren|abonnieren)|anmeldung|registrierung|ausloggen|abmelden"
    r"|(?:mein )?konto(?: erstellen)?|abos?|abonnement|abo-?shop|mein abo|mitglied werden"
    r")(?![^\W\d_])|(?:\u7acb\u5373|\u514d\u8d39|\u514d\u8cbb|\u7528\u6237|\u7528\u6236|\u4f1a\u5458|\u6703\u54e1"
    r"|\u9a6c\u4e0a|\u99ac\u4e0a)?(?:\u767b\u5f55|\u767b\u9304|\u767b\u5165|\u6ce8\u518c|\u8a3b\u518a|\u8ba2\u9605"
    r"|\u8a02\u95b1)|\u4f1a\u5458\u4e2d\u5fc3|\u6703\u54e1\u4e2d\u5fc3|\u4f1a\u5458|\u6703\u54e1"
    r"|\u6211\u7684(?:\u8d26\u6237|\u5e10\u6237|\u5e33\u6236|\u8d26\u53f7|\u8ba2\u9605)|\u4e2a\u4eba\u4e2d\u5fc3"
    r"|\u500b\u4eba\u4e2d\u5fc3"
    r"|(?:or|and|oder|und|ou|et|or|y|e|o)(?![^\W\d_])|\u6216|[\s/,.!>\u00bb\u203a&+:-]")
_POLITE_LINK = re.compile(r"[\[\u3010]?(?:\u8bf7|\u8acb)(?:\u767b\u5f55|\u767b\u9304|\u767b\u5165)[\]\u3011]?"
    r"|please (?:log|sign) in|premium")
_GREETING = re.compile(r"(?:hello|hi|welcome|guest|hola|bienvenid[oa]s?|invitado|ol\u00e1|bem-vindo|visitante"
    r"|bonjour|bienvenue|ciao|benvenuto|hallo|willkommen|gast"
    r"|or|and|oder|und|ou|et|y|e|o)(?![^\W\d_])|\u60a8\u597d|\u4f60\u597d|\u6b22\u8fce(?:\u60a8|\u5149\u4e34"
    r"|\u6765\u5230)?|\u6b61\u8fce(?:\u60a8|\u5149\u81e8|\u4f86\u5230)?|\u6216|[\W\d_]")
_LEGAL = re.compile(r"all rights reserved|(?:todos los )?derechos reservados|todos os direitos reservados"
    r"|tous droits r\u00e9serv\u00e9s|tutti i diritti (?:sono )?riservati|alle rechte vorbehalten"
    r"|registered (?:in (?:england|scotland|wales|ireland|the uk)(?: and wales)?|office|charity|company|trade ?mark"
    r"|number|address)|(?:company|charity) registration(?: (?:number|no))?"
    r"|registro mercantil|marca registrada|registro (?:nacional )?de la propiedad intelectual"
    r"|marque d\u00e9pos\u00e9e|marchio registrato|registr(?:azione|o) (?:del )?tribunale|registrazione tribunale"
    r"|(?:follow|contact|about) us|our (?:team|history|services|partners)|most read|s\u00edguenos|seguinos"
    r"|nuestro equipo|cont\u00e1ctenos|siga-nos|nossa equipe"
    r"|suivez-nous|contactez-nous|notre \u00e9quipe|seguici|contattaci|il nostro team|folgen sie uns|unser team"
    r"|\u00fcber uns|\u5173\u6ce8\u6211\u4eec|\u95dc\u6ce8\u6211\u5011|\u8054\u7cfb\u6211\u4eec"
    r"|\u806f\u7e6b\u6211\u5011"
    r"|\u7248\u6743\u6240\u6709|\u7248\u6b0a\u6240\u6709|\u4fdd\u7559\u6240\u6709\u6743\u5229"
    r"|\u4fdd\u7559\u6240\u6709\u6b0a\u5229|\u6ce8\u518c\u5546\u6807|\u8a3b\u518a\u5546\u6a19"
    r"|\u6ce8\u518c\u5730\u5740|\u8a3b\u518a\u5730\u5740|\u6ce8\u518c\u53f7|\u6ce8\u518c\u8d44\u672c")
# Words that hold a sign and are none: the states of a union, the wages of a trade.
_NO_SIGN = re.compile(r"(?:\u5de5\u4f1a|\u5de5\u6703)(?:\u4f1a\u5458|\u6703\u54e1)"
    r"|[\u4f1a\u6703][\u5458\u54e1](?:[\u56fd\u570b\u5dde]|\u5355\u4f4d|\u55ae\u4f4d|\u5927\u4f1a"
    r"|\u5927\u6703|\u4ee3\u8868)|pay (?:offer|rise|deal|gap|cuts?|talks?|disputes?|freeze)"
    r"|member (?:states?|countr(?:y|ies))")
_NEWSLETTER = re.compile(r"newsletters?|podcasts?|(?<![^\W\d_])rss(?![^\W\d_])|bolet\u00edn|boletines|boletim"
    r"|infolettre|lettre d[\u2019']information|rundbrief|notiziario|\u7535\u5b50\u62a5"
    r"|\u96fb\u5b50\u5831|\u90ae\u4ef6|\u90f5\u4ef6|\u901a\u8baf|\u901a\u8a0a")
_SIGN_UP = re.compile(r"(?<![^\W\d_])(?:subscri|inscri|suscr|subscrev|assin|abonn|abbon|regist|reg\u00edstr|iscri"
    r"|cadastr|anmeld)\w*|sign up|melden sie sich|\u8ba2\u9605|\u8a02\u95b1|\u6ce8\u518c"
    r"|\u8a3b\u518a")
_PURPOSE = re.compile(r"(?<![^\W\d_])(?:to (?:read|view|see|watch|access|continue|unlock|keep|enjoy)|para (?:leer"
    r"|ver|acceder|continuar|seguir|ler|acessar|aceder)"
    r"|pour (?:lire|voir|acc\u00e9der|continuer|d\u00e9bloquer)|per (?:leggere|vedere|accedere"
    r"|continuare))(?![^\W\d_])|[\u540e\u5f8c]")
# Words with an access sign that news use every day. They are passed over in a headline alone.
_NEWS_WORD = re.compile(r"(?<![^\W\d_])(?:members?|pay(?:ing|ments?|s)?|paid|register(?:s|ed|ing)?|registration\w*"
    r"|purchas\w+|unlock\w*|soci[oa]?s?|s\u00f3cios?|membres?|mitglied\w*"
    r"|pag(?:ar|o|ue|os|amento)|registr(?!(?:ati|ate|ese|arte)(?![^\W\d_]))\w+|acced(?!i(?![^\W\d_]))\w+|ingres\w+"
    r"|entrar|assina(?:m|r|ram|va|vam|do|da)?|membr[oi]s?|accounts?|\w*kontos?|angemeldet|abonad[oa]s?"
    r"|registad[oa]s?|enregistr\u00e9e?s?|(?:una|tu|su|mi) cuenta|(?:un|votre|mon) compte|(?:uma|sua|minha) conta"
    r"|connect\u00e9e?s?|inscri(?!vez)\w+|iscri(?!vi|vetevi)\w+|payer|paiement|connexion|accesso|anmeld\w+|bezahl\w*"
    r"|zahlen|kaufen)(?![^\W\d_])|\u6ce8\u518c|\u8a3b\u518a|\u8d2d\u4e70|\u8cfc\u8cb7|\u652f\u4ed8")
_AMOUNT = re.compile(r"[$\u20ac\u00a3\u00a5\u20b9\u20bd\u20a9\u20aa\u20ba\u20b4\u20ab\u0e3f]\s?\d[\d.,]*"
    r"|\d[\d.,]*\s?(?:[$\u20ac\u00a3\u00a5\u20b9\u20bd\u20a9\u20aa\u20ba\u20b4\u20ab\u0e3f\u5143\u5186]"
    r"|(?:euros?|eur|usd|gbp|chf|dollars?|d\u00f3lares|pesos|reais|kr)(?![^\W\d_]))"
    r"|(?<![^\W\d_])(?:eur|usd|gbp|chf|ars|brl|mxn)\s?\d[\d.,]*")
# With one of these a line speaks to its reader, or of what the page holds, or of a price by the month: no headline.
_ADDRESS = re.compile(r"(?<![^\W\d_])(?:you|your|yours|we|our|please|now|today|only|exclusive\w*|access|reading|read"
    r"|view|articles?|contents?|stor(?:y|ies)|this post|free|trial|offer|limit\w*"
    r"|join|become|get|support|required|requires|(?:a|per|each) (?:day|week|month|year)|monthly|weekly|yearly"
    r"|annual\w*"
    r"|tu|tus|vos|usted|ustedes|nuestr[oa]s?|por favor|ahora|hoy|solo|s\u00f3lo|exclusiv\w*|leer|leyendo|lectura"
    r"|lectores|art\u00edculos?|contenidos?|notas?|gratis|gratuit\w*|prueba|oferta|debes?|deb\u00e9s|ten\u00e9s"
    r"|tienes|hazte|\u00fanete"
    r"|(?:al|por|cada) (?:d\u00eda|semana|mes|a\u00f1o)|mensual\w*|anual\w*"
    r"|voc\u00ea|voc\u00eas|seu|sua|agora|hoje|s\u00f3|apenas|somente|ler|lendo|leitores|artigos?|conte\u00fados?"
    r"|mat\u00e9rias?|gr\u00e1tis|teste|(?:por|ao) (?:dia|semana|m\u00eas|ano)|mensa(?:l|is)|anua(?:l|is)"
    r"|vous|votre|vos|notre|veuillez|maintenant|seulement|uniquement|lire|lecture|lecteurs|contenus?|essai|offre"
    r"|(?:par|chaque) (?:jour|semaine|mois|an)|mensuel\w*|annuel\w*"
    r"|tuo|tua|tuoi|nostr[oaie]|oggi|leggere|lettura|lettori|articol[oi]|contenut[oi]|prova|offerta|(?:al"
    r"|a) (?:giorno|settimana|mese|anno)|mensil[ei]|annual[ei]"
    r"|sie|ihr|ihre\w*|dein\w*|dich|dir|unser\w*|bitte|nur|exklusiv\w*|lesen|lesern?|artikeln?|inhalte?|beitrag"
    r"|kostenlos\w*|testen|angebot|zugang|zugriff|erforderlich|(?:pro|im|je) (?:tag|woche|monat|jahr)|monatlich\w*"
    r"|j\u00e4hrlich\w*)(?![^\W\d_])"
    r"|[\u60a8\u4f60\u8bf7\u8acb\u4ec5\u50c5\u9650]|\u53ea\u9700|\u7acb\u5373|\u9a6c\u4e0a|\u99ac\u4e0a"
    r"|\u73b0\u5728\u52a0\u5165|\u52a0\u5165\u6211\u4eec|\u672c\u6587|\u672c\u7ad9|\u5168\u6587|\u5185\u5bb9"
    r"|\u5167\u5bb9|\u6587\u7ae0|\u9605\u8bfb|\u95b1\u8b80|\u67e5\u770b|\u6d4f\u89c8|\u700f\u89bd|\u89c2\u770b"
    r"|\u89c0\u770b|\u53ef\u89c1|\u53ef\u898b|\u4e13\u4eab|\u5c08\u4eab|\u514d\u8d39|\u514d\u8cbb|\u4f18\u60e0"
    r"|\u512a\u60e0|\u5f00\u901a|\u958b\u901a|\u6bcf\u6708|\u6bcf\u5e74|\u624d\u80fd|\u624d\u53ef"
    r"|[\u540e\u5f8c](?:\u53ef|\u5373\u53ef|\u624d)")
# A short text that is no link, no story, no legal line and no newsletter, and speaks to its reader or of what may be
# seen: beside an access sign anywhere in the page it is in doubt, whatever its words.
_READER = re.compile(r"(?<![^\W\d_])(?:to (?:proceed|open|see|use)|enter|buy|purchase|patrons?|clients?|customers?"
    r"|users?|plan|available|visible|reserved|exclusive\w*|registered|last|more|rest|missed?"
    r"|compr[a\u00e1e]|haz|hacete|haga|cre[a\u00e1e]|escrib[ae]n?|apoy[a\u00e1e]|quier[oe]s?|usuari[oa]s?|clave"
    r"|reservad[oa]s?|disponibles?|visibles?|completa|completo|entra|acceso|resto"
    r"|fa\u00e7a|compre|crie|entre|digite|torne-se|quer|utilizador\w*|associad[oa]s?|dispon\u00edvel"
    r"|dispon\u00edveis|integral|acesso|restam|sem"
    r"|cr\u00e9ez|achetez|devenez|saisissez|lisez|profitez|cet|cette|r\u00e9serv\u00e9e?s?|accessibles?|disponibles?"
    r"|adh\u00e9rents?|acc\u00e8s|suite|reste|restent|plus que|sans"
    r"|crea|acquista|diventa|inserisci|effettua|vuoi|leggi|utenti|iscritti|riservat[oaie]|disponibil[ei]|visibil[ei]"
    r"|accesso|completo|restano|senza"
    r"|previews?|authenticat\w*|guests?|code|licen[sc]ed|vista previa|autentic\w*|invitad[oa]s?|c\u00f3digo"
    r"|clientes?|introdu[zc]a|elige|eleg\u00ed|elija|pr\u00e9-visualiza\u00e7\u00e3o|visitantes?|leitura|escolha"
    r"|falta pouco|aper\u00e7u|authentif\w*|invit\u00e9s?|entrez|choisissez|formule|anteprima|ospit[ei]|codice"
    r"|client[ei]|scegli"
    r"|vorschau|authentifizier\w*|g\u00e4ste|gast|w\u00e4hlen|paket|zutritt|es weiter|kunden?|nutzer|leser"
    r"|verf\u00fcgbar|sichtbar|zug\u00e4nglich|freie[nrs]?|weiter|teil|hier|dieser|diese[rsn]?|ohne"
    r"|werden sie)(?![^\W\d_])"
    r"|\u7528\u6237|\u7528\u6236|\u6210\u4e3a|\u6210\u70ba|\u6210\u70ba|\u4e13\u5c5e|\u5c08\u5c6c|\u9650\u5b9a"
    r"|\u540e\u7ee7\u7eed|\u5f8c\u7e7c\u7e8c|\u7ee7\u7eed|\u7e7c\u7e8c|\u6b64\u9875|\u6b64\u9801|\u672c\u9875"
    r"|\u672c\u9801|\u672c\u7bc7|\u672c\u6587|\u8be5|\u8a72|\u5185\u90e8|\u8a8d\u8b49|\u8ba4\u8bc1|\u8bd5\u770b"
    r"|\u8a66\u770b|\u9884\u89c8|\u9810\u89bd|\u8bbf\u5ba2|\u8a2a\u5ba2|\u8eab\u4efd\u9a8c\u8bc1"
    r"|\u8eab\u4efd\u9a57\u8b49|\u9a8c\u8bc1\u7801|\u9a57\u8b49\u78bc|\u5ba2\u6237|\u5ba2\u6236|\u5957\u9910"
    r"|\u8bfb\u5b8c|\u8b80\u5b8c|\u5c1a\u672a|\u6ca1\u6709|\u6c92\u6709|\u9700\u8981|\u9700")
READER_CHARS = 300
_LETTER = re.compile(r"[^\W\d_]")
_LATIN = re.compile(r"[A-Za-z\u00c0-\u024f\u1e00-\u1eff]")
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_LATIN_WORD = re.compile(r"[A-Za-z\u00c0-\u024f]+")
# Languages whose harmless words are known, each with its commonest words: a template may declare another language.
_COMMON_WORDS = {
    "en": "the of and to a in for on with at by from as that it are was be this after over how why what who will has",
    "es": "de la el en y los las que del por con para una un se su al es lo m\u00e1s como tras",
    "pt": "de a o e que do da em os as um uma para com n\u00e3o no na dos das por mais ao se",
    "fr": "de la le les et des en du un une \u00e0 dans pour sur au par que qui est aux avec ce plus",
    "it": "di il la e che in per un una del della con i le a da non sono al si nel dei gli pi\u00f9",
    "de": "der die das und in den von zu mit im auf f\u00fcr ist des ein eine dem nicht am an nach wie bei"}
_COMMON_WORDS = {tag: frozenset(words.split()) for tag, words in _COMMON_WORDS.items()}
MIN_COMMON_SHARE = 0.08
MIN_LANGUAGE_WORDS = 30
MAX_OTHER_LETTERS = 0.05
MAX_LABELS = 300
MAX_LABELLED_LINE = 2000
MAX_MENU_CHARS = 200
# The texts after a headline that belong to it: its summary and its byline.
HEADLINE_LINES = 2
_PARTS = re.compile(r"[|\u00b7\u2022\u00a9\n]+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|(?<=[\u3002\uff01\uff1f])")
ACCESS_ATTRS = ("href", "action", "aria-label", "value", "title", "alt", "placeholder")
NAME_ATTRS = ("aria-label", "value", "title", "alt", "placeholder")
ACCESS_TAGS = frozenset(("a", "form", "button", "input", "img"))
LABEL_CHARS = 200
MAX_SIGN_CHARS = 200000
# No front page is this long: past it the signs are not looked for, and the page stays in doubt.
MAX_ACCESS_CHARS = 1000000

LOGIN_PHRASES = (
    "sign in to continue", "log in to continue", "login to continue", "sign in to view", "log in to view",
    "login to view", "sign in to read", "log in to read", "login to read", "please sign in", "please log in",
    "please login", "login required", "sign-in required", "you must be logged in to view",
    "you must be signed in", "sign in to access", "log in to access")
PAYWALL_PHRASES = (
    "subscribe to continue reading", "subscribe to read", "subscribe to keep reading", "subscribers only",
    "for subscribers only", "this article is for subscribers", "this content is for subscribers",
    "to continue reading, subscribe", "become a subscriber to", "unlock this article", "start your subscription",
    "already a subscriber", "members-only content", "this content is for members only",
    "suscr\u00edbete para seguir leyendo", "suscr\u00edbete para continuar leyendo", "suscr\u00edbete para leer",
    "suscr\u00edbase para seguir leyendo", "suscr\u00edbase para continuar leyendo", "suscr\u00edbase para leer",
    "suscribite para seguir leyendo", "suscribite para leer", "para seguir leyendo, suscr",
    "para seguir leyendo suscr", "para continuar leyendo, suscr", "solo para suscriptores", "s\u00f3lo para suscriptores",
    "contenido exclusivo para suscriptores", "abonnieren und weiterlesen", "um weiterzulesen, abonn",
    "nur f\u00fcr abonnenten", "mit abo weiterlesen", "abonnez-vous pour lire", "abonnez-vous pour continuer",
    "abonnez-vous pour acc\u00e9der", "pour lire la suite, abonnez-vous", "r\u00e9serv\u00e9 aux abonn\u00e9s",
    "assine para continuar lendo", "assine para ler", "para continuar lendo, assine", "exclusivo para assinantes",
    "abbonati per continuare a leggere", "abbonati per leggere", "per continuare a leggere, abbonati",
    "riservato agli abbonati", "\u8ba2\u9605\u540e\u9605\u8bfb", "\u8a02\u95b1\u5f8c\u95b1\u8b80", "\u4ed8\u8d39\u9605\u8bfb", "\u4ed8\u8cbb\u95b1\u8b80", "\u4f1a\u5458\u4e13\u4eab", "\u6703\u54e1\u5c08\u4eab")
PAYWALL_MARKER = "paywall"
# Those that stand where the open text ends. The others may be an offer anywhere in the page.
_GO_ON = tuple(phrase for phrase in PAYWALL_PHRASES if re.search("contin|keep|unlock|seguir|weiter|la suite", phrase))
# The wall of Substack. It sends everybody the text that stands before it, and the rest to nobody who has not paid.
_SENDS_NO_MORE = re.compile(r'<div\b[^<>]{0,300} data-component-name="Paywall"')
# Those that only offer a subscription: in a window they do not say that the article ends there.
_OFFERS = ("become a subscriber to", "start your subscription", "already a subscriber")
# What an element that covers the page says of itself, in its class, its ID or its role, or in its own style.
_COVERS = re.compile(r"modal(?!it)|overlay|pop-?up|dialog")
_STYLE_FIXED = re.compile(r"(?:^|[;\s])position\s*:\s*fixed(?![\w-])")
# Where a node of the metadata stands: it is the page or its article, something of it, a part of its text, or about something else.
_OWN, _NEAR, _PART, _ELSEWHERE = range(4)
_OWN_KEYS = ("@graph", "mainentity", "mainentityofpage")
_ELSEWHERE_KEYS = ("itemlistelement", "citation", "video", "audio", "image", "mentions", "ispartof", "about", "comment")
# The part of a page that its metadata calls paid: a class or an ID, alone or on an element.
_PAID_SELECTOR = re.compile(r"[a-z0-9]*[.#]([\w-]+)[\w.#-]*")
MAX_PAID_SELECTORS = 50

# Meta names (name, property or itemprop, lower case) by kind, strongest first.
META_PUBLISHED = (
    "article:published_time", "datepublished", "citation_publication_date", "citation_date",
    "citation_online_date", "dc.date.issued", "dcterms.issued", "dc.date", "dcterms.date", "dcterms.created",
    "date", "pubdate", "publishdate", "publish-date", "publish_date", "og:published_time")
META_MODIFIED = (
    "article:modified_time", "datemodified", "og:updated_time", "dcterms.modified", "dc.date.modified",
    "last-modified", "lastmod", "revised")
META_TITLE = ("og:title", "twitter:title", "citation_title", "dc.title")
META_PUBLISHER = ("og:site_name", "application-name", "citation_publisher", "dc.publisher")
META_LICENCE = ("license", "licence", "dc.rights", "dcterms.rights", "dcterms.license", "citation_license")
META_DOI = ("citation_doi", "prism.doi", "dc.identifier", "dcterms.identifier")
META_FREE = "isaccessibleforfree"

_METHOD_ORDER = {"meta": 0, "json-ld": 1, "time-element": 2, "visible-text": 3, "http-header": 4}

# Visible date cues: the phrase before a date and the kind of date it introduces.
_DATE_CUE = re.compile(
    r"(?i)(?<!\w)(first published|published|posted|last updated|updated|last modified|modified|"
    r"publicado|actualizado|publié|mis à jour|veröffentlicht|aktualisiert)(?!\w)")
_MODIFIED_CUES = ("last updated", "updated", "last modified", "modified", "actualizado", "mis à jour",
                  "aktualisiert")

# Character encodings a page may declare; anything else falls back to UTF-8 or Windows-1252.
ALLOWED_CODECS = frozenset((
    "utf-8", "utf-16-le", "utf-16-be", "cp1250", "cp1251", "cp1252", "cp1253", "cp1254", "cp1255", "cp1256",
    "cp1257", "cp1258", "iso8859-2", "iso8859-3", "iso8859-4", "iso8859-5", "iso8859-6", "iso8859-7",
    "iso8859-8", "iso8859-10", "iso8859-13", "iso8859-14", "iso8859-15", "iso8859-16", "koi8-r", "koi8-u",
    "shift_jis", "euc_jp", "iso2022_jp", "euc_kr", "gb2312", "gbk", "gb18030", "big5", "mac-roman", "cp866",
    "cp874", "cp932", "cp949"))
_WIDER = {"shift_jis": "cp932", "euc_kr": "cp949", "gb2312": "gb18030", "gbk": "gb18030", "iso8859-9": "cp1254", "iso8859-11": "cp874", "tis-620": "cp874"}
_UNKNOWN = {"x-sjis": "cp932", "windows-949": "cp949", "x-gbk": "gb18030"}
# Labels that browsers read as Windows-1252.
_AS_CP1252 = frozenset(("ascii", "iso8859-1", "latin-1"))

_NAME = re.compile(r"[A-Za-z][^\s/>]*")
_ATTR_SKIP = re.compile(r"[\s/]*")
_ATTR_NAME = re.compile(r"[^\s/>][^\s/>=]*")
_ATTR_EQ = re.compile(r"[ \t\n\r\f]*=[ \t\n\r\f]*")
_UNQUOTED = re.compile(r"[^\s>]*")
_LABEL = re.compile(r"^[A-Za-z0-9._:-]{1,40}\Z")
_CHARSET_PARAM = re.compile(r"(?i)charset[ \t]*=[ \t]*[\"']?[ \t]*([A-Za-z0-9._:-]{1,40})")
_META_CHARSET = re.compile(rb"(?i)<meta[^>]{0,512}?charset[ \t\r\n]*=[ \t\r\n]*[\"']?[ \t]*([A-Za-z0-9._:-]{1,40})")
_LANG = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,8}\Z")
# A line that a reader would take for a heading mark of the cache format.
_HEADING_LIKE = re.compile(r"#{1,6} ")
_CONTROLS = re.compile("[\x00-\x1f\x7f-\x9f]")

# Inline hiding: each pattern is one declaration of a style attribute (lower case, comments removed).
_STYLE_HIDDEN = (
    re.compile(r"(?:^|[;\s])display\s*:\s*none(?![\w-])"),
    re.compile(r"(?:^|[;\s])visibility\s*:\s*(?:hidden|collapse)(?![\w-])"),
    re.compile(r"(?:^|[;\s])clip\s*:\s*rect\(\s*[01](?:px)?[\s,]{1,9}[01](?:px)?"),
    re.compile(r"(?:^|[;\s])clip-path\s*:\s*(?:inset\(\s*50%|circle\(\s*0)"),
    re.compile(r"(?:^|[;\s])transform\s*:\s*scale\(\s*0(?:\.0{1,9})?\s*\)"),
    re.compile(r"(?:^|[;\s])color\s*:\s*transparent(?![\w-])"),
)
_STYLE_FADED = re.compile(r"(?:^|[;\s])opacity\s*:\s*(?:0|0?\.0{1,9}|0%)\s*(?:;|!|$)")
# What a script fades in when the page is shown.
_STYLE_MOVES = re.compile(r"(?:^|[;\s])(?:-webkit-|-moz-|-ms-|-o-)?(?:transition|transform|will-change)\s*:\s*(?!none\b|auto\b|initial\b|unset\b)[^;\s]")
_STYLE_UNTOUCHED = re.compile(r"(?:^|[;\s])pointer-events\s*:\s*none")
# Parts of a sentence: one that fades beside another, as a price and its yearly one, would join it in a false figure.
_IN_A_SENTENCE = frozenset("span b strong i em u s del ins sup sub small mark font label time data".split())
_FONT_SIZE = re.compile(r"(?:^|[;\s])font-size\s*:\s*([^;!]+)(!\s*important)?")
# The sizes that do not go by that of the element that holds them; another value does not end a size of 0, as in a browser.
_OWN_SIZE = re.compile(r"(?=[\d.]*[1-9])(?:\d+(?:\.\d+)?|\.\d+)(?:px|pt|pc|rem|cm|mm|in|q|vw|vh|vmin|vmax)|(?:xx?-)?(?:small|large)|medium|xxx-large")
_NO_SIZE = re.compile(r"(?:0+(?:\.0+)?|\.0+)(?:px|em|rem|pt|%|vw|vh)?\s*")
_STYLE_ZERO_BOX = re.compile(r"(?:^|[;\s])(?:max-)?(?:height|width)\s*:\s*0(?:px|em|rem|%)?\s*(?:;|!|$)")
_STYLE_OVERFLOW_HIDDEN = re.compile(r"(?:^|[;\s])overflow\s*:\s*hidden")
# Off-screen positioning: a large negative offset or indent.
_STYLE_OFFSET = re.compile(
    r"(?:^|[;\s])(?:left|right|top|bottom|text-indent|margin-left|margin-top|inset-inline-start)\s*:\s*"
    r"-\s*([0-9]{1,9})(?:\.[0-9]{1,9})?\s*(px|pt|em|rem|vw|vh|%)?")
_OFFSET_MIN = {None: 500, "px": 500, "pt": 400, "em": 50, "rem": 50, "vw": 100, "vh": 100, "%": 100}

# Stack entry flags.
_HIDDEN, _PRE, _CELL, _ROW, _ITEM, _LIST, _HEADING, _FOREIGN, _CONTENT, _ROOT, _FOLDED = range(11)
_NFLAGS = 11


@dataclass
class Page:
    """One converted document. blocks are textcache blocks of the visible text; hidden_text is what the
    page hides (scripts, styles, hidden elements, comments, the title) and is kept only for the scan."""

    kind: str                                  # html | pdf | text | other
    blocks: list = field(default_factory=list)
    hidden_text: str = ""
    folded_text: str = ""                      # the part of hidden_text hidden by an attribute or an inline style
    title: str | None = None
    dates: dict = field(default_factory=lambda: {"published": dict(UNKNOWN_DATE), "modified": dict(UNKNOWN_DATE)})
    text_chars: int = 0
    app_shell: bool = False
    login_wall: bool = False
    challenge_page: bool = False               # a challenge or CAPTCHA served as a normal page
    password_form: bool = False                # a password field anywhere in the page
    notice_only: bool = False                  # a cookie notice and next to nothing else
    access_sign: bool = False                  # a word, link, field or price that may stand for a closed door
    asks_access: bool = False                  # it asks to log in or to pay in order to see its content
    paywall: bool = False
    paid_open: bool = False                    # a paid page that openly shows more than ARTICLE_CHARS characters, or an abstract
    over_limit: bool = False                   # PDF only: its text passed the size or the time allowed
    sheets: list = field(default_factory=list)  # PDF only: the blocks of each page, empty for one without text


# ---------------------------------------------------------------- public helpers

def is_pdf(body: bytes, content_type: str | None) -> bool:
    """True for a PDF content type or a body that starts with the PDF signature."""
    if _main_type(content_type) in PDF_TYPES:
        return True
    head = _bytes(body)[:SNIFF_BYTES].lstrip()
    return head.startswith(b"%PDF-")


def _asks_login(text: str) -> bool:
    """True when a text in small letters asks for a login to read, and not only to write or see comments."""
    return any(re.search(re.escape(phrase) + r"(?!(?: to)?(?: (?:post|leave|write|add|view|see))?(?: (?:an?|the))?"
                                             r" (?:comments?|repl(?:y|ies))\b)", text)
               for phrase in LOGIN_PHRASES)


def challenge(status: int, headers: dict[str, str], body: bytes) -> bool:
    """True when an answer with status 401, 403, 429 or 503 is a challenge or CAPTCHA page rather than a
    plain refusal: a header announcing a challenge, or challenge words in the start of the body."""
    if isinstance(status, bool) or status not in CHALLENGE_STATUSES:
        return False
    for name, value in _headers(headers).items():
        if CHALLENGE_HEADER_VALUE in name or value.strip().lower() == CHALLENGE_HEADER_VALUE:
            return True
    head = _bytes(body)[:CHALLENGE_SCAN_BYTES].decode("utf-8", "replace").lower()
    return any(phrase in head for phrase in CHALLENGE_PHRASES)


def _challenge_page(headers: dict, title: str, blocks: list, chars: int, marked: bool) -> bool:
    """True when a page that came with status 200 is a challenge: the header that says so, or a mark in the
    markup together with a title that is only a challenge sentence or, while the text is short, one of its first lines
    that begins with one."""
    if any(value.strip().lower() == CHALLENGE_HEADER_VALUE for value in headers.values()):
        return True
    if not marked:
        return False
    return _CHALLENGE_TITLE.match(title) is not None or chars <= ARTICLE_CHARS and any(
        _CHALLENGE_LINE.match(block.text.lower()) for block in blocks[:CHALLENGE_FIRST_BLOCKS])


def _all_of(pattern, text: str) -> bool:
    """True when a text is made of nothing but the words of a pattern, one after another."""
    at = 0
    while at < len(text):
        match = pattern.match(text, at)
        if match is None or match.end() == at:
            return False
        at = match.end()
    return True


def _known_language(language: str | None, text: str) -> bool:
    """True when the harmless words of a page can be told from the others: it declares a language of the lists and is
    written in it, or in Chinese. A template often declares English over a text in another language."""
    tag = re.split(r"[-_]", (language or "").lower())[0]
    if tag != "zh" and tag not in _COMMON_WORDS:
        return False
    latin, han, every = len(_LATIN.findall(text)), len(_HAN.findall(text)), len(_LETTER.findall(text))
    if every - latin - han > every * MAX_OTHER_LETTERS:
        return False
    if han >= latin:
        return True
    words = [word.lower() for word in _LATIN_WORD.findall(text)]
    if len(words) < MIN_LANGUAGE_WORDS:
        return True
    common = _COMMON_WORDS.get(tag, frozenset())
    return sum(word in common for word in words) >= len(words) * MIN_COMMON_SHARE


def _signs(text: str) -> bool:
    return _ACCESS_SIGN.search(text) is not None or _EXTRA_SIGN.search(text) is not None


def _long(text: str) -> bool:
    """As long as a headline: four words, or eight signs of Chinese."""
    return len(text.split()) >= 4 or len(_HAN.findall(text)) >= 8


def _in_doubt(text: str, *, headline: bool = False, menu: bool = True, link: bool = False) -> bool:
    """True when a text holds an access sign that is not recognisably the word of a menu, a legal line of the footer,
    an offer of a newsletter, a price or a headline, or says that the content is closed."""
    for part in _PARTS.split(_NO_SIGN.sub(" ", _LEGAL.sub(" ", text))):
        part = part.strip()
        if not part or menu and len(part) <= MAX_MENU_CHARS and (
                _all_of(_MENU, part) or link and _POLITE_LINK.fullmatch(part)):
            continue
        for piece in _SENTENCE_END.split(part):
            if link:
                piece = _READ_ON.sub(" ", piece, count=1)
            if _GATE.search(piece) or _CONTENT_WORD.search(piece) and _TERMS.search(piece):
                return True
            if not _signs(piece):
                continue
            if _NEWSLETTER.search(piece) and not _PURPOSE.search(piece) and not _signs(_SIGN_UP.sub(" ", piece)):
                continue
            if not _ADDRESS.search(piece):
                rest = _AMOUNT.sub(" ", piece)
                if not _signs(rest) or headline and _long(piece) and not _signs(_NEWS_WORD.sub(" ", rest)):
                    continue
            return True
    return False


def _to_the_reader(text: str, headline: bool) -> bool:
    """True when a text speaks to its reader, or of what may be seen, and is no newsletter and no cookie notice. A
    headline does only when it names its reader or what the page holds."""
    text = _NO_SIGN.sub(" ", _LEGAL.sub(" ", text))
    if _NEWSLETTER.search(text) or _NOTICE_TEXT.search(text):
        return False
    return any(pattern.search(text) for pattern in ((_ADDRESS,) if headline else (_ADDRESS, _READER, _PURPOSE)))


def _article_link(addresses: list) -> bool:
    """True when a link leads to a page deep in a site whose address names no login."""
    for address in addresses:
        path = re.sub(r"^(?:https?:)?//[^/]*", "", address.split("#", 1)[0].split("?", 1)[0].lower())
        parts = [part for part in path.split("/") if part]
        if not parts or urls.LOGIN_PART.search(path) or len(parts) == 1 and not re.search(r"[0-9]|[-_].*[-_]", parts[0]):
            return False
    return bool(addresses)


def _asks_access(title: str, blocks: list, links: dict, named: list, folded: list, language: str | None,
                 signed: bool) -> bool:
    """True when a page may ask to log in or to pay in order to see its content: what is recognisably
    harmless is taken out, and any access sign that is left keeps the page in doubt."""
    lines = [_collapse(block.text).lower() for block in blocks]
    if not _known_language(language, "\n".join(lines)):
        return signed or any(_GATE.search(line) or _EXTRA_SIGN.search(line) for line in lines)
    headings = {line for block, line in zip(blocks, lines) if block.kind == "heading"}
    stories = {text for text, addresses in links.items() if text in headings or _article_link(addresses)}
    if any(_in_doubt(text, headline=text in stories, link=True) for text in links):
        return True
    if _in_doubt(title, headline=True, menu=False) or any(_in_doubt(text, headline=True) for text in named):
        return True
    # The longest first; past the cap a row of links is no longer told apart, which leaves it in doubt.
    known = sorted(set(links) - {""}, key=lambda text: (-len(text), text))[-MAX_LABELS:]
    after = 0       # the next lines that still belong to a headline
    for block, line in zip(blocks, lines):
        heading = block.kind == "heading"
        if line not in links:
            rest = line
            if len(line) <= MAX_LABELLED_LINE and (_signs(line) or _GATE.search(line)):
                for text in known:
                    if text in stories and _long(text):
                        rest = rest.replace(text, " | ")
                row = rest
                for text in known:
                    row = row.replace(text, " ")
                if _all_of(_GREETING, row):
                    rest = ""
                elif "\u00a9" in line or _LEGAL.search(line):
                    for text in known:
                        if _all_of(_MENU, text):        # the buttons of a footer stand beside its legal line
                            rest = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(text), " | ", rest)
            if _in_doubt(rest, headline=heading or after > 0, menu=not heading):
                return True
            if signed and not after and len(rest) <= READER_CHARS and _to_the_reader(
                    rest, heading and _long(rest)):
                return True
        after = HEADLINE_LINES if (heading or line in stories) and _long(line) else max(0, after - 1)
    # What a script may show over the page: only a whole request counts.
    return any(_signs(unit) and (_GATE.search(unit) or _PURPOSE.search(unit)) for part in folded
               for unit in _SENTENCE_END.split(part.lower()))


def _notice_only(title: str, blocks: list, chars: int, labels: list) -> bool:
    """True when a short page is a cookie notice with its buttons and next to nothing else; a page whose
    title names cookies or privacy is about them."""
    buttons = [label for label in labels if _NOTICE_BUTTON.fullmatch(label)]
    if chars > ARTICLE_CHARS or not buttons or _NOTICE_TEXT.search(title):
        return False
    texts = [block.text.lower() for block in blocks]
    if not any(_NOTICE_TEXT.search(text) for text in texts):
        return False
    rest = 0
    for text in texts:
        if not _NOTICE_TEXT.search(text):
            for button in buttons:
                text = text.replace(button, "")
            rest += len(text.strip())
    return rest < NOTICE_REST_CHARS


def convert(body: bytes, *, content_type: str | None, headers: dict[str, str], env, pdftotext: str | None,
            timeout_s: float, max_output: int, addresses: tuple = ()) -> Page:
    """Convert one answer body. Never raises on content: an unreadable body gives a page without blocks. The
    addresses it was asked for and came from tell a caption file sent as plain text or as plain bytes."""
    try:
        return _convert(_bytes(body), content_type, _headers(headers), env, pdftotext, timeout_s, max_output,
                        addresses)
    except Exception:  # a page that defeats the reader yields no text, never an error
        return Page(kind="other")


# ---------------------------------------------------------------- dispatch

def _convert(body: bytes, content_type, headers: dict, env, pdftotext, timeout_s, max_output, addresses=()) -> Page:
    main = _main_type(content_type)
    charset = _charset(content_type)
    if is_pdf(body, content_type):
        return _pdf(body, env, pdftotext, timeout_s, max_output)
    today = _today_limit(env)
    captioned = captions.expected(main, addresses)
    if captions.looks_like_ttml(_decode(body[:8 * SNIFF_BYTES], charset, sniff_meta=False)):
        found = captions.from_ttml(_decode(body, charset, sniff_meta=False))
        if found is not None:
            return _transcript(found, headers, today)
    if captioned and _sniff(body) in HTML_TYPES:
        captioned, main = False, "text/html"          # a page served in the place of the file
    if captioned or main is None or main in captions.PLAIN_TYPES:
        opened = captioned or captions.looks_like(_decode(body[:captions.HEAD_CHARS], charset, sniff_meta=False))
        found = captions.read(_decode(body, charset, sniff_meta=False)) if opened else None
        if found is not None:
            return _transcript(found, headers, today)
        if captioned and b"\x00" not in body[:SNIFF_BYTES]:
            main = "text/plain"
    if main is None or main in SNIFF_TYPES:
        main = _sniff(body)
    if main in HTML_TYPES:
        text = streamed.in_place(_decode(body, charset, sniff_meta=True))
        return _open_part(_Reader(headers, today, addresses=addresses), headers, today, text)
    if main in JSON_TYPES or main.endswith("+json"):
        return _json(body, headers, today)
    if main in ("text/plain", "application/octet-stream") and any(
            str(address).split("?")[0].split("#")[0].lower().endswith((".tsv", ".tab")) for address in addresses):
        main = "text/tab-separated-values"
    if main in TABLE_TYPES or main in XML_TYPES or (main.endswith("+xml") and not main.startswith("image/")):
        text = _decode(body, charset, sniff_meta=False)
        linked = captions.feed_lines(text) if main not in TABLE_TYPES else []
        if main not in TABLE_TYPES and not linked and _sniff(body) in HTML_TYPES:
            return _Reader(headers, today).read(_decode(body, charset, sniff_meta=True))
        if main == "text/tab-separated-values":
            text = text.replace("\t", " | ")         # a line loses its repeated spaces, and an empty cell would go with them
        return _data(text, main not in TABLE_TYPES, headers, today, linked)
    if main in TEXT_TYPES:
        text = _decode(body, charset, sniff_meta=False)
        value = _json_value(text)
        page = _segments(value, headers, today)
        if page is not None:
            return page
        found = captions.from_json(value) or captions.from_plain(text)
        if found is not None and found.parts:
            return _transcript(found, headers, today)
        if found is not None:
            # The file says it is a transcript, and what else it holds would be lost in the form of one: only the mark.
            text = captions.without_marks_alone(text)
        blocks = [_safe_block(b) for b in textcache.blocks_from_text(text)]
        blocks = [b for b in blocks if b is not None]
        page = Page(kind="text", blocks=blocks, text_chars=_chars(blocks))
        page.dates["modified"] = _header_date(headers, today)
        return page
    return Page(kind="other")


def _free(value) -> bool | None:
    """What a page's metadata says of its free access: true, false, or an address such as http://schema.org/False."""
    if isinstance(value, str):
        value = {"true": True, "false": False}.get(value.strip().lower().rsplit("/", 1)[-1])
    return value if isinstance(value, bool) else None


def _types(value) -> list[str]:
    """The types of a node of the metadata: one name or a list."""
    return [one for one in (value if isinstance(value, list) else [value]) if isinstance(one, str)]


def _kind(types: list[str]) -> str | None:
    """What a node says that it is of a page: its "article", or another text that is read there, as a recipe; a "study"; the "page" itself; or
    None for anything else, as a museum, a book or a video: when these are not free, the page that presents them may be."""
    for kind, ends in (("study", "ScholarlyArticle"), ("article", ("Article", "Posting", "Report", "Recipe", "HowTo", "Review", "CreativeWork")),
                       ("page", "Page")):
        if any(one.endswith(ends) for one in types):
            return kind
    return None


def _is_part(types: list[str]) -> bool:
    """False for a node that another one holds as a work of its own, as an article of a collection."""
    return not types or any(one.endswith(("WebPageElement", "CreativeWork")) for one in types)


def _bare(address: object) -> str | None:
    """A web address without what its other forms change: the scheme, "www.", a last bar and the place in the page."""
    if not isinstance(address, str) or not address.strip().startswith(("http://", "https://")):
        return None
    return address.strip()[:MAX_LINK_CHARS].split("://", 1)[1].partition("#")[0].rstrip("/").removeprefix("www.")


def _address(low: dict) -> str | None:
    """The address that a node of the metadata gives itself."""
    for key in ("url", "mainentityofpage", "@id"):
        value = low.get(key)
        found = _bare(value.get("@id") or value.get("url") if isinstance(value, dict) else value)
        if found is not None:
            return found
    return None


def _open_part(reader: "_Reader", headers: dict, today, text: str) -> Page:
    """The page; of one that says it is paid, when it openly shows more than ARTICLE_CHARS characters, that text
    alone. The part it marks as paid is not openly shown, even when the server sent it: it neither counts nor is
    kept. A part whose selector is missing or cannot be read leaves the page closed. When its metadata says nothing and
    the wall is known by its name and its words, or when the site is known to send no more, the open text is what stands before the wall;
    but a wall that covers the page closes it, as what it covers stands before it too, unless its site says that the article is free. Of a study
    that is not free and names no part, what is shown is the abstract, however short: it is given as the open part. A text of more than
    ABSTRACT_CHARS characters may be the study itself, hidden by a style sheet to whoever has not paid: it stays closed."""
    page = reader.read(text)
    last = _SENDS_NO_MORE.search(text)
    if reader.paid_study and not page.paywall:
        page.paywall, page.paid_open = True, page.text_chars <= ABSTRACT_CHARS
        return page
    closed = not reader.paid_selectors if reader.not_free else reader.covered
    if not page.paywall or page.text_chars <= ARTICLE_CHARS or reader.unread_part or reader.part_open or closed and last is None:
        return page
    paid = set()
    for selector in reader.paid_selectors:
        for one in selector.lower().split(","):
            match = _PAID_SELECTOR.fullmatch(re.split(r"[\s>+~]+", one.strip())[-1])
            if match is None:
                return page
            paid.add(match.group(1))
    wall = last.start() if last is not None else None if reader.not_free else reader.wall
    shown = _Reader(headers, today, paid=frozenset(paid)).read(text[:wall])
    if shown.text_chars <= ARTICLE_CHARS:
        return page
    shown.paywall = shown.paid_open = True
    shown.folded_text = ""
    shown.title, shown.dates = page.title, page.dates        # they may stand after the wall
    return shown


def _transcript(found: "captions.Transcript", headers: dict, today) -> Page:
    """A transcript as text, one block per half minute after the line of its time. What the file says beside
    the speech is hidden text: only the scan reads it."""
    page = Page(kind="text", hidden_text=found.notes)
    blocks = [_safe_block(textcache.Block("text", 0, line)) for line in found.lines()]
    page.blocks = [block for block in blocks if block is not None]
    page.text_chars = _chars(page.blocks)
    page.dates["modified"] = _header_date(headers, today)
    return page


def _json_value(text: str) -> object:
    """The value of a JSON that its server calls text, or None."""
    if text[:20].strip().startswith(("{", "[")):
        try:
            return json.loads(text)
        except (ValueError, RecursionError):
            pass
    return None


def _segments(value: object, headers: dict, today) -> Page | None:
    """The page of a JSON transcript, or None. What the JSON says beside its segments stands before the speech; its whole text
    is left out only when the segments hold it."""
    found = captions.from_json(value)
    if found is None or not found.parts:
        return None
    page = _transcript(found, headers, today)
    if isinstance(value, dict):
        words = "".join("".join(str(one.get(key) or "") for key in ("body", "text")) for one in value["segments"]
                        if isinstance(one, dict))
        rest = {name: held for name, held in value.items() if name != "segments" and not (
            name == "text" and isinstance(held, str) and "".join(held.split()) in "".join(words.split()))}
        lines: list[str] = []
        _json_lines(rest, "", 0, lines)
        blocks = [_safe_block(textcache.Block("text", 0, line)) for line in lines]
        page.blocks = [block for block in blocks if block is not None] + page.blocks
        page.text_chars = _chars(page.blocks)
    return page


def _data(text: str, xml: bool, headers: dict, today, linked: list) -> Page:
    """A table or an XML document as text, one block per line; the comments of XML are hidden text."""
    page = Page(kind="text")
    if xml:
        page.hidden_text = "\n".join(_XML_COMMENT.findall(text))
        text = _XML_COMMENT.sub(" ", text)
    # The transcripts a feed links stand first, one per line: a feed is often a single line of markup.
    blocks = [_safe_block(textcache.Block("text", 0, line)) for line in linked + text.splitlines()]
    page.blocks = [block for block in blocks if block is not None]
    page.text_chars = _chars(page.blocks)
    page.dates["modified"] = _header_date(headers, today)
    return page


INVERTED_INDEX, INDEX_TEXT = "abstract_inverted_index", "abstract"


def _json(body: bytes, headers: dict, today) -> Page:
    """A JSON answer (a record of a registry, such as Crossref's) as text: one line per value, or per object
    that holds only plain values, each after its path. A body that does not parse gives no blocks."""
    lines: list[str] = []
    try:
        value = json.loads(body.decode("utf-8-sig"))
        page = _segments(value, headers, today)
        if page is not None:
            return page
        _json_lines(value, "", 0, lines)
    except (ValueError, RecursionError):
        return Page(kind="other")
    blocks = [_safe_block(textcache.Block("text", 0, line)) for line in lines]
    blocks = [b for b in blocks if b is not None]
    page = Page(kind="text", blocks=blocks, text_chars=_chars(blocks))
    page.dates["modified"] = _header_date(headers, today)
    return page


def _json_scalar(value) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return " ".join(str(value).split())


def _json_date(value) -> str | None:
    """Crossref's {"date-parts": [[2026, 11, 11]]} as 2026-11-11, or None."""
    parts = value.get("date-parts") if isinstance(value, dict) else None
    if not (isinstance(parts, list) and len(parts) == 1 and isinstance(parts[0], list) and 1 <= len(parts[0]) <= 3):
        return None
    if not all(isinstance(n, int) and not isinstance(n, bool) and 0 < n < 10000 for n in parts[0]):
        return None
    return "-".join(("%04d" if i == 0 else "%02d") % n for i, n in enumerate(parts[0]))


def _json_index(value) -> str | None:
    """OpenAlex's abstract_inverted_index ({word: [positions]}) as the abstract's running text, or None."""
    if not isinstance(value, dict) or not value:
        return None
    placed: dict = {}
    for word, spots in value.items():
        if not isinstance(spots, list) or not spots:
            return None
        for spot in spots:
            if not isinstance(spot, int) or isinstance(spot, bool) or spot < 0:
                return None
            placed[spot] = word
    return " ".join(" ".join(placed[spot] for spot in sorted(placed)).split()) or None


def _json_lines(value, path: str, depth: int, lines: list) -> None:
    if depth > JSON_MAX_DEPTH or len(lines) >= JSON_MAX_LINES:
        return
    label = path + ": " if path else ""
    plain = _json_scalar(value) or _json_date(value)
    if plain:
        lines.append(label + plain)
    elif isinstance(value, dict) and value:
        flat = [(key, _json_scalar(item)) for key, item in value.items()]
        if path and all(text is not None or item in (None, [], {}) for (_, text), item in zip(flat, value.values())):
            joined = "; ".join("%s: %s" % (key, text) for key, text in flat if text)
            if joined:
                lines.append(label + joined)
            return
        for key, item in value.items():
            text = _json_index(item) if key == INVERTED_INDEX else None
            _json_lines(text or item, path + "." + (INDEX_TEXT if text else key) if path
                        else (INDEX_TEXT if text else key), depth + 1, lines)
    elif isinstance(value, list) and value:
        texts = [_json_scalar(item) for item in value]
        if all(text is not None for text in texts):
            lines.append(label + "; ".join(text for text in texts if text))
            return
        for item in value:
            _json_lines(item, path, depth + 1, lines)


# A box for the PDF tool, which reads files strangers made: the system's programs read-only, an empty /tmp, no
# home folder, no project, no network, no other process.
SANDBOX_TOOL = "bwrap"
SANDBOX = ("--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
           "--ro-bind-try", "/etc/fonts", "/etc/fonts", "--tmpfs", "/tmp", "--unshare-all", "--die-with-parent",
           "--new-session", "--clearenv", "--setenv", "LANG", "C.UTF-8")


def _boxed(env, argv: list) -> list:
    """argv inside the sandbox when the system has one that starts, else argv as it is. The box is tried with a
    program that does nothing, never by running the PDF again outside it."""
    which = getattr(env, "which", None)
    box = which(SANDBOX_TOOL) if callable(which) and argv[0].startswith("/usr/") else None
    if not isinstance(box, str) or not box:
        return argv
    status, _output = env.run_process([box, *SANDBOX, "/usr/bin/true"], stdin=b"", timeout=10.0, max_output=1024)
    return [box, *SANDBOX, *argv] if status == 0 else argv


def _pdf(body: bytes, env, pdftotext, timeout_s, max_output) -> Page:
    """PDF text through pdftotext when the tool is present: list argv, in a sandbox when there is one, the
    body on stdin (never a file on disk), a timeout and an output cap. A missing tool, a failure, a timeout or an output over the cap gives no blocks."""
    page = Page(kind="pdf")
    if not isinstance(pdftotext, str) or not pdftotext or env is None:
        return page
    argv = [pdftotext, "-enc", "UTF-8", "-eol", "unix", "-q", "-", "-"]
    try:
        status, output = env.run_process(_boxed(env, argv), stdin=body, timeout=timeout_s, max_output=max_output)
    except Exception:  # a process that cannot be run gives no text
        return page
    if status != 0 or not isinstance(output, (bytes, bytearray)):
        # The part that came is not kept: a quote from the rest would read as not on the page.
        page.over_limit = status == -1 and bool(output)
        return page
    text = bytes(output).decode("utf-8", "replace")
    sheets = text.split("\f")
    if len(sheets) > 1 and not sheets[-1].strip():
        sheets.pop()  # every page ends with a form feed
    for sheet in sheets:
        blocks: list = []
        paragraph: list[str] = []
        for line in sheet.split("\n"):
            if line.strip():
                paragraph.append(line)
                continue
            _add_paragraph(blocks, paragraph)
            paragraph = []
        _add_paragraph(blocks, paragraph)
        page.sheets.append(blocks)
    return _join_sheets(page)


def _join_sheets(page: Page) -> Page:
    page.blocks = [block for sheet in page.sheets for block in sheet]
    page.text_chars = _chars(page.blocks)
    return page


def _add_paragraph(blocks: list, lines: list) -> None:
    if lines:
        block = _safe_block(textcache.Block("text", 0, " ".join(" ".join(lines).split())))
        if block is not None:
            blocks.append(block)


def _safe_block(block):
    """A block whose text does not begin like a heading line of the cache, unless it is a heading.

    The cache marks headings with leading '#' marks; page text that starts that way loses its marks so
    that only real headings read as headings."""
    text = " ".join(block.text.split())
    # The cache turns control characters into spaces and strips the ends, so they cannot hide the marks.
    probe = " ".join(_CONTROLS.sub(" ", text).split())
    if _HEADING_LIKE.match(probe):
        text = probe.lstrip("# ")
    if not text:
        return None
    return textcache.Block(block.kind, block.level, text)


def _chars(blocks: list) -> int:
    if not blocks:
        return 0
    return sum(len(b.text) for b in blocks) + len(blocks) - 1


# ---------------------------------------------------------------- bytes, types and encodings

def _bytes(body) -> bytes:
    if isinstance(body, bytes):
        return body
    if isinstance(body, (bytearray, memoryview)):
        return bytes(body)
    if isinstance(body, str):
        return body.encode("utf-8", "replace")
    return b""


def _headers(headers) -> dict:
    """Header names in lower case; values as strings; anything else left out."""
    found = {}
    if isinstance(headers, dict):
        for name, value in headers.items():
            if isinstance(name, str) and isinstance(value, str):
                found[name.strip().lower()[:200]] = value[:MAX_FIELD_CHARS]
    return found


def _main_type(content_type) -> str | None:
    if not isinstance(content_type, str):
        return None
    return content_type[:200].split(";", 1)[0].strip().lower()


def _charset(content_type) -> str | None:
    if not isinstance(content_type, str):
        return None
    match = _CHARSET_PARAM.search(content_type[:200])
    return match.group(1) if match else None


def _sniff(body: bytes) -> str:
    head = body[:SNIFF_BYTES]
    low = head.lower().lstrip()
    if low.startswith(b"\xef\xbb\xbf"):
        low = low[3:].lstrip()
    for mark in (b"<!doctype html", b"<html", b"<head", b"<body", b"<title", b"<meta", b"<p>", b"<div"):
        if mark in low:
            return "text/html"
    if b"\x00" in head:
        return "other"
    return "text/plain"


def _codec(label) -> str | None:
    """The codec of a declared charset label when it is one a page may use, else None."""
    if not isinstance(label, str):
        return None
    label = label.strip().strip("\"'")
    if _LABEL.match(label) is None:
        return None
    try:
        name = codecs.lookup(_UNKNOWN.get(label.lower(), label)).name
    except LookupError:
        return None
    if name in _AS_CP1252:
        return "cp1252"
    name = _WIDER.get(name, name)
    return name if name in ALLOWED_CODECS else None


def _decode(body: bytes, charset, *, sniff_meta: bool) -> str:
    """Text of a body: byte-order mark, then the declared charset, then a meta declaration, then UTF-8,
    then Windows-1252. Invalid sequences become U+FFFD; nothing raises."""
    if body.startswith(b"\xef\xbb\xbf"):
        return body[3:].decode("utf-8", "replace")
    if body.startswith(b"\xff\xfe"):
        return body[2:].decode("utf-16-le", "replace")
    if body.startswith(b"\xfe\xff"):
        return body[2:].decode("utf-16-be", "replace")
    name = _codec(charset)
    if name is None and sniff_meta:
        match = _META_CHARSET.search(body[:SNIFF_BYTES])
        if match:
            name = _codec(match.group(1).decode("ascii", "replace"))
            if name in ("utf-16-le", "utf-16-be"):
                name = "utf-8"   # a page cannot declare UTF-16 inside itself
    if name is not None:
        try:
            return body.decode(name, "replace")
        except (LookupError, ValueError):
            pass
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return body.decode("cp1252", "replace")


# ---------------------------------------------------------------- dates

def _today_limit(env) -> str | None:
    """The latest date a page may carry: the run's clock plus a day of time-zone slack."""
    try:
        return (env.now() + timedelta(days=DATE_SLACK_DAYS)).date().isoformat()
    except Exception:  # without a clock no date is refused for lying in the future
        return None


def _date_value(raw, today) -> str | None:
    """YYYY-MM-DD, YYYY-MM or YYYY from a date text; None when it does not parse or lies in the future."""
    if not isinstance(raw, str):
        return None
    raw = raw.strip()[:DATE_VALUE_CHARS]
    found = facts.dates(raw)
    if not found:
        return None
    value = found[0][0]
    if today is not None and value > today[:len(value)]:
        return None
    return value


def _header_date(headers: dict, today) -> dict:
    """The Last-Modified header as a modified date; never a publication date."""
    raw = headers.get("last-modified")
    if not isinstance(raw, str):
        return dict(UNKNOWN_DATE)
    try:
        moment = parsedate_to_datetime(raw.strip()[:DATE_VALUE_CHARS])
    except (TypeError, ValueError, IndexError, OverflowError):
        return dict(UNKNOWN_DATE)
    if moment is None:
        return dict(UNKNOWN_DATE)
    value = moment.date().isoformat()
    if not 1000 <= moment.year <= 2999 or (today is not None and value > today):
        return dict(UNKNOWN_DATE)
    return {"value": value, "method": "http-header"}


# ---------------------------------------------------------------- HTML reader

class _Reader:
    """A linear, non-recursive reading of HTML into visible blocks and hidden text.

    Open elements are a list, never a call stack; an end tag closes the nearest open element of its
    name, or is ignored when none is open, so the total work is proportional to the markup. Visible
    text inside any hidden element stays hidden, whatever markup it holds."""

    def __init__(self, headers: dict, today, paid: frozenset | None = None, addresses=()) -> None:
        self.headers = headers
        self.today = today
        self.addresses = addresses      # of the page: the one that was asked for and the one where it ended
        self.paid = paid                # classes and IDs of the paid part of the page, whose text is left out
        self.paid_selectors: list = []  # as its metadata gives them
        self.unread_part = False        # its metadata names a part that cannot be found by a selector
        self.part_open = False          # a part in the attributes of the page, until its selector comes
        self.part_paid = False          # its metadata names a part, or says that one is not free
        self.says_paid = False          # something of the page, whatever it is, is not free
        self.articles: list = []        # [kind, free or not, address] of the nodes of the metadata that may be the page or its article
        self.items: list = []           # the open elements with an itemscope: [place in stack, where it stands (_OWN ...), its article]
        self.paid_study = False
        self.stack: list = []           # (name, flags, heading level, visible count at push)
        self.sizes: list = []           # of each one, whether its letters have size 0
        self.open: dict = {}            # name -> stack positions of the open elements of that name
        self.scope_at: list = []        # stack positions of open scope-bounding elements
        self.table_scope_at: list = []  # the same for table parts
        self.special_at: list = []      # stack positions of open special elements
        self.c = [0] * _NFLAGS
        self.levels: list = []
        self.overflow = 0
        self.buf: list = []
        self.buf_text = False
        self.pending: str | None = None
        # "start" or "end" of a superscript, until the next visible text; "sign" after one that opens with its sign
        self.edge: str | None = None
        self.hbuf: list = []
        self.hidden_parts: list = []
        self.fbuf: list = []
        self.folded_parts: list = []
        self.blocks: list = []
        self.visible_count = 0
        self.content_text = False
        self.empty_root = False
        self.script_src = False
        self.noscript_js = False
        self.password = False
        self.challenge_mark = False
        self.shown_field = self.solution_field = self.challenge_field = False
        self.signs: list = []           # addresses and labels of links, buttons and fields
        self.sign_chars = 0
        self.label = None               # the open button or link: [its element, the pieces of its text, its address]
        self.links: dict = {}           # the text of each button and link, lower case -> its addresses
        self.named: list = []           # the names that buttons, links, images and fields carry in their attributes
        self.labels: list = []          # the texts of the buttons and links, lower case
        self.paywall_marker = False
        self.at = self.buf_at = 0       # where in the page the reading is, and where the text of buf begins
        self.wall_box: list | None = None  # the open element named after the paywall: [its place in stack, where it begins, its words]
        self.wall: int | None = None    # where the first wall begins: such an element with a phrase of a paywall, or a text that is one
        self.walls = 0                  # the elements named after the paywall
        # The open elements that cover the page: [place in stack, walls before it, and characters and pieces of covers_said before it].
        self.covers: list = []
        self.covers_said: list = []
        self.covers_chars = 0
        self.covered = False            # one of them says that the article ends there
        self.not_free = False           # its metadata says that the page is paid, or a part of it
        self.title: str | None = None
        self.meta_title: str | None = None
        self.publisher: str | None = None
        self.publisher_rank = len(META_PUBLISHER) + 1
        self.language: str | None = None
        self.licence: str | None = None
        self.canonical: str | None = None
        self.doi: str | None = None
        self.candidates = {"published": [], "modified": []}
        self.seq = 0
        self.time_capture: list | None = None   # [kind, rank, parts, chars]
        self.plain_time = False

    # -------------------------------------------------- scanning

    def read(self, s: str) -> Page:
        n = len(s)
        i = 0
        tags = 0
        while i < n:
            lt = s.find("<", i)
            self.at = i
            if lt == -1:
                self.text(s[i:])
                break
            if lt > i:
                self.text(s[i:lt])
            if tags >= MAX_TAGS:
                self.hidden_piece(s[lt:])
                break
            tags += 1
            self.at = lt
            i = self.markup(s, lt)
        return self.finish()

    def markup(self, s: str, lt: int) -> int:
        n = len(s)
        nxt = s[lt + 1:lt + 2]
        if nxt == "!":
            if s.startswith("<!--", lt):
                if s.startswith("<!-->", lt):
                    return lt + 5
                if s.startswith("<!--->", lt):
                    return lt + 6
                end = s.find("-->", lt + 4)
                stop = n if end == -1 else end
                self.hidden_piece(s[lt + 4:stop])
                return n if end == -1 else end + 3
            end = s.find(">", lt + 2)
            return n if end == -1 else end + 1
        if nxt == "?":
            end = s.find(">", lt + 2)
            return n if end == -1 else end + 1
        if nxt == "/":
            match = _NAME.match(s, lt + 2)
            end = s.find(">", lt + 2)
            stop = n if end == -1 else end + 1
            if match is not None:
                self.end_tag(s[match.start():min(match.end(), match.start() + MAX_NAME_CHARS)].lower())
            return stop
        match = _NAME.match(s, lt + 1)
        if match is None:
            self.text("<")
            return lt + 1
        name = s[match.start():min(match.end(), match.start() + MAX_NAME_CHARS)].lower()
        attrs, j, self_closing = self.attributes(s, match.end())
        return self.start_tag(name, attrs, self_closing, s, j)

    def attributes(self, s: str, j: int):
        """Attributes of a start tag (first MAX_ATTRS, values cut at MAX_ATTR_CHARS) and the position
        after the tag. An unclosed quote runs to the end of the document, as in a browser."""
        n = len(s)
        attrs: dict = {}
        while True:
            j = _ATTR_SKIP.match(s, j).end()
            if j >= n:
                return attrs, n, False
            if s[j] == ">":
                return attrs, j + 1, s[j - 1] == "/"
            match = _ATTR_NAME.match(s, j)
            name = s[j:min(match.end(), j + MAX_NAME_CHARS)].lower()
            j = match.end()
            value = ""
            eq = _ATTR_EQ.match(s, j)
            if eq is not None:
                j = eq.end()
                if j < n and s[j] in "\"'":
                    close = s.find(s[j], j + 1)
                    stop = n if close == -1 else close
                    value = s[j + 1:min(stop, j + 1 + MAX_ATTR_CHARS)]
                    j = n if close == -1 else close + 1
                else:
                    end = _UNQUOTED.match(s, j).end()
                    value = s[j:min(end, j + MAX_ATTR_CHARS)]
                    j = end
            if len(attrs) < MAX_ATTRS and name not in attrs:
                attrs[name] = html.unescape(value) if "&" in value else value

    def raw_end(self, s: str, name: str, j: int) -> tuple:
        """Content of a raw-text element and the position after its end tag."""
        match = _RAWTEXT_END[name].search(s, j)
        if match is None:
            return s[j:], len(s)
        end = s.find(">", match.end())
        return s[j:match.start()], (len(s) if end == -1 else end + 1)

    # -------------------------------------------------- tags

    def start_tag(self, name: str, attrs: dict, self_closing: bool, s: str, j: int) -> int:
        foreign = self.c[_FOREIGN] > 0
        if not self.challenge_mark:
            marks = " ".join(attrs.get(key) or "" for key in ("id", "class", "name", "action", "src")).lower()
            self.challenge_mark = _CHALLENGE_MARK.search(marks) is not None
        role = (attrs.get("role") or "").strip().lower()
        if (name in ACCESS_TAGS or role == "button") and self.sign_chars < MAX_SIGN_CHARS:
            signs = " ".join(attrs.get(key) or "" for key in ACCESS_ATTRS)[:1000].lower()
            self.sign_chars += len(signs)
            self.signs.append(signs)
            if (attrs.get("type") or "").strip().lower() != "hidden":
                self.named += [_collapse(attrs[key][:1000]).lower() for key in NAME_ATTRS if attrs.get(key)]
            if name == "input" and (attrs.get("type") or "").strip().lower() in ("submit", "button"):
                self.labels.append(_collapse(attrs.get("value") or "").lower())
            elif name in ("a", "button") or role == "button":
                self.label = [name, [], (attrs.get("href") or "").strip()]
        if name in ("input", "textarea", "select"):
            self.form_field(attrs)
        if name in _RAWTEXT_END and not (foreign and name == "title"):
            content, after = self.raw_end(s, name, j)
            self.raw_element(name, attrs, content)
            return after
        if name == "html" and self.language is None:
            self.set_language(attrs.get("lang") or attrs.get("xml:lang"))
        if "itemprop" in attrs:
            self.paid_item(attrs)
        if name == "meta":
            self.meta(attrs)
            return j
        if name == "link":
            self.link(attrs)
            return j
        if name == "input" and attrs.get("type", "").strip().lower() == "password":
            self.password = True
        if name == "br":
            self.text("\n", raw=True)
            return j
        marker = (attrs.get("class", "") + " " + attrs.get("id", "")).lower()
        if PAYWALL_MARKER in marker:
            self.paywall_marker = True
        if "itemprop" in attrs and "content" in attrs:
            self.meta({"itemprop": attrs["itemprop"], "content": attrs["content"]})
        if name == "a" and "license" in attrs.get("rel", "").lower().split() and self.licence is None:
            self.licence = _field(attrs.get("href"), MAX_LINK_CHARS)
        if name in VOID_TAGS:
            if name in BLOCK_TAGS:
                self.boundary(name)
            return j
        if self_closing and (foreign or name in FOREIGN_TAGS):
            return j
        if self.overflow or len(self.stack) >= MAX_DEPTH:
            self.flush_hidden()
            self.overflow += 1
            return j
        self.implied(name)
        flags, level, mark = self.flags_for(name, attrs)
        if name in BLOCK_TAGS:
            self.boundary(name)
        if flags & (1 << _HIDDEN):
            self.flush_hidden()
        parent = self.items[-1] if self.items else None
        self.push(name, flags, level, mark)
        size = self.without_size(attrs)
        if size != (bool(self.sizes) and self.sizes[-1]):
            self.flush_hidden()
        self.sizes.append(size)
        if name not in ("html", "body"):
            if PAYWALL_MARKER in marker:
                self.walls += 1
                self.wall_box = self.wall_box or [len(self.stack) - 1, self.at, []]
            if self.covers_page(name, attrs, marker):
                self.covers.append([len(self.stack) - 1, self.walls, self.covers_chars, len(self.covers_said)])
        if "itemscope" in attrs:
            self.item_start(attrs, parent)
        if name == "time":
            self.time_start(attrs)
        return j

    @staticmethod
    def covers_page(name: str, attrs: dict, marker: str) -> bool:
        """A window over the page. A dialog without "open" is not shown."""
        if name == "dialog":
            return "open" in attrs
        return bool(_COVERS.search(marker + " " + attrs.get("role", "").lower()) or attrs.get("aria-modal", "").strip().lower() == "true"
                    or _STYLE_FIXED.search(_strip_css_comments(attrs.get("style", "").lower())))

    def form_field(self, attrs: dict) -> None:
        name, kind = (attrs.get("name") or "").lower(), (attrs.get("type") or "").strip().lower()
        if kind in ("submit", "button", "image", "reset"):
            return                                           # nobody writes in it
        if kind != "hidden" and not self.hidden:
            self.shown_field = True
        elif _SOLUTION_FIELD.match(name):
            self.solution_field = self.solution_field or not attrs.get("value")
        elif "challenge" in name:
            self.challenge_field = True

    def raw_element(self, name: str, attrs: dict, content: str) -> None:
        if name == "title":
            text = _collapse(html.unescape(content[:MAX_FIELD_CHARS * 4]))
            if self.title is None and text:
                self.title = text[:MAX_FIELD_CHARS]
            self.hidden_piece(text)
            return
        if name == "textarea":
            if self.hidden_by_attrs(attrs) or self.without_size(attrs) or self.paid is not None and self.in_paid_part(name, attrs):
                self.hidden_piece(html.unescape(content))
            else:
                self.boundary("div")
                self.text(content)
                self.boundary("div")
            return
        if name == "script":
            if attrs.get("src", "").strip():
                self.script_src = True
            if "ld+json" in attrs.get("type", "").lower():
                self.jsonld(content)
        if name == "noscript":
            low = content[:CHALLENGE_SCAN_BYTES].lower()
            if any(phrase in low for phrase in NOSCRIPT_PHRASES):
                self.noscript_js = True
        self.hidden_piece(content)

    def end_tag(self, name: str) -> None:
        # Past the structural limits the rest of the markup stays hidden: an end tag cannot reopen it.
        if self.overflow:
            return
        if self.label is not None and name == self.label[0]:
            self.labels.append(_collapse("".join(self.label[1])).lower())
            self.links.setdefault(self.labels[-1], []).append(self.label[2])
            self.label = None
        if name == "br":
            self.text("\n", raw=True)
            return
        opened = self.open.get(name)
        if not opened or name in INERT_END_TAGS or not self.closes(name, opened[-1]):
            if name in BLOCK_TAGS:
                self.boundary(name)
            return
        target = opened[-1]
        while len(self.stack) > target:
            self.pop()

    def closes(self, name: str, target: int) -> bool:
        """Whether an end tag closes its nearest open element, as HTML parsing decides: a special element's
        end tag only within its scope; an ordinary element's end tag never across an open special element.
        So an end tag never ends a hidden element that a browser keeps open."""
        if name in SPECIAL_TAGS:
            bounds = self.table_scope_at if name in TABLE_PART_TAGS else self.scope_at
            limit = bounds[-1] if bounds else -1
            if name == "li":
                for lister in ("ul", "ol"):
                    if self.open.get(lister):
                        limit = max(limit, self.open[lister][-1])
            return limit <= target
        return not self.special_at or self.special_at[-1] < target

    def implied(self, name: str) -> None:
        """End tags that HTML leaves out: an open paragraph before a block, a list item before the next,
        a cell before the next, a row before the next, a heading before a heading."""
        if self.stack and self.stack[-1][0] == "p" and name in P_CLOSERS:
            self.pop()
        if name == "li":
            self.close_nearest(("li",), _ITEM_STOPS)
        elif name in ("dt", "dd"):
            self.close_nearest(("dt", "dd"), _DEF_STOPS)
        elif name == "tr":
            self.close_nearest(("tr",), ("table",))
        elif name in CELL_TAGS:
            self.close_nearest(("td", "th"), ("tr", "table"))
        elif name in ("thead", "tbody", "tfoot"):
            self.close_nearest(("thead", "tbody", "tfoot"), ("table",))
        elif name in HEADING_TAGS and self.stack and self.stack[-1][0] in HEADING_TAGS:
            self.pop()

    def close_nearest(self, targets: tuple, stops: tuple) -> None:
        stack = self.stack
        low = max(len(stack) - IMPLIED_SCAN, 0)
        for k in range(len(stack) - 1, low - 1, -1):
            name = stack[k][0]
            if name in targets:
                while len(stack) > k:
                    self.pop()
                return
            if name in stops:
                return

    def flags_for(self, name: str, attrs: dict) -> tuple:
        flags = 0
        level = 0
        mark = -1
        # A template never renders; a title reached here belongs to inline graphics and is a tooltip.
        paid = self.paid is not None and self.in_paid_part(name, attrs)
        style = _strip_css_comments((attrs.get("style") or "").lower())
        faded = _STYLE_FADED.search(style) is not None
        # A window that is still to come: open, it would be taken for one that closes the page.
        window = faded and self.covers_page(name, attrs, (attrs.get("class", "") + " " + attrs.get("id", "")).lower())
        apart = faded and (name in _IN_A_SENTENCE or _STYLE_UNTOUCHED.search(style) is not None)
        if paid or name in ("template", "title") or window or apart or self.hidden_by_attrs(attrs):
            flags |= 1 << _HIDDEN
            if not paid and name not in ("template", "title"):
                flags |= 1 << _FOLDED
        if name in ("pre", "listing"):
            flags |= 1 << _PRE
        if name in CELL_TAGS:
            flags |= 1 << _CELL
        if name == "tr":
            flags |= 1 << _ROW
        if name in ITEM_TAGS:
            flags |= 1 << _ITEM
        if name in LIST_TAGS:
            flags |= 1 << _LIST
        if name in HEADING_TAGS:
            flags |= 1 << _HEADING
            level = HEADING_TAGS[name]
        if name in FOREIGN_TAGS:
            flags |= 1 << _FOREIGN
        if name in CONTENT_TAGS:
            flags |= 1 << _CONTENT
        if name in ROOT_TAGS or attrs.get("id", "").strip().lower() in ROOT_IDS:
            flags |= 1 << _ROOT
            mark = self.visible_count
        return flags, level, mark

    def in_paid_part(self, name: str, attrs: dict) -> bool:
        """An element the page's metadata calls paid, or one named after the paywall; never the whole page by the
        name of its root alone."""
        names = (attrs.get("class", "") + " " + attrs.get("id", "")).lower()
        return bool(self.paid.intersection(names.split())) or (
            PAYWALL_MARKER in names and name not in ("html", "body"))

    @staticmethod
    def hidden_by_attrs(attrs: dict) -> bool:
        """The hidden attribute, aria-hidden, or inline hiding and off-screen positioning in the style."""
        if "hidden" in attrs:
            return True
        if attrs.get("aria-hidden", "").strip().lower() == "true":
            return True
        style = attrs.get("style")
        if not style:
            return False
        style = _strip_css_comments(style.lower())
        if any(pattern.search(style) for pattern in _STYLE_HIDDEN):
            return True
        if _STYLE_FADED.search(style) and "data-w-id" not in attrs and not _STYLE_MOVES.search(style):
            return True
        if _STYLE_ZERO_BOX.search(style) and _STYLE_OVERFLOW_HIDDEN.search(style):
            return True
        for match in _STYLE_OFFSET.finditer(style):
            if int(match.group(1)) >= _OFFSET_MIN.get(match.group(2), 500):
                return True
        return False

    def without_size(self, attrs: dict) -> bool:
        """Whether the letters of an element have size 0: its own, or that of the element that holds it. A part of 0 is 0."""
        held = bool(self.sizes) and self.sizes[-1]
        own = [(bool(first), size.strip()) for size, first in _FONT_SIZE.findall(_strip_css_comments((attrs.get("style") or "").lower()))]
        own = [(first, _NO_SIZE.fullmatch(size) is not None) for first, size in own if _NO_SIZE.fullmatch(size) or _OWN_SIZE.fullmatch(size)]
        return max(enumerate(own), key=lambda one: (one[1][0], one[0]))[1][1] if own else held

    def push(self, name: str, flags: int, level: int, mark: int) -> None:
        at = len(self.stack)
        if name == "sup":
            self.edge = "start"
        self.stack.append((name, flags, level, mark))
        self.open.setdefault(name, []).append(at)
        if name in SCOPE_TAGS:
            self.scope_at.append(at)
        if name in TABLE_SCOPE_TAGS:
            self.table_scope_at.append(at)
        if name in SPECIAL_TAGS:
            self.special_at.append(at)
        if flags:
            self.count(flags, 1)
            if flags & (1 << _HEADING):
                self.levels.append(level)

    def pop(self) -> None:
        name, flags, level, mark = self.stack[-1]
        if name in BLOCK_TAGS:
            self.boundary(name)
        if flags & (1 << _HIDDEN):
            self.flush_hidden()
        self.stack.pop()
        if self.sizes.pop() != (bool(self.sizes) and self.sizes[-1]):
            self.flush_hidden()
        if self.covers and len(self.stack) == self.covers[-1][0]:
            self.end_cover()
        if self.items and len(self.stack) == self.items[-1][0]:
            self.items.pop()
        if self.wall_box is not None and len(self.stack) == self.wall_box[0]:
            self.end_wall_box()
        if name == "sup":
            self.edge = None if self.edge == "start" else "end"        # "start": it showed no text
        elif name == "msup":
            self.edge = "end"
        elif self.stack and self.stack[-1][0] == "msup":
            self.edge = "start"        # in a formula, the exponent is the element after the base
        self.open[name].pop()
        if name in SCOPE_TAGS:
            self.scope_at.pop()
        if name in TABLE_SCOPE_TAGS:
            self.table_scope_at.pop()
        if name in SPECIAL_TAGS:
            self.special_at.pop()
        if flags:
            self.count(flags, -1)
            if flags & (1 << _HEADING) and self.levels:
                self.levels.pop()
            if flags & (1 << _ROOT) and self.visible_count == mark:
                self.empty_root = True
        if name == "time":
            self.time_end()

    def end_wall_box(self) -> None:
        _place, begins, words = self.wall_box
        self.wall_box = None
        said = _collapse("".join(words)).lower()
        if any(phrase in said for phrase in PAYWALL_PHRASES):
            self.wall = begins if self.wall is None else min(begins, self.wall)

    def end_cover(self) -> None:
        """A window closes the page when it says that the article goes on for who pays. An element with the text of an article is no window, and
        one that is not named after the paywall must say it beyond doubt."""
        _place, walls, chars, begins = self.covers.pop()
        if not self.covered and self.covers_chars - chars <= ARTICLE_CHARS:
            said = _collapse("".join(self.covers_said[begins:])).lower()
            named = self.wall_box is not None or self.walls > walls
            self.covered = any(phrase in said and phrase not in _OFFERS for phrase in (PAYWALL_PHRASES if named else _GO_ON))
        if not self.covers:
            self.covers_said, self.covers_chars = [], 0

    def count(self, flags: int, step: int) -> None:
        c = self.c
        for index in range(_NFLAGS):
            if flags >> index & 1:
                c[index] += step

    @property
    def hidden(self) -> bool:
        return self.c[_HIDDEN] > 0 or self.overflow > 0 or bool(self.sizes) and self.sizes[-1]

    # -------------------------------------------------- text and blocks

    def text(self, t: str, *, raw: bool = False) -> None:
        if not t:
            return
        if not raw and "&" in t:
            t = html.unescape(t)
        if self.label is not None and len(self.label[1]) < LABEL_CHARS:
            self.label[1].append(t[:LABEL_CHARS])
        capture = self.time_capture
        if capture is not None and capture[3] < TIME_TEXT_CHARS:
            piece = t[:TIME_TEXT_CHARS - capture[3]]
            capture[2].append(piece)
            capture[3] += len(piece)
        if self.hidden and not (t.isspace() and not self.c[_HIDDEN] and not self.overflow):
            self.hbuf.append(t)
            # Folded: everything that hides this text is an attribute, never a template or the structural limits.
            if self.c[_FOLDED] == self.c[_HIDDEN] and not self.overflow:
                self.fbuf.append(t)
            return
        blank = t.isspace()
        if not blank and self.pending is not None:
            self.buf.append(self.pending)
            self.pending = None
        if blank and self.open.get("msup"):
            return              # between the elements of a formula, a space or a line break is only layout
        if self.edge is not None:
            self.superscript(t)
        if not self.buf:
            self.buf_at = self.at
        if self.wall_box is not None:
            self.wall_box[2].append(t)
        if self.covers:
            self.covers_said.append(t)
            self.covers_chars += len(t)
        self.buf.append(t)
        if not blank:
            self.buf_text = True
            self.visible_count += 1
            if self.c[_CONTENT]:
                self.content_text = True

    def superscript(self, t: str) -> None:
        """Keep a superscript number apart from the figure it touches: 10<sup>6</sup> is not 106, 25 with note 2 is not
        252, and 45 with note 12 after its full stop is not 45.12. Exponents and notes look alike in markup,
        so both get the caret. A sign in an element of its own waits for its number."""
        edge, self.edge = self.edge, None
        before = "".join(self.buf[-3:])
        if edge == "start" and _FIGURE_END.search(before):
            if _SUPERSCRIPT.match(t):
                self.buf.append("^")
            elif _SIGN.fullmatch(t):
                self.edge = "sign"
        elif edge == "sign" and t[0].isdecimal():
            self.buf.insert(len(self.buf) - 1, "^")
        elif edge == "end" and t[0].isdecimal() and before[-1:].isdecimal():
            self.buf.append(" ")

    def boundary(self, name: str) -> None:
        """A block edge. Inside a table row, cells are joined with ' | ' and inner blocks with a space."""
        c = self.c
        if name in ROW_BOUNDARY_TAGS:
            self.flush()
        elif name in CELL_TAGS:
            if c[_CELL] or c[_ROW]:
                if self.buf_text:
                    self.pending = " | "
            else:
                self.flush()
        elif c[_CELL]:
            if self.buf_text and self.pending is None:
                self.pending = " "
        else:
            self.flush()
        self.flush_hidden()

    def kind(self) -> tuple:
        c = self.c
        if c[_PRE]:
            return "code", 0
        if c[_CELL] or c[_ROW]:
            return "cell", 0
        if c[_HEADING] and self.levels:
            return "heading", self.levels[-1]
        if c[_ITEM]:
            return "item", min(max(c[_LIST], 1), textcache.MAX_HEADING_LEVEL)
        return "text", 0

    def flush(self) -> None:
        if not self.buf:
            self.pending = None
            return
        raw = "".join(self.buf)
        had = self.buf_text
        self.buf = []
        self.buf_text = False
        self.pending = None
        if not had:
            return
        kind, level = self.kind()
        if kind == "code":
            for line in raw.splitlines():
                self.add_block("code", 0, line)
        else:
            self.add_block(kind, level, raw)

    def add_block(self, kind: str, level: int, text: str) -> None:
        block = _safe_block(textcache.Block(kind, level, text))
        if block is not None:
            self.blocks.append(block)
            if self.wall is None and any(phrase in block.text.lower() for phrase in _GO_ON):
                self.wall = self.buf_at

    def flush_hidden(self) -> None:
        if self.fbuf:
            folded = _collapse("".join(self.fbuf))
            self.fbuf = []
            if folded:
                self.folded_parts.append(folded)
        if self.hbuf:
            text = _collapse("".join(self.hbuf))
            self.hbuf = []
            if text:
                self.hidden_parts.append(text)

    def hidden_piece(self, text: str) -> None:
        self.flush_hidden()
        text = _collapse(text)
        if text:
            self.hidden_parts.append(text)

    # -------------------------------------------------- metadata

    def set_language(self, value) -> None:
        if isinstance(value, str):
            value = value.strip()
            if len(value) <= 35 and _LANG.match(value):
                self.language = value

    def meta(self, attrs: dict) -> None:
        key = (attrs.get("name") or attrs.get("property") or attrs.get("itemprop") or "").strip().lower()
        content = attrs.get("content")
        if not key or not isinstance(content, str):
            return
        if key in META_PUBLISHED:
            self.candidate("published", "meta", META_PUBLISHED.index(key), content)
        elif key in META_MODIFIED:
            self.candidate("modified", "meta", META_MODIFIED.index(key), content)
        elif key in META_TITLE:
            if self.meta_title is None:
                self.meta_title = _field(content, MAX_FIELD_CHARS)
        elif key in META_PUBLISHER:
            rank = META_PUBLISHER.index(key)
            if rank < self.publisher_rank and _field(content, MAX_FIELD_CHARS):
                self.publisher = _field(content, MAX_FIELD_CHARS)
                self.publisher_rank = rank
        elif key in META_LICENCE:
            if self.licence is None:
                self.licence = _field(content, MAX_FIELD_CHARS)
        elif key in META_DOI:
            value = content.strip()
            if self.doi is None and (key in ("citation_doi", "prism.doi") or value.lower().startswith(("doi:", "10."))):
                self.doi = _field(value, MAX_FIELD_CHARS)
        elif key == META_FREE and "itemprop" not in attrs:
            if _free(content) is False:
                self.not_free = True

    def link(self, attrs: dict) -> None:
        rel = attrs.get("rel", "").lower().split()
        href = attrs.get("href")
        if "canonical" in rel and self.canonical is None:
            self.canonical = _field(href, MAX_LINK_CHARS)
        if "license" in rel and self.licence is None:
            self.licence = _field(href, MAX_LINK_CHARS)

    def candidate(self, kind: str, method: str, rank: int, raw) -> None:
        self.seq += 1
        self.candidates[kind].append((_METHOD_ORDER[method], rank, self.seq, method, raw))

    def time_start(self, attrs: dict) -> None:
        prop = attrs.get("itemprop", "").lower()
        cls = attrs.get("class", "").lower()
        if "datepublished" in prop or "pubdate" in attrs or "published" in cls or "pubdate" in cls:
            kind, rank = "published", 0
        elif "datemodified" in prop or "updated" in cls or "modified" in cls:
            kind, rank = "modified", 0
        elif not self.plain_time:
            self.plain_time = True
            kind, rank = "published", 1
        else:
            return
        value = attrs.get("datetime")
        if isinstance(value, str) and value.strip():
            self.candidate(kind, "time-element", rank, value)
        else:
            self.time_capture = [kind, rank, [], 0]

    def time_end(self) -> None:
        capture = self.time_capture
        self.time_capture = None
        if capture is not None:
            self.candidate(capture[0], "time-element", capture[1], "".join(capture[2]))

    def jsonld(self, content: str) -> None:
        """Dates, publisher and free-access flag from JSON-LD, walked breadth first with a node budget."""
        if len(content) > MAX_JSONLD_CHARS:
            return self.unread_metadata(content)
        try:
            data = json.loads(content)
        except Exception:  # malformed, too deep or too large numbers: no metadata from it
            return self.unread_metadata(content)
        queue = deque([(data, _OWN)])
        seen = 0
        while queue and seen < MAX_JSONLD_NODES:
            node, place = queue.popleft()
            seen += 1
            if isinstance(node, list):
                queue.extend((one, place) for one in node[:MAX_JSONLD_NODES])
                continue
            if not isinstance(node, dict):
                continue
            names = {key.lower(): value for key, value in node.items() if isinstance(key, str)}
            self.node_free(_types(names.get("@type")), _free(names.get(META_FREE)), place, _address(names))
            for key, value in list(node.items())[:MAX_JSONLD_NODES]:
                low = key.lower() if isinstance(key, str) else ""
                if low == "datepublished" and isinstance(value, str):
                    self.candidate("published", "json-ld", 0, value)
                elif low == "datemodified" and isinstance(value, str):
                    self.candidate("modified", "json-ld", 0, value)
                elif low == "publisher" and self.publisher is None:
                    name = value.get("name") if isinstance(value, dict) else value
                    if isinstance(name, str) and _field(name, MAX_FIELD_CHARS):
                        self.publisher = _field(name, MAX_FIELD_CHARS)
                if low == "haspart" and value:
                    queue.extend(self.parts(names, place))
                elif isinstance(value, (dict, list)) and low != "speakable":     # its selectors name what may be read aloud
                    queue.append((value, self.place(low, place)))
            if "cssselector" in names and place != _ELSEWHERE and _free(names.get(META_FREE)) is not True:
                value = names["cssselector"]
                for one in value if isinstance(value, list) and value else [value]:
                    self.selector(one)
        if queue:
            self.unread_metadata(content)

    @staticmethod
    def place(key: str, place: int) -> int:
        """Where a node stands, by the name under which another one holds it and where that one stands."""
        return _ELSEWHERE if place == _ELSEWHERE or key in _ELSEWHERE_KEYS else place if key in _OWN_KEYS else _NEAR

    def node_free(self, types: list, free: bool | None, place: int, address: str | None) -> list | None:
        """Keep what a node says of its free access, and whether it may be the page or its article. Which one is, is known at the end."""
        if free is False and place != _ELSEWHERE:
            self.says_paid = True
            self.part_paid = self.part_paid or place == _PART
        kind = _kind(types) if place == _OWN else None
        if kind is None:
            return None
        self.articles.append([kind, free, address])
        return self.articles[-1]

    def parts(self, names: dict, place: int) -> list:
        """The parts of a node, each with where it stands. One that is a work of its own is about something else, and so is one that no selector
        names in an article that says it is free. A part that is not free and has no selector cannot be left out."""
        held, found = names["haspart"], []
        for part in held if isinstance(held, list) else [held]:
            low = {key.lower(): value for key, value in part.items() if isinstance(key, str)} if isinstance(part, dict) else {}
            named = "cssselector" in low
            if place == _ELSEWHERE or not named and (_free(names.get(META_FREE)) is True or not _is_part(_types(low.get("@type")))):
                found.append((part, _ELSEWHERE))
                continue
            found.append((part, _PART))
            if not named and _free(low.get(META_FREE)) is not True:
                self.unread_part = True
        return found

    def item_start(self, attrs: dict, parent: list | None) -> None:
        """An element that holds a node of the metadata in its attributes. Without an itemprop it stands by itself, wherever it is."""
        names, types = attrs.get("itemprop", "").lower().split(), attrs.get("itemtype", "").split()
        place = parent[1] if names and parent is not None else _OWN
        for name in names:
            if name == "haspart":
                place = _PART if place != _ELSEWHERE and _is_part(types) else _ELSEWHERE
            else:
                place = self.place(name, place)
        self.items.append([len(self.stack) - 1, place, self.node_free(types, None, place, _bare(attrs.get("itemid")))])

    def paid_item(self, attrs: dict) -> None:
        """What an attribute of the page says of its free access. Here every selector counts as one of a paid part."""
        names, value = attrs["itemprop"].lower().split(), attrs.get("content")
        _at, place, article = self.items[-1] if self.items else (0, _OWN, None)
        if article is not None and article[2] is None and {"url", "mainentityofpage"}.intersection(names):
            article[2] = _bare(attrs.get("href") or value or attrs.get("itemid"))
        if place == _ELSEWHERE:
            return
        if META_FREE in names:
            free = _free(attrs.get("href") if value is None else value)
            if free is False:
                self.node_free([], free, place, None)
                self.not_free = self.not_free or not self.items             # outside any node it speaks of the page
            if article is not None and article[1] is not False:
                article[1] = free
        if "haspart" in names and _is_part(attrs.get("itemtype", "").split()):
            self.unread_part = self.unread_part or self.part_open
            self.part_open = True
        if "cssselector" in names:
            self.selector(value)
            self.part_open = False

    def selector(self, value) -> None:
        self.part_paid = True
        if isinstance(value, str) and len(value) <= MAX_FIELD_CHARS and len(self.paid_selectors) < MAX_PAID_SELECTORS:
            self.paid_selectors.append(value)
        else:
            self.unread_part = True

    def unread_metadata(self, content: str) -> None:
        """Metadata that could not be read whole and speaks of a part."""
        low = content.lower()
        self.unread_part = self.unread_part or "cssselector" in low or "haspart" in low

    def settle(self) -> None:
        """What the metadata says of the page, once it is all read. Several articles, each with an address of its own, are a list: of them only
        the one with the address of this page is its article. A page need not repeat what one of its parts says."""
        if len({address for kind, _said, address in self.articles if kind != "page" and address is not None}) > 1:
            here = {_bare(address) for address in (self.canonical, *self.addresses)} - {None}
            here |= {address.partition("?")[0].rstrip("/") for address in here}
            self.articles = [one for one in self.articles if one[0] == "page" or one[2] is None or one[2] in here]
        paid = {kind for kind, free, _where in self.articles if free is False}
        self.not_free = self.not_free or bool(paid - {"study"}) or self.part_paid and self.says_paid
        self.paid_study = "study" in paid
        if any(free for _kind, free, _where in self.articles):
            self.covered = False                    # its site says that it is free: a style sheet shows that window when the free ones are spent

    # -------------------------------------------------- end of the page

    def finish(self) -> Page:
        self.flush()
        self.flush_hidden()
        while self.covers:
            self.end_cover()
        if self.wall_box is not None:
            self.end_wall_box()
        self.settle()
        if self.time_capture is not None:
            self.time_end()
        for name, flags, level, mark in self.stack:
            if flags & (1 << _ROOT) and self.visible_count == mark:
                self.empty_root = True
        blocks = self.blocks
        self.visible_dates(blocks)
        if self.language is None:
            header = self.headers.get("content-language", "").split(",")[0]
            self.set_language(header)
        visible = "\n".join(b.text for b in blocks).lower()
        heads = " ".join([self.title or ""] + [b.text for b in blocks if b.kind == "heading"]).lower()
        chars = _chars(blocks)
        lines = "\n".join([self.title or "", visible] + self.signs).lower()
        signed = self.password or _ACCESS_SIGN.search(lines) is not None or any(
            sentence in lines for sentence in CHALLENGE_TITLES)
        own_title = (self.title or "").lower()
        asks = chars > MAX_ACCESS_CHARS or any(sentence in lines for sentence in CHALLENGE_TITLES) or _asks_access(
            own_title, blocks, self.links, self.named, self.folded_parts, self.language, signed) or (
            signed and self.sign_chars >= MAX_SIGN_CHARS)
        challenged = _challenge_page(self.headers, own_title, blocks, chars, self.challenge_mark) or (
            chars <= CHALLENGE_BARE_CHARS and self.solution_field and self.challenge_field and not self.shown_field)
        notice = _notice_only(own_title, blocks, chars, self.labels)
        login = chars <= ARTICLE_CHARS and _asks_login(visible) and (self.password or _asks_login(heads))
        paywall = self.not_free or self.covered or (self.paywall_marker and any(p in visible for p in PAYWALL_PHRASES))
        app_shell = not self.content_text and (
            (self.empty_root and self.script_src) or self.noscript_js)
        title = self.title or self.meta_title
        if title is None:
            title = next((b.text[:MAX_FIELD_CHARS] for b in blocks if b.kind == "heading" and b.level == 1), None)
        dates = {kind: self.best_date(kind) for kind in DATE_KINDS}
        if dates["modified"]["value"] is None:
            dates["modified"] = _header_date(self.headers, self.today)
        return Page(kind="html", blocks=blocks, hidden_text="\n".join(self.hidden_parts), title=title,
                    folded_text="\n".join(self.folded_parts),
                    dates=dates, text_chars=_chars(blocks), app_shell=app_shell,
                    login_wall=login, challenge_page=challenged,
                    password_form=self.password, notice_only=notice, access_sign=signed,
                    asks_access=asks, paywall=paywall)

    def visible_dates(self, blocks: list) -> None:
        """A date written right after a cue such as 'Published' or 'Updated' in a short dateline block
        near the top of the page; a cue inside running text names some other event and is not read."""
        seen = 0
        for block in blocks:
            if block.kind not in ("text", "item"):
                continue
            seen += 1
            if seen > VISIBLE_DATE_BLOCKS:
                return
            if len(block.text) > VISIBLE_DATE_LINE_CHARS:
                continue
            for match in _DATE_CUE.finditer(block.text):
                segment = block.text[match.end():match.end() + VISIBLE_DATE_SPAN]
                found = facts.dates(segment)
                if found and found[0][1] <= VISIBLE_DATE_GAP:
                    kind = "modified" if match.group(1).lower() in _MODIFIED_CUES else "published"
                    self.candidate(kind, "visible-text", 0, found[0][0])

    def best_date(self, kind: str) -> dict:
        for order, rank, seq, method, raw in sorted(self.candidates[kind], key=lambda c: c[:3]):
            value = _date_value(raw, self.today)
            if value is not None:
                return {"value": value, "method": method}
        return dict(UNKNOWN_DATE)


def _strip_css_comments(style: str) -> str:
    """A style value with its comments replaced by spaces, so a comment cannot split a declaration."""
    parts = []
    i = 0
    while True:
        start = style.find("/*", i)
        if start == -1:
            parts.append(style[i:])
            return "".join(parts)
        parts.append(style[i:start])
        parts.append(" ")
        end = style.find("*/", start + 2)
        if end == -1:
            return "".join(parts)
        i = end + 2


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _field(value, cap: int) -> str | None:
    if not isinstance(value, str):
        return None
    text = _collapse(value[:cap * 4])[:cap]
    return text or None
