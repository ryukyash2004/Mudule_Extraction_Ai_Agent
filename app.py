"""
Streamlit app for the Module Extraction AI Agent

Features:
 - URL Input: paste one URL per line
 - Status Tracking: spinner and progress bars for crawling and processing
 - Interactive Tree: Module > Submodule > Description via expanders
 - JSON Viewer & Download: view/copy/download final output

Usage:
  streamlit run app.py

Note: Requires `streamlit` in the environment. Set GROQ_API_KEY or provider creds for LLM calls.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import List, Tuple

import streamlit as st
from dotenv import load_dotenv

from scraper import Crawler
from agent import call_llm, parse_json_from_llm, merge_modules

# Load environment variables from a .env file (e.g., GROQ_API_KEY)
load_dotenv()

# show status about GROQ key in the sidebar
if os.environ.get("GROQ_API_KEY"):
    st.sidebar.success("GROQ_API_KEY loaded from environment")
else:
    st.sidebar.warning("GROQ_API_KEY not found. Copy .env.example to .env and set GROQ_API_KEY or set env var.")


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("module-extract-app")


st.set_page_config(page_title="Module Extraction Agent", layout="wide")

st.title("Module Extraction Agent 🔍")
st.write("Enter documentation URLs (one per line), then run extraction to infer Modules and Submodules.")

# --- Sidebar inputs ---
with st.sidebar:
    st.header("Inputs")
    urls_text = st.text_area("Seed URLs (one per line)", height=150)
    max_pages = st.number_input("Max pages to crawl", min_value=1, max_value=5000, value=300, step=10)
    chunk_chars = st.number_input("Chunk size (chars)", min_value=500, max_value=8000, value=3000, step=250)
    run_button = st.button("Run Extraction")


def _gather_chunks(crawled: dict, max_chars: int) -> List[Tuple[str, str]]:
    """Return list of tuples (url, chunk_text)"""
    chunks = []
    for url, text in crawled.items():
        for c in Crawler.chunk_text(text, max_chars=max_chars):
            chunks.append((url, c))
    return chunks


def _process_chunks(chunks: List[Tuple[str, str]]):
    """Call the LLM for each chunk and parse outputs. Returns list of ModuleSchema-like dicts."""
    all_modules = []

    total = len(chunks)
    progress = st.progress(0)
    status = st.empty()

    for idx, (url, chunk) in enumerate(chunks):
        status.text(f"Processing chunk {idx+1}/{total} (from {url})")
        try:
            prompt = (
                "You are a strict JSON-only response generator. Given the following documentation text, "
                "identify major functional modules and their submodules. For each module, produce an object "
                "matching EXACTLY this schema: {\"module\": \"\", \"Description\": \"\", \"Submodules\": {\"submodule_name\": \"description\"}}. "
                "Return a JSON array (list) of these objects ONLY, and nothing else. Do not add commentary. "
                "Descriptions must be based ONLY on the provided text and should be concise (1-2 sentences).\n\n"
                "DOCUMENTATION TEXT:\n\n" + chunk
            )
            llm_out = call_llm(prompt)
            mods = parse_json_from_llm(llm_out)
            all_modules.extend(mods)
        except Exception as e:
            logger.warning("Failed to process chunk %d: %s", idx, e)
            # show small message but continue
            st.warning(f"Warning: failed to process chunk {idx+1}: {e}")
        # update progress
        progress.progress(int((idx + 1) / total * 100))

    status.text("Processing complete.")
    progress.empty()
    return all_modules


# --- Main flow ---
if run_button:
    # parse URLs
    urls = [u.strip() for u in urls_text.splitlines() if u.strip()]
    if not urls:
        st.error("Please enter at least one URL in the input box.")
    else:
        # Single-line status container (replaces long log list) and internal logs for download
        status_container = st.empty()
        logs = []  # keep ordered log messages for download only
        progress_bar = st.progress(0)

        def _set_status(msg: str):
            # update a single-line status and record it internally
            try:
                status_container.info(msg)
            except Exception:
                status_container.text(msg)
            logs.append(msg)

        crawler = Crawler(max_pages=int(max_pages))
        scraped = {}  # url -> content

        # ensure cancel state is reset and add a cancel button for user
        if "cancel_requested" not in st.session_state:
            st.session_state.cancel_requested = False
        if "running" not in st.session_state:
            st.session_state.running = False

        # Show cancel button while running
        cancel_col, _ = st.columns([1, 3])
        with cancel_col:
            if st.session_state.get("running"):
                if st.button("Cancel"):
                    st.session_state.cancel_requested = True
                    _append_log("🛑 Cancel requested by user — stopping crawl...")

        st.session_state.running = True

        try:
            gen = crawler.crawl_generator(urls, max_depth=3, stop_checker=lambda: st.session_state.get("cancel_requested", False))
            for update in gen:
                ev = update.get("event")
                if ev == "start":
                    _set_status(f"🔍 Starting crawl for: {', '.join(update.get('start_urls', []))}")
                    progress_bar.progress(0)
                elif ev == "searching_links":
                    _set_status(f"🔎 Searching internal links: {update.get('url')}")
                    time.sleep(0.01)
                elif ev == "link":
                    # record discovered link internally but avoid UI flood
                    logs.append(f"🔗 Discovered link {update.get('link')} (from {update.get('from')})")
                elif ev == "page":
                    url = update.get('url')
                    visited = update.get('visited', 0)
                    content = update.get('content')
                    if content:
                        scraped[url] = content
                        _set_status(f"📄 Currently crawling: {url}")
                    else:
                        _set_status(f"⚠️ No content at {url}")
                    # update stage 1 progress (0% -> 50%) based on visited vs max_pages
                    pct = min(50, int((visited / int(max_pages)) * 50))
                    progress_bar.progress(pct)
                    # heartbeat to keep Streamlit connection alive
                    time.sleep(0.01)
                elif ev == "done":
                    _set_status(f"✅ Finished crawling — fetched {update.get('fetched_pages')} pages")
                    progress_bar.progress(50)
                elif ev == "cancelled":
                    _set_status("⚠️ Crawl cancelled by user")
                    progress_bar.progress(0)
                    break
        except Exception as e:
            st.error(f"Crawling failed: {e}")

        st.session_state.running = False

        st.success(f"Crawled {len(scraped)} pages with extracted content.")

        if not scraped:
            st.warning("No content was extracted from the provided URLs.")
        else:
            # Build chunks
            chunks = _gather_chunks(scraped, max_chars=int(chunk_chars))
            st.info(f"Prepared {len(chunks)} chunk(s) for LLM processing.")

            if not chunks:
                st.warning("No chunks to process. Try increasing chunk size or crawling more pages.")
            else:
                # Process chunks (LLM calls)
                with st.expander("Processing details (click to expand)", expanded=False):
                    st.write("Processing chunks with the LLM. Progress shown in the main panel.")

                # LLM initialization and processing: use single-line status and continuous progress
                _set_status("🧠 Initializing Llama 3.3 for Module Inference...")
                # set processing progress to 75% during inference phase
                progress_bar.progress(75)

                total_chunks = len(chunks)
                processed = 0
                for idx, (url, chunk) in enumerate(chunks):
                    if st.session_state.get("cancel_requested"):
                        _set_status("🛑 Cancel requested — stopping inference processing.")
                        break
                    _set_status(f"🧩 Processing chunk {idx+1}/{total_chunks} (from {url})")
                    try:
                        prompt = (
                            "You are a strict JSON-only response generator. Given the following documentation text, "
                            "identify major functional modules and their submodules. For each module, produce an object "
                            "matching EXACTLY this schema: {\"module\": \"\", \"Description\": \"\", \"Submodules\": {\"submodule_name\": \"description\"}}. "
                            "Return a JSON array (list) of these objects ONLY, and nothing else. Do not add commentary. "
                            "Descriptions must be based ONLY on the provided text and should be concise (1-2 sentences).\n\n"
                            "DOCUMENTATION TEXT:\n\n" + chunk
                        )
                        llm_out = call_llm(prompt)
                        mods = parse_json_from_llm(llm_out)
                        all_module_objs.extend(mods)
                    except Exception as e:
                        logger.warning("Failed to process chunk %d: %s", idx, e)
                        st.warning(f"Warning: failed to process chunk {idx+1}: {e}")
                    processed += 1
                    # keep stage 2 at 75% while processing to indicate active work
                    progress_bar.progress(75)
                    # heartbeat
                    time.sleep(0.01)

                # Merge and create final
                merged = merge_modules(all_module_objs)
                final = {"modules": merged}

                # finalize UI
                if st.session_state.get("cancel_requested"):
                    _set_status("Extraction cancelled by user.")
                    progress_bar.progress(0)
                    st.warning("Extraction cancelled by user.")
                else:
                    progress_bar.progress(100)
                    _set_status("✅ Inference complete — results ready")
                    st.success("Extraction finished — 100%")

                # hide the progress bar to clean up the UI
                try:
                    progress_bar.empty()
                except Exception:
                    pass

                st.header("Extracted Modules")
                if not merged:
                    st.warning("No valid modules were produced by the LLM.")
                else:
                    # show structured JSON and a readable expander list
                    st.json(final)
                    for mod in merged:
                        title = f"{mod['module']} — {mod['Description']}"
                        with st.expander(title, expanded=False):
                            st.markdown("**Submodules:**")
                            for sname, sdesc in mod.get("Submodules", {}).items():
                                st.write(f"- **{sname}**: {sdesc}")

                # Raw JSON download and log download
                json_text = json.dumps(final, indent=2, ensure_ascii=False)
                col1, col2 = st.columns([3, 1])
                with col2:
                    st.download_button("Download JSON", data=json_text, file_name="modules.json", mime="application/json")
                    st.download_button("Download Log", data="\n".join(logs), file_name="run.log", mime="text/plain")

                st.header("Run Logs")
                log_text = "\n".join(logs)
                st.text_area("Logs", value=log_text, height=200)
                st.download_button("Download Log", data=log_text, file_name="run.log", mime="text/plain")
else:
    st.info("Enter one or more documentation URLs on the left and click 'Run Extraction' to begin.")
