"use strict";
const $ = (id) => document.getElementById(id);
const paths = {
  plus: "M12 5v14M5 12h14",
  menu: "M3 6h18M3 12h18M3 18h18",
  power: "M12 2v10M6 5a9 9 0 1 0 12 0",
  back: "M20 12H4m7-7-7 7 7 7",
  settings:
    "M9 3h6l1 3 3 1 2 4-2 2 1 3-4 4-3-1-2 2-5-2v-3l-3-2V9l3-1zM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0",
  up: "M12 20V4M5 11l7-7 7 7",
  stop: "M6 6h12v12H6z",
  direct:
    "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M2 12h20M12 2q-9 10 0 20 9-10 0-20",
  chat: "M4 4h16v13H9l-5 4z",
  tor: "M12 2l9 4v5q0 7-9 11-9-4-9-11V6zM8 12l3 3 5-6",
  copy: "M9 9h12v12H9zM15 6V3H3v12h3",
  open: "M7 17 18 6M7 6h11v11",
  refresh:
    "M21 4v6h-6M3 20v-6h6M4 9a9 9 0 0 1 16-2l1 3M3 14l1 3a9 9 0 0 0 16-2",
  spark: "M10 3Q10 12 2 13q8 1 8 9 1-8 9-9-8-1-9-10M19 2v6m-3-3h6",
  note: "M4 3h12l4 4v14H4zM8 11h8m-8 4h6",
};
paths.onion = paths.tor;
function icon(name) {
  return (
    '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="' +
    paths[name] +
    '"/></svg>'
  );
}
document
  .querySelectorAll("[data-icon]")
  .forEach((n) => n.insertAdjacentHTML("afterbegin", icon(n.dataset.icon)));
for (let i = 0; i < 24; i++) {
  const y = 8 * i;
  $("map").insertAdjacentHTML(
    "beforeend",
    '<path fill="none" stroke="#dddbce" d="M-20 ' +
      (y + 70) +
      " C45 " +
      (y + 30) +
      " 80 " +
      (y + 110) +
      " 153 " +
      (y + 39) +
      " S243 " +
      (y + 70) +
      " 270 " +
      y +
      '"/>',
  );
}
const modes = {
  direct: ["Direct", "Public web search"],
  tor: ["Tor", "Public web via Tor"],
  onion: ["Onion", "Ahmia via Tor"],
  chat: ["Chat", "No web search"],
};
for (const [v, [label]] of Object.entries(modes)) {
  for (const id of ["mode", "route"]) $(id).add(new Option(label, v));
}
const defaults = {
  "LM Studio": "http://127.0.0.1:1234/v1",
  "llama.cpp": "http://127.0.0.1:8080/v1",
  API: "",
};
let config, provider, current, controller;
const sessions = [];
function el(tag, parent, cls = "", text = "") {
  const n = document.createElement(tag);
  n.className = cls;
  n.textContent = text;
  parent.append(n);
  return n;
}
function post(path, data = {}) {
  return fetch("/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    signal: path === "ask" ? controller.signal : undefined,
  });
}
async function api(path, data) {
  const res = await (await post(path, data)).json();
  if (res.error) throw Error(res.error);
  return res;
}
function showMode() {
  const v = $("mode").value;
  $("modeIcon").innerHTML = icon(v);
  $("hint").textContent = modes[v][1];
  $("query").placeholder =
    v === "chat"
      ? "Message the model…"
      : current
        ? "Ask a follow-up question…"
        : "Ask a research question…";
}
$("mode").onchange = showMode;
function saved() {
  return (
    config.provider === provider &&
    config.base === $("base").value.trim().replace(/\/+$/, "")
  );
}
function keyHint() {
  $("clearBox").hidden = !(saved() && config.hasKey);
  $("key").placeholder = $("clearBox").hidden
    ? "Stored with Windows account encryption"
    : "Key saved • leave blank to keep";
}
function choose(name) {
  provider = name;
  for (const b of $("providers").children)
    b.classList.toggle("selected", b.textContent === name);
  $("base").value = name === config.provider ? config.base : defaults[name];
  $("model").value = name === config.provider ? config.model : "";
  $("key").value = "";
  $("clear").checked = false;
  $("models").replaceChildren();
  $("found").textContent =
    "Enter any model ID or discover models from your server.";
  keyHint();
}
for (const name of Object.keys(defaults)) {
  const b = el("button", $("providers"), "", name);
  b.type = "button";
  b.onclick = () => choose(name);
}
$("base").oninput = () => {
  $("key").value = "";
  keyHint();
};
function fields() {
  return {
    provider,
    ...Object.fromEntries(
      ["base", "model", "key", "route"].map((id) => [id, $(id).value]),
    ),
    clear: $("clear").checked,
  };
}
async function pending(id, fn) {
  $(id).disabled = true;
  $("message").textContent = "";
  try {
    await fn();
  } catch (e) {
    $("message").textContent = e.message;
  } finally {
    $(id).disabled = false;
  }
}
$("discover").onclick = () =>
  pending("discover", async () => {
    $("found").textContent = "Checking connection…";
    try {
      const { models } = await api("models", fields());
      $("models").replaceChildren(...models.map((m) => new Option(m, m)));
      if (models.length && !$("model").value) $("model").value = models[0];
      $("found").textContent =
        models.length +
        (models.length === 1 ? " model" : " models") +
        " found. Choose from the list or type an ID.";
    } catch (e) {
      $("found").textContent = e.message;
    }
  });
