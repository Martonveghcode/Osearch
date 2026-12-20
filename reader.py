"""One stateless, bounded request. No browser, script engine, disk downloads or inherited login."""

import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import time
import unicodedata
import urllib.parse as u
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import suppress

import certifi
import urllib3
from bs4 import BeautifulSoup
from urllib3.contrib.socks import SOCKSProxyManager

MAX = 2_000_000
AHMIA = "http://juhanurmihxlp77nkq76byazcldy2hlmovfu2epvl5ankdibsot4csyd.onion"
TORPROJECT = (
    "http://2gzyxa5ihm7nsggfxnu52rck2vv4rvmdlkiu3zzui5du4xyclen53wid.onion/index.html"
)


class Blocked(ValueError):
    pass


TOR_PORTS = None
ALLOWED = set()


def dns_guard(event, args):
    if event in (
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyaddr",
        "socket.getnameinfo",
    ):
        host = args[0]
        if isinstance(host, tuple):
            host = host[0]
        if isinstance(host, bytes):
            host = host.decode("ascii", "ignore")
        host = str(host).lower()
        if ".onion" in host:
            raise Blocked("Direct onion DNS denied")
        if host != "127.0.0.1":
            raise Blocked("Unapproved lookup")
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        dest = args[-1]
        if not isinstance(dest, tuple) or dest[:2] not in ALLOWED:
            raise Blocked("Network boundary enforced")


def clean(s, n=500):
    return " ".join(
        "".join(
            c
            for c in str(s or "")
            if c in "\n\t" or not unicodedata.category(c).startswith("C")
        ).split()
    )[:n]


def valid(url, onion):
    if (
        not isinstance(url, str)
        or not url
        or len(url) > 1800
        or re.search(r"[\s\\\x00-\x1f\x7f]", url)
    ):
        raise Blocked("Malformed address")
    p = u.urlsplit(url)
    h = (p.hostname or "").lower()
    if (
        p.scheme not in ("http", "https")
        or p.username != None
        or p.password != None
        or p.port not in (None, 443 if p.scheme == "https" else 80)
    ):
        raise Blocked("Only default-port HTTP(S) without credentials is allowed")
    if not re.fullmatch(
        r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", h
    ):
        raise Blocked("Use a public DNS name")
    if onion:
        m = re.fullmatch(r"(?:[a-z0-9-]+\.)*([a-z2-7]{56})\.onion", h)
        if not m:
            raise Blocked("Only v3 onion URLs can use this tool")
        b = base64.b32decode(m.group(1).upper())
        if (
            b[-1] != 3
            or b[32:34]
            != hashlib.sha3_256(b".onion checksum" + b[:32] + b[34:]).digest()[:2]
        ):
            raise Blocked("Invalid onion checksum")
    elif (
        h.split(".")[-1]
        in {
            "local",
            "localhost",
            "internal",
            "corp",
            "lan",
            "home",
            "arpa",
            "test",
            "invalid",
            "example",
            "alt",
        }
        or ".onion" in u.unquote(url).lower()
        or h.endswith((".localdomain", ".home.arpa"))
    ):
        raise Blocked("Non-public hostname or onion in web address")
    if re.search(
        r"(?i)(?:^|[?&])(?:token|access_token|key|api[_-]?key|password|signature|session|auth|secret|code)=",
        p.query,
    ):
        raise Blocked("Credentials in URL are not allowed")
    if re.search(
        r"(?i)/(?:logout|signout|unsubscribe|delete|remove|confirm|activate|purchase)(?:[/?#.]|$)",
        p.path,
    ):
        raise Blocked("Only reading is supported")
    decoded = u.unquote(u.unquote(p.path + "?" + p.query))
    if re.search(
        r"(?i)@|(?:^|[?&])(?:jwt|auth|token|key|password|signature|secret|session|code|api[_-]?key|access_token)=|[a-z]:[\\/]|\b(?:sk-|ghp_|AKIA)[a-z0-9_-]{10,}",
        decoded,
    ):
        raise Blocked("Sensitive address refused")
    return p._replace(fragment="")


def tor_pool(port):
    return SOCKSProxyManager(
        "socks5h://" + secrets.token_hex(12) + ":reader@127.0.0.1:" + str(port),
        cert_reqs="CERT_REQUIRED",
        ca_certs=certifi.where(),
    )


