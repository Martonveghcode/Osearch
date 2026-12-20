# Fieldnote

A Windows research assistant that opens in your browser. Ask a question, see sources arrive, and follow the citations as your model writes. Switch between direct web search, Tor, onion services, and plain chat in the same tab.

[**Download Fieldnote.exe for Windows x64**](https://github.com/Martonveghcode/Fieldnote/releases/latest/download/Fieldnote.exe) · [Releases](https://github.com/Martonveghcode/Fieldnote/releases) · [MIT license](LICENSE)

![Fieldnote answering a live research question with a local LM Studio model and numbered sources](docs/research.png)

## Start in one click

1. Download and run `Fieldnote.exe`. The app opens [127.0.0.1:18768](http://127.0.0.1:18768) in your default browser. The release is unsigned.
2. Open **Settings**. Choose a provider and enter the API base URL. Use **Find models** or type an ID directly. Save your settings.
3. Pick a mode under the question box. Ask a question or paste a single article URL. Hover over a source to see whether Fieldnote read the page or used a search snippet. Select a citation to focus its source.

The executable includes the interface, search reader, Python runtime and model client. Supply your own model server or API account. There is no separate settings program, Open WebUI installation, Docker service or SearXNG server to maintain.

Closing the tab clears its session. Launch the executable again to reopen the interface. Use the power button beside Settings to stop the server and its Tor process. The model server runs independently.

## Connect a model

| Provider | API base URL | Setup |
| --- | --- | --- |
| [LM Studio](https://lmstudio.ai/) | `http://127.0.0.1:1234/v1` | Download a chat model and start the local server. Fieldnote can start it on demand if the standard Windows `lms.exe` is installed. |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | `http://127.0.0.1:8080/v1` | Run `llama-server -m model.gguf --host 127.0.0.1 --port 8080 -c 8192` and select the served model. |
| OpenAI-compatible API | Your provider's HTTPS base URL, typically ending in `/v1` | Supply a chat model ID and bearer key if required. Usage may incur charges. |

Fieldnote calls `POST /chat/completions`. It uses `GET /models` only for discovery or when the model field is blank. If discovery is unavailable, type the model ID. Loading, GPU offload and context size are controlled by your provider. If a local model produces garbled answers, reload it in the server and check its memory settings.

<details>
<summary>See the connection and routing controls</summary>

![Fieldnote browser settings](docs/settings.png)

</details>

## Where requests go

| Mode | Retrieval | Model |
| --- | --- | --- |
| Direct (default) | Queries DuckDuckGo, Mwmbl and English Wikipedia concurrently. Sites see your IP. A pasted URL goes straight to the reader. | Local or remote |
| Tor | Public search and page requests use Tor with remote DNS. | Loopback only |
| Onion | Searches Ahmia or reads a v3 onion URL through a separate Tor SOCKS port. | Loopback only |
| Chat | No web retrieval. | Local or remote |

**Set up Tor** in Settings downloads the Windows Tor Expert Bundle directly from the Tor Project once and checks its SHA-256 before extraction. No search terms accompany this download. Tor starts only for a private request. Private searches never retry over Direct. Source buttons in those modes copy URLs for Tor Browser so the default browser does not open them directly.

The selected model receives your question, relevant excerpts and up to three recent turns from the same mode and connection. A local server can still log or forward requests. Tor covers retrieval only. This app does not anonymize the browser, the model server or other computer traffic. Keep private information out of web searches.

Settings live in `%LOCALAPPDATA%\Fieldnote\settings.json`. Saved API keys use Windows DPAPI for the current account and are cleared when you change provider or endpoint. Conversations stay in tab memory. Other programs under the same Windows account are part of the trust boundary.

## How it works

The reader ranks and deduplicates results, displays up to five domains and reads up to three pages in parallel. Direct mode gives these parallel reads 1.25 seconds for a multi-result search, then uses available snippets for slower sites. The reader accepts HTML and plain text, validates redirect destinations and skips scripts. Some sites block automated requests, particularly from Tor exits. Search availability varies and model citations can be wrong. Check important claims against the sources.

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

- [app.py](app.py) serves the loopback interface and streams newline-delimited JSON.
- [models.py](models.py) handles provider settings, model discovery and streamed answers.
- [reader.py](reader.py) contains search adapters, ranking and bounded text extraction.
- [private.py](private.py) manages Tor and the isolated reader process.
- [static/](static/) contains the browser interface, written in HTML, CSS and JavaScript.

Fieldnote is available under the [MIT license](LICENSE). Third-party software, models and services retain their own licenses and terms.
