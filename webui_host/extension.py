"""Register settings ahead of Open WebUI's static mounts without changing installed files."""

import asyncio
from pathlib import Path
import requests
from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse, FileResponse
from open_webui.models.config import Config
from open_webui.models.models import ModelForm, Models
from open_webui.models.tools import Tools, ToolForm
from open_webui.routers.tools import create_new_tools
from open_webui.routers.openai import clear_models_cache
from open_webui.utils.auth import get_admin_user
from open_webui.internal.db import get_async_session
from local_config import BRIDGE, TOKEN, MODEL, STOP
import profiles

ASSETS = Path(__file__).resolve().parents[1] / "static"
router = APIRouter()
setup_lock = asyncio.Lock()


def apply_model(name):
    Config.DEFAULTS.update(
        {
            "ui.default_models": name,
            "system_model.default": name,
            "system_model.external": name,
            "openai.api_configs": {"0": {"enable": True, "model_ids": [name]}},
        }
    )


async def profile(request, user, db, name):
    async with setup_lock:
        changed = False
        for tid, title, desc, source in [
            (
                "public_research",
                "Web research",
                "Search and read public articles.",
                profiles.public,
            ),
            (
                "onion_research",
                "Tor research",
                "Search Ahmia and read onion services through Tor.",
                profiles.onion,
            ),
        ]:
            if await Tools.get_tool_by_id(tid, db=db) is None:
                form = ToolForm(
                    id=tid, name=title, content=source, meta=dict(description=desc)
                )
                await create_new_tools(request, form, user, db)
                changed = True
        model = await Models.get_model_by_id(name, db=db)
        if model is None:
            form = ModelForm(
                id=name,
                name="Research · Auto" if name == "fieldnote-auto" else name,
                params=dict(system=profiles.system, function_calling="native"),
                meta=dict(
                    toolIds=profiles.ids,
                    defaultFeatureIds=[],
                    capabilities=profiles.caps,
                ),
            )
            await Models.insert_new_model(form, user.id, db=db)
            changed = True
        elif profiles.has_legacy_description(model.meta.model_dump()):
            form = ModelForm.model_validate(model.model_dump(exclude={"access_grants"}))
            form.meta.description = None
            form.commit_message = "Remove the old hardware description"
            await Models.update_model_by_id(name, form, db=db, user_id=user.id)
            changed = True
        return changed


@router.get("/fieldnote/health")
async def health():
    return PlainTextResponse("Fieldnote")


@router.get("/static/loader.js")
async def controls():
    return FileResponse(
        ASSETS / "controls.js",
        media_type="text/javascript",
        headers={"Cache-Control": "no-store"},
    )


def bridge(action, data):
    with requests.Session() as session:
        session.trust_env = False
        r = session.post(
            BRIDGE + "/" + action,
            headers={"Authorization": "Bearer " + TOKEN},
            json=data,
            timeout=(3, 150),
            allow_redirects=False,
        )
        r.raise_for_status()
        return r.json()


@router.post("/fieldnote/{action}")
async def research(
    action: str,
    request: Request,
    user=Depends(get_admin_user),
    db=Depends(get_async_session),
):
    if request.headers.get("origin") not in (
        "http://127.0.0.1:3000",
        "http://localhost:3000",
    ):
        return {"error": "Open Research settings from Open WebUI."}
    if action == "quit":
        try:
            return await asyncio.to_thread(bridge, "shutdown", {})
        finally:
            STOP.set()
    if action not in ("settings", "models", "save", "install"):
        return {"error": "Unknown action"}
    data = await request.json()
    result = await asyncio.to_thread(bridge, action, data)
    if "error" not in result and action in ("settings", "save"):
        name = result["model"] or "fieldnote-auto"
        changed = await profile(request, user, db, name)
        if changed or name != Config.DEFAULTS["ui.default_models"]:
            apply_model(name)
            await clear_models_cache(request)
            result["refresh"] = changed
    return result


def integrate(app):
    # Only override the managed connections for this process. Leave saved WebUI preferences intact.
    controlled = {
        "openai.api_base_urls",
        "openai.api_keys",
        "openai.api_configs",
        "openai.enable",
        "system_model.default",
        "system_model.external",
        "ui.default_models",
        "web.search.engine",
        "web.loader.engine",
        "web.search.external_web_search_url",
        "web.search.external_web_search_api_key",
        "web.loader.external_web_loader_url",
        "web.loader.external_web_loader_api_key",
    }
    persistent = Config.persistent_enabled_for
    Config.persistent_enabled_for = staticmethod(
        lambda key: key not in controlled and persistent(key)
    )
    apply_model(MODEL)
    app.router.routes[0:0] = router.routes