def request(url, onion=False, limit=MAX, *, ahmia_pool=None, deadline=None):
    for step in range(4):
        p = valid(url, onion)
        host = p.hostname
        headers = {
            "Host": host,
            "User-Agent": "Mozilla/5.0 (compatible; LocalResearchReader/1.0)",
            "Accept": "text/html, text/plain, application/xhtml+xml",
            "Accept-Encoding": "identity",
            "Connection": "close",
        }
        if ahmia_pool is not None:
            if not onion or p.hostname != u.urlsplit(AHMIA).hostname:
                raise Blocked("Ahmia redirected away from its onion service")
            # Keep just the form and its submission on the same isolated connection.
            headers["Connection"] = "keep-alive"
            pool = ahmia_pool
            target = p.geturl()
        elif TOR_PORTS:
            pool = tor_pool(TOR_PORTS[int(onion)])
            target = p.geturl()
        elif onion:
            raise Blocked("Onion traffic requires Tor")
        else:
            # Resolve once, reject non-public answers, connect to that numeric address with original SNI.
            ips = list(
                dict.fromkeys(
                    r[4][0]
                    for r in socket.getaddrinfo(
                        host + ".",
                        p.port or (443 if p.scheme == "https" else 80),
                        socket.AF_INET,
                        socket.SOCK_STREAM,
                    )
                )
            )
            if not ips or any(
                not ipaddress.ip_address(a).is_global
                or ipaddress.ip_address(a).is_multicast
                for a in ips
            ):
                raise Blocked("Private or reserved address rejected")
            pool = (
                urllib3.HTTPSConnectionPool(
                    ips[0],
                    443,
                    server_hostname=host,
                    assert_hostname=host,
                    cert_reqs="CERT_REQUIRED",
                    ca_certs=certifi.where(),
                )
                if p.scheme == "https"
                else urllib3.HTTPConnectionPool(ips[0], 80)
            )
            target = u.urlunsplit(("", "", p.path or "/", p.query, ""))
        resp = None
        try:
            timeout = urllib3.Timeout(
                connect=16 if TOR_PORTS else 2, read=12 if TOR_PORTS else 2
            )
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError()
                timeout = urllib3.Timeout(
                    total=left, connect=min(15, left), read=min(12, left)
                )
            resp = pool.request(
                "GET",
                target,
                headers=headers,
                preload_content=False,
                redirect=False,
                retries=False,
                decode_content=False,
                timeout=timeout,
            )
            if resp.status in (301, 302, 303, 307, 308):
                url = u.urljoin(url, resp.headers["Location"])
                if p.scheme == "https" and u.urlsplit(url).scheme != "https":
                    raise Blocked("HTTPS downgrade refused")
                continue
            if resp.status != 200:
                raise Blocked(f"HTTP {resp.status}")
            ctype = resp.headers.get("Content-Type", "").split(";")[0].lower().strip()
            if ctype not in ("text/html", "text/plain", "application/xhtml+xml"):
                raise Blocked("Not a text or HTML article")
            if resp.headers.get("Content-Encoding", "identity").lower() not in (
                "identity",
                "",
            ):
                raise Blocked("Unexpected transfer encoding")
            if int(resp.headers.get("Content-Length", 0)) > limit:
                raise Blocked("Response exceeds size limit")
            body = resp.read(limit + 1, decode_content=False)
            if len(body) > limit:
                raise Blocked("Page too large")
            return p.geturl(), body, ctype
        finally:
            if resp is not None:
                resp.close()
            if ahmia_pool is None:
                pool.clear() if TOR_PORTS else pool.close()
    raise Blocked("Redirect limit exceeded")


class OnionUnavailable(Blocked):
    pass


def through_onion(fetch):
    """Retry one transient onion service failure within a shared deadline."""
    deadline = time.monotonic() + 46
    for attempt in range(2):
        try:
            return fetch(deadline)
        except Blocked as exc:
            reason = str(exc)
            if reason not in ("HTTP 502", "HTTP 503", "HTTP 504"):
                raise
        except (urllib3.exceptions.TimeoutError, TimeoutError):
            reason = "Tor connection or response timed out"
        except (urllib3.exceptions.HTTPError, OSError):
            reason = "Tor connection failed"
        if attempt or time.monotonic() + 3 >= deadline:
            raise OnionUnavailable(reason + ". Try later. No public web fallback.")
        time.sleep(0.5)


