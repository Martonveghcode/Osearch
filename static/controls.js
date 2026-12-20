// Open WebUI loads this file via its bundled /static/loader.js hook.
(() => {
  const bases = {
    "LM Studio": "http://127.0.0.1:1234/v1",
    "llama.cpp": "http://127.0.0.1:8080/v1",
    API: "",
  };
  const labels = {
    direct: "Direct",
    tor: "Tor",
    onion: "Onion only",
    chat: "Off",
  };
  const host = document.createElement("div");
  const root = host.attachShadow({ mode: "closed" });
  const $ = (id) => root.getElementById(id);
  root.innerHTML = `
  <style>
  dialog{width:min(490px,calc(100vw - 28px));max-height:90dvh;overflow:auto;box-sizing:border-box;font:14px/1.45 system-ui,sans-serif;color:var(--ink);background:var(--panel);border:1px solid var(--border);border-radius:20px;box-shadow:0 12px 60px #0002;padding:24px;
  --ink:#171717;--muted:#656565;--panel:white;--border:#e2e2e2;--field:#f5f5f5;color-scheme:light}
  dialog.dark{--ink:#f4f4f4;--muted:#aaa;--panel:#212121;--border:#414141;--field:#303030;color-scheme:dark}
  dialog::backdrop{background:#0005;backdrop-filter:blur(4px)}
  h2{margin:0;font-size:19px;font-weight:600;letter-spacing:-.4px}
  .row,footer,header{display:flex;align-items:center;gap:8px;justify-content:space-between}
  label{display:block;font-weight:550;margin:16px 0 6px}
  button,input,select{box-sizing:border-box;font:inherit;color:inherit;border:1px solid var(--border);padding:10px 12px;border-radius:11px;background:var(--panel);min-width:0}
  input:not([type=checkbox]),select{width:100%;background:var(--field);border-color:transparent}
  button{font-weight:550;cursor:pointer;flex-shrink:0}button:hover{background:var(--field)}
  #close,#quit{border:none;background:none;padding:4px;color:var(--muted)}
  #close{font-size:21px;line-height:1}#quit:hover{color:#d84642}
  #save{background:var(--ink);color:var(--panel);border-color:transparent}
  button:disabled{opacity:.55}
  small{display:block;font-weight:400;font-size:12px;color:var(--muted);margin:7px 0}
  #remove{font-size:12px;margin:6px 0}
  footer{margin-top:20px;padding-top:16px;border-top:1px solid var(--border)}
  #status{font-size:13px;margin-top:12px;overflow-wrap:anywhere}
  #provider{display:flex;gap:4px;background:var(--field);padding:4px;border-radius:12px}
  #provider button{flex:1;background:none;border:0;padding:7px 2px}
  #provider button.active{background:var(--panel);box-shadow:0 1px 3px #0002}
  [hidden]{display:none!important}
  </style>
  <dialog aria-labelledby="heading"><header><h2 id="heading">Research settings</h2><button id="close" aria-label="Close">×</button></header>
  <form>
    <label>Model provider</label><div id="provider"></div>
    <label for="base">API base URL</label><input id="base" required type="url" placeholder="https://provider.example/v1">
    <label for="model">Model ID</label><div class="row"><input id="model" list="available" placeholder="Auto · first chat model"><button type="button" id="find">Find models</button></div>
    <datalist id="available"></datalist>
    <label for="key">API key</label><input id="key" type="password" autocomplete="off">
    <label id="remove" hidden><input type="checkbox" id="clear"> Remove saved key</label>
    <label for="route">Research route</label>
    <select id="route"><option value="direct">Direct · regular internet</option><option value="tor">Tor · public web via Tor</option><option value="onion">Onion sites only · Ahmia via Tor</option><option value="chat">Off · disable research tools</option></select>
    <small id="hint"></small>
    <div id="setup" class="row"><small>One-time direct download from the Tor Project (23 MB).</small><button type="button" id="install">Set up Tor</button></div>
    <div role="status" id="status"></div>
    <footer><button type="button" id="quit">Shut down</button><button id="save">Save settings</button></footer>
  </form></dialog>`;
  const dialog = root.querySelector("dialog");
  const button = document.createElement("button");
  button.id = "fieldnote-settings";
  button.type = "button";
  button.title = "Research settings";
  button.setAttribute("aria-label", "Research settings");
  button.className =
    "flex items-center gap-1.5 rounded-lg text-base-500 hover:bg-base-100 dark:text-base-400 dark:hover:bg-base-800 transition";
  button.style.cssText =
    "font-size:12px;white-space:nowrap;cursor:pointer;padding:4px 7px";
  button.innerHTML =
    '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="12" cy="12" r="9.5"/><path d="M2 12h20M12 2.5q-9 9.5 0 19 9-9.5 0-19"/></svg><span>Research</span>';
  const power = document.createElement("button");
  power.type = "button";
  power.id = "fieldnote-shutdown";
  power.title = "Shut down and unload local model";
  power.setAttribute("aria-label", "Shut down Fieldnote");
  power.className = button.className;
  power.style.cssText = "padding:5px;cursor:pointer;flex-shrink:0";
  power.innerHTML =
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M12 2v10M6.3 5.6a9 9 0 1 0 11.4 0"/></svg>';
  let config,
    provider,
    initializing = false;
  async function api(action, data = {}) {
    const headers = { "Content-Type": "application/json" };
    if (localStorage.token)
      headers.Authorization = "Bearer " + localStorage.token;
    const r = await fetch("/fieldnote/" + action, {
      method: "POST",
      headers,
      body: JSON.stringify(data),
    });
    if (!r.ok)
      throw Error(
        "Research settings require a signed-in Open WebUI administrator.",
      );
    const result = await r.json();
    if (result.error) throw Error(result.error);
    return result;
  }
  function status(s) {
    $("status").textContent = s;
  }
  function keyHint() {
    const keep =
      config.hasKey &&
      provider === config.provider &&
      $("base").value.trim().replace(/\/+$/, "") === config.base;
    $("remove").hidden = !keep;
    $("key").placeholder = keep
      ? "Saved · leave blank to keep"
      : "Optional · encrypted on this PC";
  }
  function choose(name) {
    provider = name;
    for (const b of $("provider").children)
      b.classList.toggle("active", name === b.textContent);
    $("model").value = name === config.provider ? config.model : "";
    $("base").value = name === config.provider ? config.base : bases[name];
    $("key").value = "";
    $("clear").checked = false;
    $("available").replaceChildren();
    keyHint();
    status("");
  }
  for (const name of Object.keys(bases)) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = name;
    b.onclick = () => choose(name);
    $("provider").append(b);
  }
  $("base").oninput = () => {
    $("key").value = "";
    keyHint();
  };
  function form() {
    return {
      provider,
      model: $("model").value,
      base: $("base").value,
      key: $("key").value,
      clear: $("clear").checked,
      route: $("route").value,
    };
  }
  function hint() {
    const mode = $("route").value;
    $("hint").textContent = {
      direct:
        "Public searches and page requests use your IP. Onion tools always use Tor.",
      tor: "Public sites see a Tor exit IP. A local model is required. No direct fallback.",
      onion: "Only onion research is allowed. A local model is required.",
      chat: "Research requests are blocked. Chat still uses your selected provider.",
    }[mode];
    $("setup").hidden = config.tor || mode === "chat";
  }
  $("route").onchange = hint;
  async function action(id, fn) {
    $(id).disabled = true;
    try {
      await fn();
    } catch (e) {
      status(e.message);
    } finally {
      $(id).disabled = false;
    }
  }
  $("find").onclick = () =>
    action("find", async () => {
      status("Checking connection…");
      const { models } = await api("models", form());
      $("available").replaceChildren(...models.map((m) => new Option(m, m)));
      if (models.length && !$("model").value) $("model").value = models[0];
      status(
        models.length + " available. Choose from the list or enter an ID.",
      );
    });
  $("install").onclick = () =>
    action("install", async () => {
      status("Downloading Tor…");
      config = await api("install");
      hint();
      status("Tor is ready.");
    });
  power.onclick = $("quit").onclick = async () => {
    if (
      power.disabled ||
      !confirm(
        "Shut down Fieldnote? This stops Open WebUI and Tor and unloads idle local LM Studio models used by this session. Unsaved temporary chats will close. External servers stay running.",
      )
    )
      return;
    power.disabled = $("quit").disabled = true;
    dialog.close();
    const notice = document.createElement("dialog");
    notice.style.cssText =
      "padding:24px;border:0;border-radius:16px;max-width:min(420px,90vw);font:15px/1.5 system-ui;color:CanvasText;background:Canvas";
    document.body.append(notice);
    notice.textContent =
      "Shutting down research services and releasing the model…";
    notice.showModal();
    try {
      const { warning } = await api("quit");
      clearInterval(timer);
      document.title = "Fieldnote · Shut down";
      notice.close();
      document.body.replaceChildren(notice);
      notice.textContent = [
        "Fieldnote is shutting down.",
        warning,
        "You can close this tab.",
      ]
        .filter(Boolean)
        .join(" ");
      notice.showModal();
      if (!warning) window.close();
    } catch (e) {
      notice.textContent = "Could not confirm shutdown. " + e.message;
      power.disabled = $("quit").disabled = false;
      notice.addEventListener("close", () => notice.remove(), { once: true });
    }
  };
  root.querySelector("form").onsubmit = (e) => {
    e.preventDefault();
    action("save", async () => {
      const f = form();
      if (["tor", "onion"].includes(f.route) && !config.tor)
        throw Error("Set up Tor before saving this route.");
      const changed =
        f.base.replace(/\/+$/, "") !== config.base ||
        f.provider !== config.provider ||
        f.model.trim() !== config.model;
      if (
        changed &&
        !confirm(
          "Switch connection and open a new chat? Save any temporary chat first.",
        )
      )
        return;
      config = await api("save", f);
      dialog.close();
      label();
      if (changed) location.assign("/");
    });
  };
  $("close").onclick = () => dialog.close();
  dialog.onclose = () => {
    $("key").value = "";
  };
  function label() {
    button.querySelector("span").textContent =
      innerWidth < 620 ? "" : "Research · " + labels[config.route];
  }
  button.onclick = async () => {
    try {
      config = await api("settings");
      label();
    } catch (e) {
      alert(e.message);
      return;
    }
    dialog.classList.toggle(
      "dark",
      document.documentElement.classList.contains("dark"),
    );
    choose(config.provider);
    $("route").value = config.route;
    hint();
    dialog.showModal();
  };
  async function attach() {
    const chat = document.getElementById("chat-input");
    if (!chat) {
      button.remove();
      power.remove();
      return;
    }
    if ((button.isConnected && power.isConnected) || initializing) return;
    const target =
      document.getElementById("temporary-chat-button")?.parentElement ||
      document.getElementById("input-menu-button");
    if (!target) return;
    initializing = true;
    try {
      if (!config) {
        config = await api("settings");
        if (config.refresh) {
          location.reload();
          return;
        }
      }
      label();
      target.before(button, power);
    } catch {
      /* Signed-out and non-admin sessions retain the stock UI. */
    } finally {
      initializing = false;
    }
  }
  document.body.append(host);
  const timer = setInterval(attach, 700);
  attach();
  window.addEventListener("resize", () => {
    if (config) label();
  });
})();
