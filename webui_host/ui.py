from local_config import (
    ROOT,
    TOKEN,
    UI,
    API,
    BRIDGE,
    MODEL,
    STOP,
    key,
    parent_alive,
    os,
    json,
)
import sys

os.chdir(ROOT)
secret = TOKEN
os.environ.update(
    FROM_INIT_PY="true",
    ENV="prod",
    DATA_DIR=str(ROOT / "data/webui"),
    HF_HOME=str(ROOT / "data/huggingface"),
    TIKTOKEN_CACHE_DIR=str(ROOT / "data/tiktoken"),
    WEBUI_SECRET_KEY=key("webui.key"),
    WEBUI_URL=UI,
    WEBUI_AUTH="True",
    ENABLE_SIGNUP="False",
    CORS_ALLOW_ORIGIN=UI + ";http://localhost:3000",
    WEBUI_AUTH_COOKIE_SAME_SITE="strict",
    OFFLINE_MODE="True",
    ANONYMIZED_TELEMETRY="False",
    SCARF_NO_ANALYTICS="true",
    ENABLE_OPENAI_API="True",
    OPENAI_API_BASE_URL=BRIDGE + "/v1",
    OPENAI_API_KEY=secret,
    OPENAI_API_CONFIGS=json.dumps({"0": {"enable": True, "model_ids": [MODEL]}}),
    ENABLE_OLLAMA_API="False",
    DEFAULT_MODELS=MODEL,
    EMBEDDING_ENGINE="openai",
    EMBEDDING_MODEL="text-embedding-nomic-embed-text-v1.5",
    EMBEDDING_OPENAI_API_BASE_URL=API,
    EMBEDDING_OPENAI_API_KEY="lm-studio",
    EMBEDDING_MODEL_TRUST_REMOTE_CODE="False",
    EMBEDDING_MODEL_AUTO_UPDATE="False",
    EMBEDDING_QUERY_PREFIX="search_query: ",
    EMBEDDING_CONTENT_PREFIX="search_document: ",
    FILE_MAX_SIZE="25",
    FILE_MAX_COUNT="8",
    CHUNK_SIZE="1050",
    CHUNK_OVERLAP="110",
    ENABLE_WEB_SEARCH="True",
    WEB_SEARCH_ENGINE="external",
    EXTERNAL_WEB_SEARCH_URL=BRIDGE + "/search",
    EXTERNAL_WEB_SEARCH_API_KEY=secret,
    WEB_LOADER_ENGINE="external",
    EXTERNAL_WEB_LOADER_URL=BRIDGE + "/load",
    EXTERNAL_WEB_LOADER_API_KEY=secret,
    WEB_SEARCH_RESULT_COUNT="5",
    WEB_SEARCH_CONCURRENT_REQUESTS="2",
    WEB_LOADER_CONCURRENT_REQUESTS="2",
    WEB_FETCH_MAX_CONTENT_LENGTH="7900",
    WEB_LOADER_TIMEOUT="120",
    ENABLE_LOCAL_WEB_FETCH="False",
    ENABLE_CODE_EXECUTION="False",
    ENABLE_CODE_INTERPRETER="False",
    ENABLE_TOOL_SERVERS="False",
    ENABLE_FUNCTIONS="False",
    ENABLE_PIP_INSTALL_FRONTMATTER_REQUIREMENTS="False",
    ENABLE_AUTOMATIONS="False",
    ENABLE_FOLLOW_UP_GENERATION="False",
    ENABLE_TAGS_GENERATION="False",
    ENABLE_DIRECT_CONNECTIONS="False",
    ENABLE_PROGRAMMATIC_TOOL_CALLING="False",
    CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS="10",
    TOOL_OUTPUT_MAX_CHARS="11000",
    ENABLE_VERSION_UPDATE_CHECK="False",
    ENABLE_API_KEY="False",
    FORWARDED_ALLOW_IPS="",
    GLOBAL_LOG_LEVEL="WARNING",
    UVICORN_WORKERS="1",
    AIOHTTP_CLIENT_TIMEOUT="420",
)
os.environ.update(
    SYSTEM_MODEL=MODEL,
    SYSTEM_MODEL_EXTERNAL=MODEL,
    ENABLE_TOOL_SANDBOX="True",
    TOOL_SANDBOX_ENGINE="monty",
    ENABLE_API_KEYS="False",
    ENABLE_OAUTH="False",
    ENABLE_OAUTH_SIGNUP="False",
    ENABLE_COMMUNITY_SHARING="False",
    ENABLE_USER_WEBHOOKS="False",
    ENABLE_AUTOMATION_WEBHOOKS="False",
    ENABLE_MESSAGE_RATING="False",
    ENABLE_CALENDAR_SUBSCRIPTIONS="False",
    ENABLE_CALENDAR_PUBLISHING="False",
    ENABLE_CALENDAR_CALDAV="False",
    ENABLE_ADMIN_ANALYTICS="False",
    ENABLE_ADMIN_EXPORT="False",
    ENABLE_KB_EXEC="False",
    WEB_SEARCH_TRUST_ENV="False",
    RERANKING_MODEL_AUTO_UPDATE="False",
    RERANKING_MODEL_TRUST_REMOTE_CODE="False",
    WHISPER_MODEL_AUTO_UPDATE="False",
    HF_HUB_DISABLE_TELEMETRY="1",
    HF_HUB_OFFLINE="1",
    TRANSFORMERS_OFFLINE="1",
    HF_DATASETS_OFFLINE="1",
    TOKENIZERS_PARALLELISM="false",
    GRADIO_ANALYTICS_ENABLED="False",
    OTEL_SDK_DISABLED="true",
    LANGCHAIN_TRACING_V2="false",
    LANGSMITH_TRACING="false",
    PIP_NO_INDEX="1",
    PIP_DISABLE_PIP_VERSION_CHECK="1",
    REQUESTS_CA_BUNDLE="",
    ENABLE_FORWARD_USER_INFO_HEADERS="False",
    ENABLE_OPENAI_API_PASSTHROUGH="False",
    AIOHTTP_CLIENT_TIMEOUT_TOOL_SERVER="160",
    ENABLE_TOOL_PERMISSIONS_AUTO="False",
    ENABLE_TOOL_SEARCH="False",
)
# Reversible security patches only for this WebUI. Leave vendor package pins on disk.
sys.path.insert(0, str(ROOT / "security-patches"))
import pypdf, joserfc
from importlib.metadata import version