def page(url, onion, offset):
    if onion:
        url, body, mime = through_onion(
            lambda deadline: request(url, True, deadline=deadline)
        )
    else:
        url, body, mime = request(url)
    links = []
    if mime == "text/plain":
        title = u.urlsplit(url).hostname
        content = clean(body.decode("utf-8", "replace"), 150000)
    else:
        doc = BeautifulSoup(body, "html.parser")
        title = (
            clean(doc.title.get_text(" ", strip=True), 170)
            if doc.title
            else u.urlsplit(url).hostname
        )
        main = doc.find("article") or doc.find("main") or doc.body or doc
        for tag in main.select(
            "script,style,svg,noscript,form,iframe,canvas,object,embed,template,nav,footer,aside,[hidden],[aria-hidden=true]"
        ):
            tag.decompose()
        for tag in main.find_all(style=True):
            if re.search(
                r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0\b",
                tag.get("style", ""),
                re.I,
            ):
                tag.decompose()

        seen = {url}
        for a in main.select("a[href]")[:180]:
            try:
                link = valid(u.urljoin(url, a["href"]), onion).geturl()
                label = clean(a.get_text(" ", strip=True), 70)
                if label and link not in seen and len(link) < 270:
                    links.append([label, link])
                    seen.add(link)
                if len(links) >= 8:
                    break
            except Exception:
                continue
        content = clean(main.get_text(" ", strip=True), 150000)
    offset = min(150000, max(0, int(offset)))
    return dict(
        title=title,
        url=url,
        text=content[offset : offset + 5600],
        links=links,
        next_offset=offset + 5600 if offset + 5600 < len(content) else None,
    )


def no_matches(engine):
    return dict(
        status="no_results",
        results=[],
        message=engine + " returned no matching results.",
    )


def ahmia_results(body, count):
    doc = BeautifulSoup(body, "html.parser")
    title = clean(doc.title.get_text(" ") if doc.title else "", 200).casefold()
    if "help us to help you" in title:
        return dict(
            status="filtered",
            error="Ahmia returned a filtered page. No onion results are available. Do not retry this query.",
        )
    items = doc.select("li.result")
    if not items:
        page = clean(doc.get_text(" "), 2000).casefold()
        if "captcha" in title or "verify you are human" in page:
            return dict(
                status="blocked",
                error="Ahmia requested verification. Automated search is unavailable.",
            )
        if doc.select_one("#ahmiaResultsPage") and re.search(
            r"ahmia couldn.t find results|no results (?:found|for)", page
        ):
            return no_matches("Ahmia")
        return dict(
            status="unexpected_response",
            error="Ahmia did not return a recognizable search results page.",
        )
    hits = []
    seen = set()
    for item in items:
        a = item.select_one('h4 a[href], h3 a[href], a[href*="redirect_url="]')
        if not a:
            continue
        try:
            href = a["href"]
            link = u.parse_qs(u.urlsplit(href).query).get("redirect_url", [href])[0]
            link = valid(link, True).geturl()
        except (ValueError, TypeError):
            continue
        if link in seen:
            continue
        seen.add(link)
        hits.append(
            dict(
                title=clean(a.get_text(" "), 130),
                link=link,
                snippet=clean(item.p.get_text(" ") if item.p else "", 280),
                engine="Ahmia",
            )
        )
        if len(hits) >= count:
            break
    return hits or dict(
        status="no_usable_results",
        error="Ahmia returned entries but none had a valid, permitted v3 onion URL.",
    )


