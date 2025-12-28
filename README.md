# Module Extraction AI Agent 🔍

A Python-based agent that crawls product/help documentation, extracts meaningful textual content, and uses an LLM (via `langchain-groq`) to infer a structured product/module hierarchy (Modules, Submodules, and descriptions).

---

## 📌 Project Structure

- `scraper.py` — Recursive, domain-limited crawler (requests + BeautifulSoup). Extracts content from `<main>`, `<article>`, and content-like divs and returns cleaned text chunks. Implements `visited_urls` to avoid loops and handles redirects/broken links gracefully.
- `agent.py` — CLI entrypoint. Orchestrates crawling, chunking, LLM inference (Llama 3 70B via `langchain-groq`), JSON parsing and validation (Pydantic), and merging of module outputs.
- `app.py` — Streamlit web UI for interactive runs: URL input, live progress, interactive Module → Submodule view, raw JSON viewer and download.
- `requirements.txt` — Project dependencies.
- `.env.example` — Example environment file (copy to `.env` and set `GROQ_API_KEY=`) — do NOT commit real keys.
- `scripts/setup_env.ps1` — PowerShell helper to create/prepare `.venv` and install requirements.

---

## 🎯 Purpose & Goals

- Extract a product/documentation hierarchy automatically from help/docs websites.
- Provide structured JSON output following this schema:

```json
{
  "module": "",
  "Description": "",
  "Submodules": {"submodule_name": "description"}
}
```

- Support multiple seed URLs, handle redirects, filter out nav/footers, and avoid infinite crawl loops.

---

## 🔍 How it works (high level)

1. Crawler (requests + BeautifulSoup)
   - Starts from one or more seed URLs and performs a same-domain recursive crawl.
   - Filters content by selecting `<main>` / `<article>` or `div` classes likely to contain the main text (e.g., `content`, `doc`, `help`). Falls back to aggregated `<p>` blocks when necessary.
   - Uses `visited_urls` set to prevent cycles and respects a configurable `max_pages` limit.
   - Supports a generator-based interface via `Crawler.crawl_generator(...)` which yields incremental events (`start`, `page`, `link`, `done`) so UIs (like Streamlit) can receive streaming updates and keep a heartbeat while crawling.
   - Returns `url -> cleaned_text` mapping when using the non-generator `crawl` method; use the generator if you need live progress.

2. Chunking
   - Large pages are split into logical chunks (preserving paragraph boundaries) with a configurable `max_chars` per chunk to avoid sending too-large prompts to the LLM.

3. LLM Inference
   - For each chunk, the code forms a strict prompt asking for JSON-only output that follows the schema above.
   - Uses `langchain-groq` / Groq wrapper to call Llama 3 70B (via the `Groq` client). Environment key `GROQ_API_KEY` is read from `.env` or environment.

4. Parsing & Merging
   - The agent attempts to parse the JSON array returned by the LLM and validate each object using `pydantic` (`ModuleSchema`).
   - Modules with identical names are merged (submodules combined; longer description preferred).

5. Output
   - Final JSON: `{ "modules": [ ... ] }` and written to stdout or file (CLI) or displayed/downloadable in the Streamlit app.

---

## ✅ Features & Robustness

- Handles multiple seed URLs.
- Domain-limited crawling and `visited_urls` to prevent infinite recursion.
- Gracefully handles non-HTML, broken links, and HTTP errors.
- Strict prompt engineering to encourage JSON-only LLM responses; parser tolerates LLM extraneous text by extracting the first JSON array.
- **Streaming crawler**: `Crawler.crawl_generator(...)` yields incremental events (`start`, `searching_links`, `page`, `link`, `done`, `cancelled`) so UIs can render updates and maintain a heartbeat during long crawls.
- **Single-line status & continuous progress bar** in the Streamlit app: the UI updates a single status message (e.g., `Currently crawling: [URL]`) and a continuous progress bar with the following semantics:
  - Stage 1 (Scraping): 0% → 50% as pages are crawled relative to `max_pages`.
  - Stage 2 (AI Inference): shows 75% while chunks are processed and 100% when the final JSON is ready.
  - The progress bar is removed or replaced with a success state once complete for a clean UI.
- **Cancel & download logs**: the app includes a Cancel button (cooperative cancellation via a stop checker) and a downloadable run log (`run.log`) maintained in memory and available after the run.
- Streamlit UI displays final structured JSON via `st.json(...)` and a readable Module > Submodule view.

---

## ⚙️ Setup

1. Create virtual environment and install requirements (Windows PowerShell):

```powershell
# Run the helper script
.\scripts\setup_env.ps1
# Activate venv in your shell
.\.venv\Scripts\Activate.ps1
```

2. Configure credentials

```text
# Copy the example and add your key
copy .env.example .env
# Edit .env and set GROQ_API_KEY=your_key_here
```

3. Run the CLI agent

```bash
python agent.py --urls https://help.example.com/ --output modules.json
```

4. Run the Streamlit UI

```bash
streamlit run app.py
```

---

## 🔐 Security

- Do not commit `.env` with real secrets. `.env` is included in `.gitignore`.
- Use `.env.example` as a template.

---

## 🧪 Testing & Development

- Included tests:
  - `tests/test_scraper.py` — validates the generator events emitted by `crawl_generator` and cancellation behavior using mocked HTTP responses.
  - `tests/test_agent.py` — validates `parse_json_from_llm` and `merge_modules` behavior.

- Run unit tests locally (venv installed):

```bash
.venv\Scripts\Activate.ps1  # (PowerShell)
python -m pytest -q
```

- To run the app locally, use the Streamlit command above. For CI, create a job that installs requirements and runs `pytest` (and linting).

---

## 🔭 Recommendations & Next Steps

- Add unit tests with mocks for the LLM to make the pipeline deterministic in CI.
- Optionally add a caching layer to avoid re-crawling unchanged pages.
- Consider using Playwright for JS-heavy sites that require client-side rendering.
- Add rate-limiting and politeness delays when crawling large domains.
- Improve LLM resilience by applying a small validator or a secondary pass to fix minor formatting issues before JSON parsing.

---

## 📄 Example

After running the agent on a docs site, the final JSON returned looks like:

```json
{
  "modules": [
    {
      "module": "Account Management",
      "Description": "Settings and operations for user accounts, sign-in, and security.",
      "Submodules": {
        "Login": "How to sign in and authentication options",
        "Password Reset": "Steps to reset a forgotten password"
      }
    }
  ]
}
```

---

If you want, I can add unit tests (mocked LLMs), a small example set of docs for a smoke test, or an automated GitHub Actions workflow — which would you like me to do next?