for package, minimum in [("pypdf", "6.21.4"), ("joserfc", "1.7.6")]:
    if version(package) != minimum:
        raise RuntimeError("Check security-patches for " + package)
import guard

guard.enable()
import uvicorn
from open_webui.main import app

guard.install_sandbox()
from extension import integrate

integrate(app)
from starlette.middleware.trustedhost import TrustedHostMiddleware

app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"], www_redirect=False
)


async def local(scope, receive, send):
    async def guarded(msg):
        if msg["type"] == "http.response.start":
            msg.setdefault("headers", []).extend(
                [
                    (b"referrer-policy", b"no-referrer"),
                    (
                        b"content-security-policy",
                        b"frame-ancestors 'none'; img-src 'self' data: blob:; media-src 'self' data: blob:; connect-src 'self' ws://127.0.0.1:3000 ws://localhost:3000; object-src 'none'; base-uri 'self'; form-action 'self'; font-src 'self' data:; worker-src 'self' blob:; frame-src 'self' blob: data:",
                    ),
                    (b"x-dns-prefetch-control", b"off"),
                ]
            )
        await send(msg)

    await app(scope, receive, guarded)


import threading


def check_shutdown():
    while not server.should_exit:
        if STOP.is_set() or not parent_alive():
            server.should_exit = True
            return
        import time

        time.sleep(0.5)


server = uvicorn.Server(
    uvicorn.Config(
        guard.wrap(local),
        host="127.0.0.1",
        port=3000,
        proxy_headers=False,
        loop="asyncio",
        access_log=False,
        timeout_graceful_shutdown=5,
        log_level="warning",
    )
)


threading.Thread(target=check_shutdown, daemon=True).start()
server.run()