def ahmia(q, count):
    # The index already scopes results to onion services. Drop standalone domain
    # selectors only, without modifying topic words or retrying filtered queries.
    q = " ".join(re.sub(r"(?i)(?<!\S)(?:site:\.?onion|\.onion)(?!\S)", " ", q).split())
    if not q:
        raise Blocked("Give Ahmia a topic to search for.")

    def submit(deadline):
        pool = tor_pool(19050)
        try:
            _, body, _ = request(
                AHMIA + "/", True, 800000, ahmia_pool=pool, deadline=deadline
            )
            doc = BeautifulSoup(body, "html.parser")
            form = doc.select_one('form#searchForm, form[action="/search/"]')
            if not form or not form.select_one('input[name="q"]'):
                return dict(
                    status="unexpected_response",
                    error="Ahmia did not serve its search form. Search is unavailable.",
                )
            params = {
                x["name"]: x.get("value", "")
                for x in form.select("input[type=hidden][name]")
            }
            params["q"] = q
            _, body, _ = request(
                AHMIA + "/search/?" + u.urlencode(params),
                True,
                ahmia_pool=pool,
                deadline=deadline,
            )
            return ahmia_results(body, count)
        finally:
            pool.clear()

    try:
        result = through_onion(submit)
    except OnionUnavailable as exc:
        result = dict(status="unavailable", error="Ahmia search failed: " + str(exc))
    except Blocked as exc:
        return dict(
            status="blocked",
            error="Ahmia request stopped: " + str(exc) + ". Do not retry this query.",
        )
    return result


ENGINES = {
    "DuckDuckGo": "https://html.duckduckgo.com/html/?q=",
    "Mwmbl": "https://api.mwmbl.org/search/?s=",
    "Wikipedia": "https://en.wikipedia.org/w/rest.php/v1/search/page?limit=5&q=",
}


def engine(name, query):
    if name == "Wikipedia":
        query = re.sub(
            r"(?i)^(?:how|what|where|why|when|who)\s+(?:do|does|is|are|did|causes?)?\s*",
            "",
            query,
        ).rstrip("?")
    url = ENGINES[name] + u.quote_plus(query)
    pool = (
        tor_pool(TOR_PORTS[0])
        if TOR_PORTS
        else urllib3.PoolManager(ca_certs=certifi.where())
    )
    try:
        with pool.request(
            "GET",
            url,
            headers={
                "User-Agent": "Fieldnote/1.0 (https://github.com/Martonveghcode/Fieldnote)"
                if name == "Wikipedia"
                else "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36",
                "Accept-Encoding": "identity",
            },
            timeout=16 if TOR_PORTS else 3,
            retries=False,
            redirect=False,
            preload_content=False,
        ) as response:
            if response.status != 200:
                return []
            body = response.read(MAX)
    finally:
        pool.clear()
    rows = []
    if name == "Wikipedia":
        for item in json.loads(body)["pages"]:
            snippet = BeautifulSoup(item.get("excerpt") or "", "html.parser").get_text()
            if "may refer to" not in snippet:
                rows.append(
                    (
                        "https://en.wikipedia.org/wiki/" + u.quote(item["key"]),
                        item["title"],
                        snippet,
                    )
                )
    elif name == "Mwmbl":

        def flatten(items):
            return "".join(x["value"] for x in items)

        for obj in json.loads(body)[:12]:
            rows.append(
                (obj["url"], flatten(obj["title"]), flatten(obj.get("extract") or []))
            )
    else:
        for item in BeautifulSoup(body, "html.parser").select(".result")[:12]:
            a = item.select_one("a.result__a[href]")
            if not a:
                continue
            href = a["href"]
            if u.urlsplit(href).hostname in ("duckduckgo.com", "www.duckduckgo.com"):
                href = u.parse_qs(u.urlsplit(href).query).get("uddg", [""])[0]
            s = item.select_one(".result__snippet")
            rows.append(
                (
                    href,
                    a.get_text(" ", strip=True),
                    s.get_text(" ", strip=True) if s else "",
                )
            )
    hits = []
    for href, title, snippet in rows:
        with suppress(ValueError):
            hits.append(
                dict(
                    title=clean(title, 145),
                    link=valid(href, False).geturl(),
                    snippet=clean(snippet, 480),
                    engine=name,
                )
            )
    return hits


