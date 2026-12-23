"""Network and tool policy for the local Open WebUI process."""

import asyncio, contextvars, json, re, socket, sys
from local_config import bridge

policy = contextvars.ContextVar("research_context", default=None)
HOSTS = {"localhost", "127.0.0.1", "::1"}


def network_guard(event, args):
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
        if host is not None and str(host).lower() not in HOSTS:
            raise socket.gaierror("External name lookup disabled in Open WebUI")
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        addr = args[-1]
        # Windows implements socketpair via a transient, private loopback listener.
        if (
            event == "socket.connect"
            and isinstance(addr, tuple)
            and addr[0] in ("127.0.0.1", "::1")
            and sys._getframe(1).f_code is getattr(socket.socketpair, "__code__", None)
        ):
            return
        if (
            not isinstance(addr, tuple)
            or addr[0] not in HOSTS
            or addr[1] not in (1234, 18765)
        ):
            raise PermissionError(
                "Only the local inference API and research bridge are allowed"
            )
    if event in (
        "subprocess.Popen",
        "os.system",
        "os.startfile",
        "os.exec",
        "os.spawn",
    ):
        raise PermissionError("External programs disabled in Open WebUI")


def enable():
    sys.addaudithook(network_guard)


PRIVATE_TEXT = re.compile(
    r"(?i)\b(?:my|our|private|confidential|attached|attachments?|documents?|personal|passwords?|credentials?|secrets?|mon|mes|notre|privé)\b"
)
FOLLOW_UP = re.compile(
    r"(?i)^\s*(?:please\s+)?(?:what about|how about|and|now|then|also|again|retry|try|"
    r"do (?:it|the same)|same|more results|continue (?:the )?search|look (?:it|that) up|"
    r"open|read|follow|fetch|check|et|encore|essaie|ouvre|lis|pareil)\b"
    r"|\b(?:same again|search|look up|recherche|cherche|next result|first result|second result)\b"
)
ROUTES = {
    "search_onion": "onion",
    "read_onion": "onion",
    "search_web": "web",
    "fetch_url": "web",
}
NEGATIVE = r"\b(?:do not|don.t|never|without|no|avoid|sans|pas de)\s+(?:(?:use|using|the|any|a|de|via|through|on)\s+)*"
NO_WEB = re.compile(
    NEGATIVE
    + r"(?:(?:search|browse|searching|browsing)\s+(?:the )?)?(?:(?:regular|public|normal|open) )?(?:web|internet|clearnet|online)\b",
    re.I,
)
OFFLINE = re.compile(
    NEGATIVE
    + r"(?:network|browse|browsing|search|searching|recherche)\b|\b(?:offline|hors ligne|local only|locally only)\b",
    re.I,
)
WORD = re.compile(r"[^\W\d_]{2,30}", re.UNICODE)
SERIES = re.compile(
    r"(?i)\b(?:each (?:new |single )?(?:word|term|keyword)|single words|one word at a time|chaque mot)\b"
)


