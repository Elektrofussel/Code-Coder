"""
model_capabilities.py
=======================

This module can be executed as a standalone script to fetch up‑to‑date
information about the latest large language models from a handful of
major providers.  The goal is to automate the retrieval of model names,
basic characteristics (such as context windows, categories and a short
description) and write that information to a JSON file.  It is
designed to run on Debian 12/13 with Python 3.10+, but it should work
on any platform with the `requests` and `beautifulsoup4` libraries
installed.

Providers covered
-----------------

The script currently supports the following providers:

* **MiniMax** – Text models available through their Coding Plan and
  Anthropic/OpenAI compatible endpoints.  Information is scraped from
  the MiniMax API documentation.
* **Anthropic (Claude)** – Current Claude models (Opus, Sonnet and
  Haiku) and their context windows are extracted from Anthropic’s
  official documentation.
* **OpenAI** – A list of models grouped by category (frontier,
  coding, realtime & audio, etc.) is parsed from the OpenAI API
  documentation.  Only the name and short description for each model
  are captured.
* **Z.AI** – Zhipu’s GLM family of models (GLM‑5, GLM‑4.x and their
  derivatives) are extracted from the pricing section of the Z.AI
  developer documentation.  Context windows are not provided, so
  only names and categories are included.
* **Gemini (Google)** – Google’s Gemini models (Gemini 3 and
  Gemini 2.5 families, audio models, generative media models and
  specialised task models) are parsed from the publicly accessible
  Gemini API documentation.

If new providers are added in the future, create a new helper
function following the pattern below and register it in the
``PROVIDERS`` dictionary.

Implementation notes
--------------------

* Each provider has a dedicated ``fetch_*`` function.  These functions
  download the relevant documentation page using `requests` and
  parse the HTML with BeautifulSoup.  If a provider blocks direct
  programmatic access (returning a 403 or similar), the function
  raises an exception with a helpful error message to alert the user.
* All network requests use a conservative user agent to avoid simple
  bot filters.  If additional headers are required (e.g. to specify
  a particular language), they can be added to ``REQUEST_HEADERS``.
* The resulting JSON document is written to ``ai_models.json`` in
  the current working directory.  Feel free to change the filename
  via the ``OUTPUT_FILE`` constant.
* This script is designed to be idempotent – running it multiple
  times will simply overwrite the output file with the latest data.

Example usage::

    python scripts/model_capabilities.py

The script will print a summary of the collected model counts and the
location of the saved JSON file when finished.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional

import requests
from bs4 import BeautifulSoup


# Default HTTP headers for all requests.  The User‑Agent is set to mimic
# a modern browser.  Additional headers (e.g. Accept‑Language) may be
# specified on a per‑request basis in the individual fetch functions.
REQUEST_HEADERS: Dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def fetch_minimax() -> List[Dict[str, str]]:
    """Fetch MiniMax text model information.

    MiniMax publishes a documentation page for their Anthropic‑compatible
    API that includes a small table of supported text models along with
    their context windows and a short description.  Because the
    MiniMax platform may block requests from unknown clients, this
    function raises an exception if it cannot fetch the page.

    Returns
    -------
    list of dict
        A list of dictionaries, each with keys ``name``, ``context``
        and ``description``.
    """
    url = "https://platform.minimax.io/docs/api-reference/text-anthropic-api"
    headers = REQUEST_HEADERS.copy()
    # Request content in English where possible
    headers["Accept-Language"] = "en-US,en;q=0.9"
    resp = requests.get(url, headers=headers, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(
            f"Failed to fetch MiniMax documentation ({resp.status_code}). "
            f"If the site requires authentication or blocks bots, "
            f"please consult the docs manually."
        )
    soup = BeautifulSoup(resp.text, "html.parser")
    # Find the heading for "Supported Models" under the Anthropic section
    models: List[Dict[str, str]] = []
    # The table is the first table after an h2 or h3 that contains the
    # phrase "Supported Models"
    heading = soup.find(lambda tag: tag.name in {"h2", "h3"} and "Supported Models" in tag.get_text())
    if not heading:
        return models
    table = heading.find_next("table")
    if not table:
        return models
    # Parse rows
    rows = table.find_all("tr")
    for row in rows[1:]:  # skip header
        cols = [c.get_text(strip=True) for c in row.find_all(["th", "td"])]
        if not cols or len(cols) < 3:
            continue
        name = cols[0]
        context = cols[1]
        desc = cols[2]
        models.append({
            "name": name,
            "context_window": context,
            "description": desc,
        })
    return models


def fetch_anthropic() -> List[Dict[str, str]]:
    """Fetch Anthropic Claude model information.

    The Claude API documentation contains a comparison table of the
    latest models (Opus, Sonnet, Haiku) with their context windows,
    maximum output lengths and a brief description.  This function
    parses that table.  If the page cannot be fetched, an exception
    is raised.

    Returns
    -------
    list of dict
        A list of dictionaries with keys ``name``, ``context``,
        ``max_output`` and ``description``.
    """
    url = "https://platform.claude.com/docs/en/about-claude/models/overview"
    headers = REQUEST_HEADERS.copy()
    headers["Accept-Language"] = "en-US,en;q=0.9"
    resp = requests.get(url, headers=headers, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(
            f"Failed to fetch Anthropic documentation ({resp.status_code}). "
            f"Check if the site requires login or has rate limits."
        )
    soup = BeautifulSoup(resp.text, "html.parser")
    models: List[Dict[str, str]] = []
    # Locate the section labelled "Latest models comparison"
    heading = soup.find(lambda tag: tag.name in {"h2", "h3"} and "Latest models comparison" in tag.get_text())
    if not heading:
        return models
    table = heading.find_next("table")
    if not table:
        return models
    rows = table.find_all("tr")
    # Expect columns: Feature, Opus, Sonnet, Haiku
    # The first row of the table lists field names; the second row lists values.
    # We'll transpose the table to build per‑model dicts.
    headers_row = [c.get_text(strip=True) for c in rows[0].find_all(["th", "td"])]
    # column names for models start at index 1
    model_names = headers_row[1:]
    # prepare dict for each model
    for name in model_names:
        models.append({"name": name})
    # iterate through subsequent rows to extract fields
    for row in rows[1:]:
        cols = [c.get_text(strip=True) for c in row.find_all(["th", "td"])]
        if not cols:
            continue
        field = cols[0].lower().replace(" ", "_")
        for idx, value in enumerate(cols[1:]):
            models[idx][field] = value
    return models


def fetch_openai() -> List[Dict[str, str]]:
    """Fetch OpenAI model information from the public models page.

    OpenAI groups their models by category (Frontier, Image, Video,
    Coding, etc.) on the API documentation site.  Each model entry is
    presented as a link with a short description.  This function
    extracts the model name, category and description for each listed
    model.

    Returns
    -------
    list of dict
        A list of dictionaries with keys ``name``, ``category`` and
        ``description``.
    """
    url = "https://developers.openai.com/api/docs/models/all"
    headers = REQUEST_HEADERS.copy()
    headers["Accept-Language"] = "en-US,en;q=0.9"
    resp = requests.get(url, headers=headers, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(
            f"Failed to fetch OpenAI documentation ({resp.status_code}). "
            f"The page may have moved or may require authentication."
        )
    soup = BeautifulSoup(resp.text, "html.parser")
    models: List[Dict[str, str]] = []
    # The categories are h2 tags whose text ends with "models"
    for h2 in soup.find_all("h2"):
        category = h2.get_text(strip=True)
        # categories such as "Frontier models", "Coding", etc.
        if not re.search(r"models$", category.lower()):
            continue
        # The list of models follows in anchor tags until the next h2
        next_sibling = h2.find_next_sibling()
        while next_sibling and next_sibling.name != "h2":
            # Look for links with a description (the anchor contains the model name and description)
            if next_sibling.name == "p":
                # Some paragraphs may contain multiple anchors; handle each
                for link in next_sibling.find_all("a"):
                    text = link.get_text(separator=" ", strip=True)
                    # Split the anchor text into name and description on the first space
                    parts = text.split(" ", 1)
                    if len(parts) == 2:
                        name, desc = parts
                        models.append({
                            "name": name,
                            "category": category.replace(" models", "").strip(),
                            "description": desc,
                        })
            next_sibling = next_sibling.find_next_sibling()
    return models


def fetch_zai() -> List[Dict[str, str]]:
    """Fetch Z.AI (Zhipu) model information.

    Z.AI lists its models and pricing on the "Pricing" page of the
    developer documentation.  The page includes tables for text models
    and vision models.  This function scrapes the tables and returns
    model names along with their category.  Context windows and
    detailed descriptions are not available on this page, so they are
    omitted.

    Returns
    -------
    list of dict
        A list of dictionaries with keys ``name`` and ``category``.
    """
    url = "https://docs.z.ai/guides/overview/pricing"
    headers = REQUEST_HEADERS.copy()
    headers["Accept-Language"] = "en-US,en;q=0.9"
    resp = requests.get(url, headers=headers, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(
            f"Failed to fetch Z.AI documentation ({resp.status_code}). "
            f"The site may block automated requests."
        )
    soup = BeautifulSoup(resp.text, "html.parser")
    models: List[Dict[str, str]] = []
    # The pricing tables are preceded by h3 headings like "Text Models",
    # "Vision Models", etc.
    for heading in soup.find_all(["h2", "h3"]):
        category = heading.get_text(strip=True)
        # Look for a table immediately following the heading
        table = heading.find_next("table")
        if not table:
            continue
        # Extract the first column of each row as the model name
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        # Skip the header row
        for row in rows[1:]:
            cols = [c.get_text(strip=True) for c in row.find_all(["th", "td"])]
            if not cols:
                continue
            name = cols[0]
            models.append({
                "name": name,
                "category": category,
            })
    return models


def fetch_gemini() -> List[Dict[str, str]]:
    """Fetch Gemini model information.

    Google’s Gemini API documentation contains a hierarchical list of
    available models divided into sections such as "Gemini 3",
    "Gemini 2.5 Flash", "Gemini 2.5 Pro", "Audio models", etc.  Each
    model entry is rendered as a link followed by a short description
    that summarises its key capabilities.  This function fetches the
    models page (in English by default) and extracts the model name,
    section and description.

    Returns
    -------
    list of dict
        A list of dictionaries with keys ``name``, ``section`` and
        ``description``.
    """
    url = "https://ai.google.dev/gemini-api/docs/models?hl=en"
    headers = REQUEST_HEADERS.copy()
    headers["Accept-Language"] = "en-US,en;q=0.9"
    resp = requests.get(url, headers=headers, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(
            f"Failed to fetch Gemini documentation ({resp.status_code}). "
            f"Google may require authentication or block automated requests."
        )
    soup = BeautifulSoup(resp.text, "html.parser")
    models: List[Dict[str, str]] = []
    # Sections are h2 tags under the top heading "Models"
    # Each section heading is followed by anchor tags for each model
    current_section: Optional[str] = None
    for elem in soup.find_all(["h2", "h3", "a"]):
        if elem.name in {"h2", "h3"}:
            # The top heading "Models" appears first; skip it
            section_title = elem.get_text(strip=True)
            # Ignore the warning and version note headings
            if not section_title or section_title.lower().startswith("models"):
                continue
            current_section = section_title
            continue
        if elem.name == "a" and current_section:
            text = elem.get_text(separator=" ", strip=True)
            # Each anchor’s text includes the model name and description
            # separated by a non‑breaking space or ordinary space
            parts = text.split(" ", 1)
            if len(parts) == 2:
                name, desc = parts
                models.append({
                    "name": name,
                    "section": current_section,
                    "description": desc,
                })
    return models


# A mapping from provider name to the corresponding fetch function.
PROVIDERS = {
    "minimax": fetch_minimax,
    "anthropic": fetch_anthropic,
    "openai": fetch_openai,
    "zai": fetch_zai,
    "gemini": fetch_gemini,
}


def main() -> None:
    """Entrypoint for the script.

    Iterates over all providers and collects their models.  Writes the
    aggregated data to ``OUTPUT_FILE`` and prints a brief summary to
    stdout.
    """
    output_file = os.environ.get("OUTPUT_FILE", "ai_models.json")
    all_data: Dict[str, List[Dict[str, str]]] = {}
    for provider, func in PROVIDERS.items():
        try:
            models = func()
        except Exception as exc:
            print(f"Error fetching {provider}: {exc}", file=sys.stderr)
            models = []
        all_data[provider] = models
        print(f"Collected {len(models)} models from {provider}")
    # Write JSON
    with open(output_file, "w", encoding="utf-8") as fh:
        json.dump(all_data, fh, indent=2, ensure_ascii=False)
    print(f"Model data written to {output_file}")


if __name__ == "__main__":
    main()