def web(query):
    pool = ThreadPoolExecutor(4)
    jobs = {pool.submit(engine, name, query): name for name in ENGINES}
    results = {}
    end = time.monotonic() + (19 if TOR_PORTS else 3.5)
    while jobs:
        ready, _ = wait(
            jobs, timeout=max(0, end - time.monotonic()), return_when=FIRST_COMPLETED
        )
        if not ready:
            break
        for future in ready:
            name = jobs.pop(future)
            with suppress(Exception):
                results[name] = future.result()
        if len(results.get("DuckDuckGo", [])) >= 4:
            break
        if len(results.get("Mwmbl", [])) >= 4:
            end = min(end, time.monotonic() + (2 if TOR_PORTS else 0.85))
    pool.shutdown(wait=False, cancel_futures=True)
    words = {
        w.rstrip("s")
        for w in re.findall(r"\w{3,}", query.lower())
        if w
        not in (
            "what",
            "how",
            "why",
            "the",
            "and",
            "who",
            "when",
            "are",
            "for",
            "from",
            "does",
            "with",
            "that",
            "can",
            "about",
            "explain",
            "research",
            "please",
        )
    }
    ranked = []
    for name in ENGINES:
        for i, hit in enumerate(results.get(name, [])):
            title = hit["title"].lower()
            body = hit["snippet"].lower()
            score = sum(2 if w in title else 1 if w in body else 0 for w in words)
            if (
                sum(w in title or w in body for w in words) >= min(2, len(words))
                or not query.isascii()
            ):
                host = u.urlsplit(hit["link"]).hostname
                if host.endswith((".gov", ".edu")):
                    score += 2
                if host.removeprefix("www.") in (
                    "amazon.com",
                    "vimeo.com",
                    "youtube.com",
                ):
                    score -= 3
                ranked.append((score + 3 / (i + 1) + (name == "DuckDuckGo"), hit))
    seen = set()
    hits = []
    for _, hit in sorted(ranked, key=lambda pair: -pair[0]):
        host = u.urlsplit(hit["link"]).hostname.removeprefix("www.")
        if host not in seen:
            hits.append(hit)
            seen.add(host)
        if len(hits) == 5:
            break
    return hits


def execute(job):
    op = job["op"]
    if op in ("onion", "web"):
        return page(job["url"], op == "onion", job.get("offset", 0))
    if op not in ("search", "ahmia"):
        raise Blocked("Unknown operation.")
    query = clean(job["query"], 250)
    if not query or len(query) > 200:
        raise Blocked("Use a shorter public query.")
    decoded = u.unquote_plus(u.unquote_plus(query))
    if op == "search" and re.search(r"(?i)\.onion|[a-z2-7]{56}", decoded):
        raise Blocked("Use Tor research for onion sites.")
    if re.search(
        r"(?i)\b(?:sk-|ghp_|AKIA)[a-z0-9_-]{10,}|(?:password|api[_-]?key|token)\s*[:=]",
        decoded,
    ):
        raise Blocked("Remove credentials from your query.")
    count = max(1, min(6, int(job.get("count") or 5)))
    if op == "ahmia":
        return ahmia(query, count)
    hits = web(query)
    return hits[:count] if hits else no_matches("Search engines")


def isolated(pipe, ports, job):
    global TOR_PORTS
    TOR_PORTS = ports
    ALLOWED.update(("127.0.0.1", p) for p in ports)
    sys.addaudithook(dns_guard)
    sys.dont_write_bytecode = True
    # PyInstaller lazily imports stdlib codecs from the archive inside the executable.
    archive = os.path.normcase(os.path.realpath(sys.executable))
    certifi.where()
    "localhost".encode("idna")
    allowed = tuple(
        os.path.normcase(os.path.realpath(s)) + os.sep
        for s in (sys.prefix, sys.base_prefix)
    )

    def limit(event, args):
        if event == "open" and not isinstance(args[0], int):
            path = os.path.normcase(os.path.realpath(os.fsdecode(args[0])))
            if (path != archive and not path.startswith(allowed)) or args[2] & (
                os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC
            ):
                raise Blocked("Reader file access denied")
        if event in (
            "subprocess.Popen",
            "os.system",
            "os.startfile",
            "os.remove",
            "os.rename",
            "os.mkdir",
        ):
            raise Blocked("Not a read operation")

    sys.addaudithook(limit)
    try:
        pipe.send({"done": execute(job)})
    except Blocked as e:
        pipe.send({"error": str(e)})
    except Exception:
        pipe.send({"error": "Tor retrieval failed."})
    finally:
        pipe.close()