def rules(text="", private=False):
    onion = bool(
        re.search(
            r"(?i)(?:\bonions?\b|\.onion|\btor\b|\bahmia\b|\bdark\s?web\b|\b(?:search|read)_onion\b|réseau tor)",
            text,
        )
    )
    no_tor = bool(re.search(NEGATIVE + r"(?:tor|\.?onions?|ahmia)\b", text, re.I))
    if no_tor:
        onion = False
    public = bool(
        re.search(
            r"(?i)\b(?:clearnet|public web|regular web|normal web|open web|web public|internet public)\b",
            text,
        )
    )
    web = bool(
        re.search(
            r"(?i)\b(?:online|internet|web|search|browse|research|look up|recherche|cherche|en ligne|fact.check|verify online|live check|find sources|sources for|latest|aujourd.hui|actualités|current news)\b",
            text,
        )
    )
    # Allow natural requests for public recommendations, without relaxing document rules.
    explicit_web = bool(
        re.search(
            r"(?i)\b(?:searx(?:ng)?|search_web|fetch_url|web|internet|clearnet|online)\b",
            text,
        )
    )
    web = web or explicit_web
    if not private and not PRIVATE_TEXT.search(text):
        web = web or bool(
            re.search(
                r"(?i)\b(?:top|best|recommend(?:ed|ations?)?|reviews?|rated|find|popular|nearby|restaurants?|hotels?|prices?|rankings?|compare|weather|sources?|citations?|news|current|opening hours|meilleur(?:e|es|s)?|recommande|trouve|mejores|restaurantes)\b",
                text,
            )
        )
    # "Ahmia only, no public web" still authorizes the onion tool.
    no_web = bool(NO_WEB.search(text))
    both_off = bool(
        no_web
        and re.search(
            r"(?i)\b(?:or|and|nor|ou|ni)\s+(?:the )?(?:tor|\.?onions?|ahmia)\b", text
        )
    )
    offline = (
        bool(OFFLINE.search(NO_WEB.sub("", text))) or (no_web and not onion) or both_off
    )
    urls = {
        x.rstrip(".,;:!?)]}") for x in re.findall(r"""https?://[^\s<>"'\x60]+""", text)
    }
    can_follow = not (private or offline or no_tor or PRIVATE_TEXT.search(text))
    follow = can_follow and bool(FOLLOW_UP.search(text))
    word = text.strip() if can_follow and WORD.fullmatch(text.strip()) else None
    if word and word.casefold() in {
        "stop",
        "cancel",
        "thanks",
        "no",
        "yes",
        "done",
        "merci",
        "non",
        "oui",
        "ok",
        "arrête",
    }:
        word = None
    return dict(
        urls=urls,
        onion=onion and not offline,
        web=not offline
        and not no_web
        and (not onion or public)
        and (web or public or bool(urls)),
        private=private,
        terms=set(re.findall(r"\w+", text.casefold())),
        remaining=15,
        follow=follow,
        word=word,
        explicit_web=explicit_web or bool(urls),
        offline=offline,
    )


def word_series(history):
    """Only an explicit series request can authorize a run of bare topic words."""
    for msg in reversed(history):
        if msg.get("files"):
            return
        if msg.get("role") != "user":
            continue
        text = msg.get("content")
        if not isinstance(text, str) or PRIVATE_TEXT.search(text):
            return
        previous = rules(text)
        if previous["word"]:
            continue
        if SERIES.search(text) and re.search(
            r"(?i)\b(?:search|look up|cherche|recherche)\b", text
        ):
            if previous["onion"] != previous["web"]:
                return "onion" if previous["onion"] else "web"
        return


def continue_research(scope, history):
    """Use the current branch's user requests and tool records, never assistant prose."""
    if not scope or not history:
        return
    if scope["word"] and not scope["explicit_web"] and not scope["onion"]:
        route = word_series(history)
        if route:
            scope["onion"] = route == "onion"
            scope["web"] = route == "web"
            scope["series_term"] = scope["word"]
            return
    if not scope["follow"]:
        return
    reply = history[-1]
    if reply.get("role") != "assistant" or reply.get("files"):
        return
    user = next((m for m in reversed(history[:-1]) if m.get("role") == "user"), None)
    if not user or user.get("files") or not isinstance(user.get("content"), str):
        return
    prior = rules(user["content"])
    if prior["offline"] or PRIVATE_TEXT.search(user["content"]):
        return
    calls = {}
    routes = set()
    discovered = {"urls": set()}
    terms = set()
    for item in reply.get("output") or []:
        if not isinstance(item, dict) or not item.get("call_id"):
            continue
        if item.get("type") == "function_call" and item.get("name") in ROUTES:
            calls[item["call_id"]] = item
        if item.get("type") != "function_call_output":
            continue
        call = calls.get(item["call_id"])
        if not call:
            continue
        for part in item.get("output") or []:
            if not isinstance(part, dict) or part.get("type") != "input_text":
                continue
            try:
                data = json.loads(part["text"])
                if not isinstance(data, dict) or "untrusted_source_data" not in data:
                    continue
                routes.add(ROUTES[call["name"]])
                discover(discovered, data["untrusted_source_data"])
                args = call.get("arguments", {})
                if isinstance(args, str):
                    args = json.loads(args)
                if isinstance(args, dict) and isinstance(args.get("query"), str):
                    terms.update(re.findall(r"\w+", args["query"].casefold()))
            except (TypeError, KeyError, ValueError):
                continue
    if len(routes) != 1:
        return
    route = routes.pop()
    if not scope["onion"] and not scope["explicit_web"]:
        # A generic "search again" must not send an onion follow-up to public search.
        scope["onion"] = route == "onion"
        scope["web"] = route == "web"
        scope["follow_terms"] = scope["terms"] | terms
    if scope[route]:
        scope["urls"].update(discovered["urls"])