$("install").onclick = () =>
  pending("install", async () => {
    $("message").textContent = "Downloading Tor…";
    config = await api("install");
    $("setup").hidden = config.tor;
    $("message").textContent = "Tor is ready.";
  });
$("preferences").onsubmit = (e) => {
  e.preventDefault();
  pending("save", async () => {
    config = await api("save", fields());
    $("key").value = "";
    $("mode").value = config.route;
    showMode();
    current = null;
    render();
    location.hash = "";
  });
};
function navigate() {
  const settings = location.hash === "#settings";
  document.body.classList.remove("open");
  $("settings").hidden = !settings;
  $("research").hidden = settings;
  $("crumb").textContent = settings ? "Settings" : "Research";
  $("provider").textContent =
    config.provider +
    "  /  " +
    (config.model || current?.at(-1)?.model || "Auto");
  if (settings) {
    choose(config.provider);
    $("route").value = config.route;
    $("setup").hidden = config.tor;
    $("message").textContent = "";
  }
  document.querySelector("main").scrollTop = 0;
}
window.onhashchange = navigate;
$("menu").onclick = () => document.body.classList.toggle("open");
document.querySelector("main").addEventListener("click", (e) => {
  if (!e.target.closest("#menu")) document.body.classList.remove("open");
});
$("quit").onclick = async () => {
  if (confirm("Quit Fieldnote and clear this session?")) {
    await api("quit");
    document.body.replaceChildren();
    el(
      "main",
      document.body,
      "",
      "Fieldnote has stopped. You can close this tab.",
    );
  }
};
function select(session) {
  current = session;
  location.hash = "";
  render();
  navigate();
  $("query").focus();
}
$("new").onclick = () => select(null);
for (const q of [
  "How do auroras form?",
  "Why do we dream?",
  "How do solar cells work?",
]) {
  el("button", $("examples"), "", q).onclick = () => {
    $("query").value = q;
    $("query").focus();
  };
}
function sources(node, t) {
  node.replaceChildren();
  if (!t.sources.length) return;
  el("span", el("h2", node, "", "Sources"), "count", t.sources.length);
  t.sources.forEach((s, i) => {
    const direct = t.route === "direct";
    const a = el(direct ? "a" : "button", node, "source");
    const host = new URL(s.link).hostname.replace(/^www\./, "");
    const top = el("div", a, "sourceTop");
    el("div", top, "num", i + 1);
    el("span", top, "", host);
    top.insertAdjacentHTML("beforeend", icon(direct ? "open" : "copy"));
    el("b", a, "", s.title || host);
    a.title =
      (direct ? "Open source" : "Copy URL for Tor Browser") +
      " • " +
      (t.read?.includes(i) ? "Page read" : "Search snippet") +
      "\n" +
      s.snippet;
    if (direct) {
      a.href = s.link;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
    } else
      a.onclick = async () => {
        await navigator.clipboard.writeText(s.link);
        top.querySelector("span").textContent = "Copied for Tor Browser";
      };
  });
}
function prose(node, t, refs) {
  node.replaceChildren();
  for (const paragraph of t.answer
    .replace(/<think>[\s\S]*?(?:<\/think>|$)/g, "")
    .trim()
    .split(/\n{2,}/)) {
    const p = el("p", node);
    for (const part of paragraph.split(
      /(\[\d+(?:,\s*\d+)*\]|\*\*[^*]+\*\*)/g,
    )) {
      if (part.startsWith("**") && part.endsWith("**"))
        el("strong", p, "", part.slice(2, -2));
      else if (/^\[\d/.test(part) && t.sources.length) {
        for (const n of part.match(/\d+/g)) {
          const ref = refs.children[Number(n)];
          if (!ref || Number(n) < 1) {
            p.append("[" + n + "]");
            continue;
          }
          const b = el("button", p, "cite", n);
          b.title = t.sources[n - 1].title;
          b.onclick = () => ref.focus();
        }
      } else p.append(part);
    }
  }
}
function draw(t) {
  const article = el("article", $("turns"));
  el(
    "div",
    article,
    "meta",
    modes[t.route][0] + (t.route === "chat" ? "" : " search"),
  );
  el("h1", article, "", t.query);
  const columns = el("div", article, "columns"),
    left = el("div", columns),
    refs = el("div", columns, "sources");
  const label = el("div", left, "answerLabel");
  label.innerHTML = icon("spark") + "Answer";
  const content = el("div", left, "prose"),
    status = el("div", left),
    actions = el("div", left);
  let lastSources, lastRead;
  function update() {
    if (lastSources !== t.sources || lastRead !== t.read) {
      sources(refs, t);
      lastSources = t.sources;
      lastRead = t.read;
    }
    prose(content, t, refs);
    status.className = t.error ? "error" : t.done || t.answer ? "" : "status";
    status.textContent = t.error || (t.done || t.answer ? "" : t.status);
    if (t.done && t.answer) {
      actions.className = "actions";
      const copy = el("button", actions);
      copy.innerHTML = icon("copy") + "Copy answer";
      copy.onclick = async () => {
        await navigator.clipboard.writeText(t.answer);
        copy.textContent = "Copied";
      };
      el("span", actions, "", t.model);
    }
  }
  update();
  t.update = update;
}
function render() {
  $("research").classList.toggle("empty", !current);
  $("welcome").hidden = $("examples").hidden = !!current;
  $("turns").replaceChildren();
  $("recent").replaceChildren();
  for (const s of sessions) {
    const b = el("button", $("recent"), s === current ? "active" : "");
    b.innerHTML = icon("note");
    el("span", b, "", s[0].query);
    b.onclick = () => select(s);
  }
  current?.forEach(draw);
  showMode();
}
$("query").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("composer").requestSubmit();
  }
};
$("send").onclick = (e) => {
  if (controller) {
    e.preventDefault();
    controller.abort();
  }
};
$("composer").onsubmit = async (e) => {
  e.preventDefault();
  const query = $("query").value.trim(),
    route = $("mode").value;
  if (controller || !query) return;
  if (["tor", "onion"].includes(route) && !config.tor) {
    window.addEventListener(
      "hashchange",
      () => {
        $("route").value = route;
        $("message").textContent = "Set up Tor below, then save settings.";
      },
      { once: true },
    );
    location.hash = "settings";
    return;
  }
  if (!current) {
    current = [];
    sessions.unshift(current);
  }
  const history = current
    .filter(
      (t) =>
        t.route === route &&
        t.base === config.base &&
        t.provider === config.provider &&
        t.done &&
        !t.error,
    )
    .slice(-3)
    .map((t) => ({ query: t.query, answer: t.answer.slice(0, 1400) }));
  const t = {
    query,
    route,
    answer: "",
    sources: [],
    status: "Starting…",
    base: config.base,
    provider: config.provider,
  };
  current.push(t);
  $("query").value = "";
  controller = new AbortController();
  $("send").innerHTML = icon("stop");
  $("send").ariaLabel = "Stop";
  render();
  $("turns").lastChild.scrollIntoView();
  try {
    const res = await post("ask", {
      query,
      route,
      history,
      base: config.base,
      provider: config.provider,
    });
    const stream = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let pending = "";
    while (true) {
      const { done, value } = await stream.read();
      if (done) break;
      const lines = (pending + value).split("\n");
      pending = lines.pop();
      for (const line of lines) {
        const msg = JSON.parse(line);
        if (msg.token) t.answer += msg.token;
        else if (!msg.done) Object.assign(t, msg);
      }
      t.update();
    }
  } catch (err) {
    t.error =
      err.name === "AbortError"
        ? "Stopped."
        : "Fieldnote disconnected. Open the app again.";
  } finally {
    controller = null;
    $("send").innerHTML = icon("up");
    $("send").ariaLabel = "Send";
    t.done = true;
    t.update();
    if (current?.includes(t) && t.model)
      $("provider").textContent = config.provider + "  /  " + t.model;
    if (t.error && !$("query").value && current?.includes(t))
      $("query").value = t.query;
  }
};
api("settings")
  .then((c) => {
    config = c;
    $("mode").value = c.route;
    render();
    navigate();
    $("query").focus();
  })
  .catch(() => {
    $("crumb").textContent = "Reconnect by launching Fieldnote again.";
  });
