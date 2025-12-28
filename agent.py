"""
agent.py

CLI entrypoint that accepts `--urls` (multiple) and `--output` (optional file).

Workflow:
 - Use `Crawler` from `scraper.py` to crawl and extract text per URL
 - Chunk the extracted text and feed each chunk to an LLM (via `langchain-groq`) with a strict instruction to return JSON following the schema
 - Parse, validate and merge module outputs, then print (or save) final JSON

Usage:
    python agent.py --urls https://help.instagram.com/ https://example.com/docs/ --output result.json

Environment:
 - Copy `.env.example` to `.env` and set `GROQ_API_KEY`, or set `GROQ_API_KEY` in your environment for `langchain-groq` usage.
"""

from __future__ import annotations

import argparse
import json
import os
import logging
from typing import Dict, List, Any

from pydantic import BaseModel, Field, ValidationError

from scraper import Crawler
from dotenv import load_dotenv

# Load environment variables from a .env file (e.g., GROQ_API_KEY)
load_dotenv()

# Attempt to import the Groq LLM wrapper
try:
    from langchain_groq import Groq
except Exception:
    Groq = None  # We validate availability at runtime


logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("module-extract-agent")

if os.environ.get("GROQ_API_KEY"):
    logger.info("GROQ_API_KEY found in environment.")
else:
    logger.info("GROQ_API_KEY not found. Copy .env.example to .env and set GROQ_API_KEY for LLM access (or set env var).")


class ModuleSchema(BaseModel):
    module: str = Field(..., description="Module name")
    Description: str = Field(..., description="Module description (derived from docs)")
    Submodules: Dict[str, str] = Field(..., description="Mapping of submodule name to description")


def make_prompt(text_chunk: str) -> str:
    return (
        "You are a strict JSON-only response generator. Given the following documentation text, "
        "identify major functional modules and their submodules. For each module, produce an object "
        "matching EXACTLY this schema: {\"module\": \"\", \"Description\": \"\", \"Submodules\": {\"submodule_name\": \"description\"}}. "
        "Return a JSON array (list) of these objects ONLY, and nothing else. Do not add commentary. "
        "Descriptions must be based ONLY on the provided text and should be concise (1-2 sentences).\n\n"
        "DOCUMENTATION TEXT:\n\n" + text_chunk
    )


def call_llm(prompt: str) -> str:
    """Call Llama 3 70B via langchain-groq. The runtime expects the user to set up any necessary env vars.

    Notes: If `langchain_groq` isn't installed or configured, this will raise an informative error.
    """
    if Groq is None:
        raise RuntimeError(
            "The package `langchain-groq` is required. Install it and set necessary credentials (e.g., GROQ_API_KEY)."
        )
    # Basic instantiation; adjust as needed for provider-specific args
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        logger.warning("GROQ_API_KEY not set; attempting without explicit key (may fail).")
    llm = Groq(api_key=api_key, model="llama-3-70b")
    try:
        # Many LLM wrappers implement __call__ or .complete/.generate — we attempt __call__ first
        resp = llm(prompt)
        if isinstance(resp, str):
            return resp
        # fallback: if resp is more complex (object), stringify
        return str(resp)
    except Exception as exc:
        # Try a second interface
        if hasattr(llm, "generate"):
            gen = llm.generate([prompt])
            # attempt to extract text
            try:
                return gen.generations[0][0].text
            except Exception:
                return str(gen)
        raise


def parse_json_from_llm(output_text: str) -> List[ModuleSchema]:
    """Attempt to safely parse JSON array from LLM output.

    LLM may add extraneous whitespace; we attempt to locate the first '[' and parse from there.
    """
    start = output_text.find("[")
    end = output_text.rfind("]")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("LLM output did not contain a JSON array")
    raw = output_text[start : end + 1]
    parsed = json.loads(raw)
    modules = []
    for obj in parsed:
        try:
            ms = ModuleSchema(**obj)
            modules.append(ms)
        except ValidationError as e:
            logger.warning("Validation error for module object: %s", e)
            # skip invalid objects
    return modules


def merge_modules(all_modules: List[ModuleSchema]) -> List[Dict[str, Any]]:
    """Merge modules with the same name by combining submodules and choosing the longest description."""
    merged: Dict[str, ModuleSchema] = {}
    for m in all_modules:
        key = m.module.strip()
        if key in merged:
            existing = merged[key]
            # choose longer description
            if len(m.Description) > len(existing.Description):
                existing.Description = m.Description
            # merge submodules
            for sname, sdesc in m.Submodules.items():
                if sname not in existing.Submodules:
                    existing.Submodules[sname] = sdesc
        else:
            merged[key] = ModuleSchema(**m.dict())
    return [mm.dict() for mm in merged.values()]


def run_agent(urls: List[str], output_file: str | None = None, max_pages: int = 300):
    crawler = Crawler(max_pages=max_pages)
    logger.info("Crawling %d start URLs...", len(urls))
    crawled = crawler.crawl(urls)
    logger.info("Fetched %d pages with content.", len(crawled))

    all_modules = []

    for url, text in crawled.items():
        logger.info("Processing %s", url)
        chunks = Crawler.chunk_text(text, max_chars=3000)
        for i, chunk in enumerate(chunks):
            prompt = make_prompt(chunk)
            try:
                llm_out = call_llm(prompt)
            except Exception as e:
                logger.error("LLM call failed for chunk %d of %s: %s", i, url, e)
                continue
            try:
                mods = parse_json_from_llm(llm_out)
                all_modules.extend(mods)
            except Exception as e:
                logger.warning("Failed to parse LLM output for %s (chunk %d): %s", url, i, e)
                continue

    merged = merge_modules(all_modules)
    final = {"modules": merged}

    out_text = json.dumps(final, indent=2, ensure_ascii=False)
    if output_file:
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(out_text)
        logger.info("Wrote output to %s", output_file)
    else:
        print(out_text)


def main():
    parser = argparse.ArgumentParser(description="Module Extraction AI Agent")
    parser.add_argument("--urls", nargs+"+", required=True, help="One or more seed documentation URLs")
    parser.add_argument("--output", type=str, help="Optional output JSON file path")
    parser.add_argument("--max-pages", type=int, default=300, help="Maximum pages to crawl")
    args = parser.parse_args()
    run_agent(args.urls, args.output, max_pages=args.max_pages)


if __name__ == "__main__":
    main()