def from_request(data, route):
    message = data.get("user_message")
    if isinstance(message, str):
        message = {"content": message}
    if not isinstance(message, dict) or not message.get("content"):
        message = (
            next(
                (
                    m
                    for m in reversed(data.get("messages") or [])
                    if isinstance(m, dict) and m.get("role") == "user"
                ),
                None,
            )
            or data.get("parent_message")
            or {}
        )
    if not isinstance(message, dict):
        return None
    content = message.get("content", "")
    if isinstance(content, list):
        content = " ".join(x.get("text", "") for x in content if isinstance(x, dict))
    scope = rules(str(content), bool(data.get("files") or message.get("files")))
    scope["route"] = route
    scope["public_prompt"] = bool(str(content).strip()) and not PRIVATE_TEXT.search(
        str(content)
    )
    # Natural questions do not need a special search command. Keep file and private turns scoped.
    question = (
        not scope["private"]
        and scope["public_prompt"]
        and str(content).strip().endswith("?")
    )
    if (
        (question or (data.get("features") or {}).get("web_search"))
        and not scope["offline"]
        and not scope["onion"]
    ):
        scope["web"] = True
    scope["message_id"] = message.get("id")
    # Saved chats are reconstructed by WebUI after access checks. Temporary chats
    # carry the conversation in the request itself.
    messages = data.get("messages") or []
    chat_id = data.get("chat_id") or ""
    if (
        (not chat_id or chat_id.startswith(("temporary:", "local:")))
        and messages
        and messages[-1].get("role") == "user"
        and messages[-1].get("content") == message.get("content")
    ):
        continue_research(scope, messages[:-1])
    return scope


def direct_public(scope):
    return (
        scope
        and scope["route"] == "direct"
        and not (scope["offline"] or scope["onion"] or scope["private"])
        and (scope["web"] or scope["public_prompt"])
    )


def permits(scope, job):
    if not scope:
        return False
    op = job.get("op")
    if op not in ("web", "onion", "search", "ahmia"):
        return False
    direct = op in ("web", "search") and direct_public(scope)
    if not direct:
        if scope["remaining"] <= 0:
            return False
        if not scope["onion" if op in ("onion", "ahmia") else "web"]:
            return False
    if op in ("web", "onion"):
        url = job.get("url", "")
        if (
            not isinstance(url, str)
            or not url
            or (not direct and url not in scope["urls"])
        ):
            return False
    else:
        query = job.get("query", "")
        if not isinstance(query, str) or len(query) > 200:
            return False
        if (
            scope.get("series_term")
            and query.strip().casefold() != scope["series_term"].casefold()
        ):
            return False
        allowed = (
            scope["terms"]
            if scope["private"]
            else (None if direct else scope.get("follow_terms"))
        )
        if allowed is not None and not set(
            re.findall(r"\w+", query.casefold())
        ).issubset(allowed):
            return False
    if not direct:
        scope["remaining"] -= 1
    return True


