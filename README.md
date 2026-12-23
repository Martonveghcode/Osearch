# Osearch

Osearch adds web research and optional Tor routing to [Open WebUI](https://github.com/open-webui/open-webui) on Windows. The original Open WebUI chat, model selector, sidebar and source viewer stay in place. A **Research** button opens connection and search settings in the same tab.

[**Download Fieldnote.exe for Windows x64**](https://github.com/Martonveghcode/Osearch/releases/latest/download/Fieldnote.exe) · [Releases](https://github.com/Martonveghcode/Osearch/releases) · [MIT license](LICENSE)

![Open WebUI in dark mode showing Qwen’s web searches, page fetches and cited response about Library Genesis mirrors](docs/research.png)

## What you need

The Windows launcher is named **Fieldnote.exe**. Download just this file to get started. **No SearXNG, Docker or separate search server is required.** The built-in reader queries DuckDuckGo, Mwmbl and English Wikipedia in parallel.

| Component | How you get it |
| --- | --- |
| Launcher, search reader, model connections, Research controls and uv installer | Included in the EXE |
| Python 3.11, Open WebUI 0.14.0 and dependencies | Installed automatically on first launch. Allow several GB of disk space and an internet connection. |
| Chat model | Connect your own LM Studio or llama.cpp server with a model, or enter an OpenAI-compatible API endpoint, model ID and credentials. |
| Tor | Optional. Choose **Set up Tor** in Research settings to download it. Direct search works without Tor. |

## Get started

1. Download and double-click `Fieldnote.exe` on Windows x64. This release is unsigned. The launcher opens a startup page and then [Open WebUI](http://127.0.0.1:3000).
2. Create the first local administrator account, or sign in to your existing workspace. Open **Research · Direct** in the chat toolbar. During a conversation it appears next to the **+** button in the composer. On narrow screens look for the globe icon.
3. Pick your provider, enter its API base URL and use **Find models** or type a model ID. Choose the research route and select **Save settings**. Supply your own model or API account. Use a model with native tool calling for research.
4. Ask a question such as *Search the web for why auroras have different colors. Read one NASA source and cite it.* Expand the tool activity to inspect the search and page reads.

Click the **power button beside Research** or choose **Research → Shut down**. After confirmation, Fieldnote stops Open WebUI, the reader and its Tor process. It tries to close the tab. If your browser keeps it open, you can close it manually. Closing the tab alone leaves the server running.

On Windows, Fieldnote uses the LM Studio CLI to unload the selected local model and idle models used during the session. Busy or queued models stay loaded. Fieldnote stops the local LM Studio server only if it started that server and no models remain. LM Studio itself, independently launched llama.cpp servers and remote APIs stay running.

## Connect a model

| Provider | API base URL | Setup |
| --- | --- | --- |
| [LM Studio](https://lmstudio.ai/) | `http://127.0.0.1:1234/v1` | Download a chat model and start the local server. Fieldnote can start it on demand if the standard Windows `lms.exe` is installed. |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | `http://127.0.0.1:8080/v1` | Run `llama-server -m model.gguf --host 127.0.0.1 --port 8080 -c 8192` and select the served model. |
| OpenAI-compatible API | Your provider's HTTPS base URL, typically ending in `/v1` | Supply a chat model ID and bearer key if required. Usage may incur charges. |

Fieldnote calls `POST /chat/completions`. It uses `GET /models` only for discovery or when the model field is blank. If discovery is unavailable, type the model ID. Loading, GPU offload and context size are controlled by your provider. If a local model produces garbled answers, reload it in the server and check its memory settings.

<details>
<summary>See the connection and routing controls</summary>

![Research settings inside Open WebUI](docs/settings.png)

</details>

## Where requests go

| Mode | Retrieval | Model |
| --- | --- | --- |
| Direct (default) | Searches DuckDuckGo, Mwmbl and English Wikipedia in parallel and reads public pages the model chooses. Public sites see your IP. Onion tools still require Tor and a local model. | Local or remote for the public web |
| Tor | Public searches and page reads use Tor with remote DNS. | Loopback only |
| Onion only | Searches Ahmia or reads v3 onion URLs over Tor. Blocks ordinary web research. | Loopback only |
| Off | Blocks the research tools. | Local or remote |

**Set up Tor** downloads the Windows Tor Expert Bundle directly from the Tor Project and checks its SHA-256 before extraction. No search terms accompany this download. Tor starts on the first private request. Failed private searches never retry over Direct.

Direct public research has no fixed tool-call count. Older results are shortened in requests to the model as evidence accumulates. The chat keeps the full tool results. The model's configured context length still determines how much it can process at once. For longer local research sessions, set the context length in your model server to 32K if the model and hardware support it.

Tor covers the reader's requests. It does not cover browser navigation, links you open yourself, or model traffic. Use Tor Browser to visit a private source. Open WebUI can send conversation history, attachments and retrieved content to the selected model. Start a new chat before changing to a remote provider. A local model server can also log or forward requests.

## Storage and compatibility

- Provider settings live in `%LOCALAPPDATA%\Fieldnote\settings.json`. Windows DPAPI protects saved keys for the current Windows account. Changing provider or endpoint clears the saved key.
- Fresh installations keep the runtime, logs and Open WebUI database in `%LOCALAPPDATA%\Fieldnote\OpenWebUI`. Standard chats are stored by Open WebUI. Use Temporary Chat for unsaved conversations.
- The launcher also recognizes the original AI Research installation layout with `webui\Scripts\python.exe`, `config\webui.key`, `security-patches` and `data\webui\webui.db` in the same root. Keep the executable in that installation or its `Fieldnote\outputs` subfolder to reuse the workspace. `FIELDNOTE_ROOT` can specify this root explicitly. Back up your workspace before changing versions.
- The managed provider settings apply at runtime. Existing model profiles and research tools are retained. The app creates missing profiles on the first admin visit. File indexing uses the original local LM Studio embedding endpoint and needs `text-embedding-nomic-embed-text-v1.5` if you use it.
- Ports `3000` and `18765` must be available on loopback. If startup fails, check `logs\fieldnote.log` under the installation root. Sites may block automated searches or Tor exits. Verify important claims using the cited sources.

## Build and modify

Use Windows x64, Python 3.12 and PowerShell from the repository root.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe app.py
```

Quit the app, then build the single-file distribution.

```powershell
.\build.ps1 -Python .\.venv\Scripts\python.exe
```

The build writes `outputs\Fieldnote.exe`. Pass `--no-browser` for local testing. The tests use a mock model server and require no live credentials.

- [app.py](app.py) launches Open WebUI and serves its private search and model adapters.
- [webui_host/](webui_host/) integrates Open WebUI with the research tools and settings endpoints. [runtime.txt](webui_host/runtime.txt) pins the separate Python 3.11 environment.
- [models.py](models.py) handles provider settings, model discovery and streamed responses.
- [reader.py](reader.py) ranks results and extracts text from public HTML and plain-text pages.
- [private.py](private.py) manages Tor and the isolated reader process.
- [controls.js](static/controls.js) adds the Research dialog through Open WebUI's loader hook without modifying installed frontend files.

Fieldnote's launcher and integration code are available under the [MIT license](LICENSE). [Open WebUI](https://github.com/open-webui/open-webui/blob/main/LICENSE) retains its own branding and license. The launcher includes [uv](https://github.com/astral-sh/uv) with its license files. Other software, models and services retain their respective licenses and terms.