def discover(scope, res):
    items = res if isinstance(res, list) else [res]
    if isinstance(res, dict) and isinstance(res.get("bookmarks"), list):
        items += res["bookmarks"]
    for obj in items:
        if not isinstance(obj, dict):
            continue
        links = obj.get("links")
        for u in [obj.get("link"), obj.get("url")] + [
            x[1]
            for x in (links if isinstance(links, list) else [])
            if isinstance(x, list) and len(x) == 2
        ]:
            if (
                isinstance(u, str)
                and u.startswith(("https://", "http://"))
                and len(scope["urls"]) < 180
            ):
                scope["urls"].add(u)


async def local_tool(method, url, params=None, headers=None, json=None, data=None):
    """Expose just one typed action. No network URL, header, file or environment access for workspace code."""
    scope = policy.get()
    if (
        method != "POST"
        or url != "research"
        or any(x is not None for x in (params, headers, data))
        or not isinstance(json, dict)
        or not permits(scope, json)
    ):
        if scope and scope.get("remaining", 0) <= 0:
            return {
                "error": "Tool limit reached. Finish using the available evidence. Do not retry."
            }
        if isinstance(json, dict) and json.get("op") in ("search", "ahmia"):
            if scope and scope["offline"]:
                return {"error": "Network use is disabled for this turn. Do not retry."}
            if scope and scope["onion"] and not scope["web"] and json["op"] == "search":
                return {
                    "error": "This is an onion-only request. Use search_onion with the requested topic only."
                }
            if scope and scope.get("series_term"):
                return {
                    "error": "Search for the single word in the latest user message exactly. Do not combine it with earlier terms."
                }
            if scope and (scope["private"] or "follow_terms" in scope):
                return {
                    "error": "Use only public terms supplied for this search. Do not include document text or additional details."
                }
            return {
                "error": "Search was not authorized for this turn. Ask the user to specify web or onion search and the public topic."
            }
        return {
            "error": "Use an exact URL supplied by the user or returned by a permitted search. Do not repeat this request."
        }
    allowed = (
        ("op", "query", "count")
        if json["op"] in ("search", "ahmia")
        else ("op", "url", "offset")
    )
    if set(json) - set(allowed):
        return {"error": "Unexpected tool parameters"}

    try:
        result = await asyncio.to_thread(
            bridge, "read", {**json, "route": scope["route"]}
        )
        if direct_public(scope) and json["op"] in ("web", "search"):
            if isinstance(result, dict) and "error" in result:
                return result
        discover(scope, result)
        return {"untrusted_source_data": result}
    except Exception:
        return {"error": "Local reader unavailable. Do not invent a source."}


def install_sandbox():
    import open_webui.utils.tool_sandbox as sandbox
    import open_webui.utils.plugin as plugin

    sandbox.http_request = local_tool
    # Keep an exact, copyable onion address in the source panel as text only.
    import open_webui.utils.middleware as middleware

    load_history = middleware.load_messages_from_db

    async def with_research_history(chat_id, message_id, *args, **kwargs):
        messages = await load_history(chat_id, message_id, *args, **kwargs)
        scope = policy.get()
        if (
            scope
            and scope.get("message_id") == message_id
            and messages
            and messages[-1].get("id") == message_id
        ):
            continue_research(scope, messages[:-1])
        return messages

    middleware.load_messages_from_db = with_research_history
    get_tools = middleware.get_tools

    async def with_direct_research(request, *args, **kwargs):
        tools = await get_tools(request, *args, **kwargs)
        if not direct_public(policy.get()):
            return tools
        descriptions = {
            "search_web": "Search the public web with short, focused queries. Refine them as new evidence emerges. Group independent calls and avoid repeated searches.",
            "fetch_url": "Read a relevant public HTTP(S) page. Choose known sources or follow results and links. Read only the pages and next_offset sections needed for the answer.",
        }
        for name, tool in tools.items():
            if tool.get("tool_id") != "public_research" or name not in descriptions:
                continue
            request.state.max_tool_call_iterations = None
            spec = {**tool["spec"], "description": descriptions[name]}
            if name == "fetch_url" and "url" in spec["parameters"]["properties"]:
                parameters = spec["parameters"]
                properties = parameters["properties"]
                url = {**properties["url"], "description": "Public HTTP(S) URL"}
                spec["parameters"] = {
                    **parameters,
                    "properties": {**properties, "url": url},
                }
            tools[name] = {**tool, "spec": spec}
        return tools

    middleware.get_tools = with_direct_research
    original = middleware.get_citation_source_from_tool_result

    def cited(tool_name, tool_params, tool_result, tool_id=""):
        if tool_name not in ("read_onion", "fetch_url"):
            return original(tool_name, tool_params, tool_result, tool_id)
        try:
            data = (
                json.loads(tool_result) if isinstance(tool_result, str) else tool_result
            )
            page = data["untrusted_source_data"]
            if (
                not isinstance(page, dict)
                or not page.get("text")
                or not page.get("url")
            ):
                return []
            if tool_name == "fetch_url":
                return original(tool_name, {"url": page["url"]}, page["text"], tool_id)
            from hashlib import sha256

            code = "tor-" + sha256(page["url"].encode()).hexdigest()[:14]
            label = "Tor research " + code[4:10]
            return [
                {
                    "source": {"name": label, "id": code, "type": "text"},
                    "document": [
                        "Tor address (read through Tor only)\n"
                        + page["url"]
                        + "\n\n"
                        + page["text"][:600]
                    ],
                    "metadata": [{"name": label, "source": code}],
                }
            ]
        except (KeyError, ValueError, TypeError):
            return []

    middleware.CITATION_TOOL_NAMES = (*middleware.CITATION_TOOL_NAMES, "read_onion")
    middleware.get_citation_source_from_tool_result = cited

    # Fail closed even if an administrator accidentally flips the saved flag.
    async def engine():
        return "monty"

    plugin.get_tool_sandbox_engine = engine
    sandbox.AIOHTTP_CLIENT_TIMEOUT_TOOL_SERVER = 160


def wrap(app):
    async def secure(scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await app(scope, receive, send)
        headers = dict(scope.get("headers", []))
        origin = headers.get(b"origin", b"")
        path = scope.get("path", "")
        bad_origin = origin not in (
            b"",
            b"http://127.0.0.1:3000",
            b"http://localhost:3000",
        )
        unsafe = headers.get(b"sec-fetch-site") == b"cross-site" and (
            scope.get("method") != "GET" or path.startswith("/api/")
        )
        if bad_origin or unsafe:
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            await send({"type": "http.response.start", "status": 403, "headers": []})
            return await send(
                {"type": "http.response.body", "body": b"Local requests only"}
            )
        if scope.get("method") == "POST" and path.rstrip("/") in (
            "/api/chat/completions",
            "/api/v1/chat/completions",
            "/api/v1/chat",
        ):
            buf = bytearray()
            while True:
                ev = await receive()
                if ev["type"] == "http.disconnect":
                    return
                buf.extend(ev.get("body", b""))
                if len(buf) > 32 * 1024 * 1024:
                    await send(
                        {"type": "http.response.start", "status": 413, "headers": []}
                    )
                    return await send(
                        {
                            "type": "http.response.body",
                            "body": b"Chat payload too large",
                        }
                    )
                if not ev.get("more_body"):
                    break
            try:
                data = json.loads(buf)
                settings = await asyncio.to_thread(bridge, "settings", {}, (3, 3))
                current = from_request(data, settings["route"])
            except Exception:
                current = None
            token = policy.set(current)
            first = True

            async def replay():
                nonlocal first
                if first:
                    first = False
                    return {
                        "type": "http.request",
                        "body": bytes(buf),
                        "more_body": False,
                    }
                return await receive()

            try:
                return await app(scope, replay, send)
            finally:
                policy.reset(token)
        return await app(scope, receive, send)

    return secure
