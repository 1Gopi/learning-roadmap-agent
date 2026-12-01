#!/usr/bin/env python3
"""Learning Roadmap Agent.

Give it a skill (plus your current level and goal), or describe what you want
in your own words. It researches real, current resources on the web, then
builds a step-by-step roadmap where every task fits in about one hour. The
roadmap is saved as Markdown, PDF, Word (.docx) and JSON.

Two engines:
  * gemini (free tier): Google Gemini with Grounding with Google Search.
  * claude (paid): Claude with its web search and web fetch tools.

Accuracy rules built in:
  * Resource links may only come from pages the model actually found during the
    web search step. The script checks every link against that list and marks
    anything else as UNVERIFIED instead of silently keeping it.
  * Optional --check-links does a live HTTP check of every link from your
    machine and records the result.

Usage:
  export GEMINI_API_KEY=...           # set locally, never paste it in chat
  python roadmap_agent.py --ask "I use Excel daily and want to analyse sales data with Python, 6h a week"

  export ANTHROPIC_API_KEY=...
  python roadmap_agent.py --provider claude "Python for data analysis" \
      --level "I know basic Excel, no programming" \
      --goal "Analyse sales data with pandas at work" \
      --hours-per-week 6
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

RESEARCH_SYSTEM = """You are the research step of a learning-roadmap agent.
Your job is to find real, current, high-quality learning resources for the
skill the user wants to learn, using the web_search and web_fetch tools.

Rules:
- Only report a URL if it appeared in your search or fetch results in this
  conversation. Never write a URL from memory.
- Prefer official documentation, well-known free courses, reputable books
  (with publisher pages), practice platforms, and project ideas.
- Note whether each resource is free or paid when the page says so; if you
  can't tell, say "unknown".
- Note the date or version when relevant (frameworks change quickly).
- Cover the whole path from the user's current level to their goal:
  fundamentals, core skills, practice, projects, and assessment.

Finish with a plain-text research summary: the sub-skills the learner needs,
in a sensible order, and for each one the best resources you found, each as
"title | URL | type | free/paid/unknown | one-line why"."""

PLAN_SYSTEM = """You are the planning step of a learning-roadmap agent.
Turn the research notes into a detailed, step-by-step roadmap.

Rules:
- Break the skill into phases, and each phase into small tasks.
- EVERY task must be doable in about one focused hour (45-60 minutes).
  If something takes longer, split it into several tasks.
- Each task has a concrete objective, 2-5 short concrete steps, and a
  deliverable the learner can check (a note, an exercise solved, code run,
  a quiz passed, a mini project part done).
- Mix learning, practice and review. Add a review/checkpoint task at the end
  of every phase, and a capstone project split into 1-hour tasks.
- Resources: use ONLY URLs from the VERIFIED URL LIST below, copied exactly.
  If no verified resource fits a task, leave its resources empty rather than
  inventing one.
- Start from the learner's stated current level; skip what they already know.
- Put any assumption you made (e.g. about their background or tools) in
  "assumptions", and anything you're unsure about in "caveats"."""

ROADMAP_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "starting_level": {"type": "string"},
        "target_outcome": {"type": "string"},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "prerequisites": {"type": "array", "items": {"type": "string"}},
        "tools_needed": {"type": "array", "items": {"type": "string"}},
        "phases": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "goal": {"type": "string"},
                    "milestone": {"type": "string"},
                    "tasks": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "objective": {"type": "string"},
                                "steps": {"type": "array", "items": {"type": "string"}},
                                "deliverable": {"type": "string"},
                                "minutes": {"type": "integer"},
                                "resources": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "title": {"type": "string"},
                                            "url": {"type": "string"},
                                            "type": {"type": "string"},
                                            "cost": {"type": "string"},
                                        },
                                        "required": ["title", "url", "type", "cost"],
                                        "additionalProperties": False,
                                    },
                                },
                            },
                            "required": [
                                "title", "objective", "steps",
                                "deliverable", "minutes", "resources",
                            ],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["name", "goal", "milestone", "tasks"],
                "additionalProperties": False,
            },
        },
        "next_steps_after_roadmap": {"type": "array", "items": {"type": "string"}},
        "caveats": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "title", "summary", "starting_level", "target_outcome", "assumptions",
        "prerequisites", "tools_needed", "phases",
        "next_steps_after_roadmap", "caveats",
    ],
    "additionalProperties": False,
}


# ---------------------------------------------------------------------------
# Free-text intake
# ---------------------------------------------------------------------------

INTAKE_SYSTEM = """You read a learner's free-text request for a learning roadmap
and pull out the details. Use only what the learner actually wrote; do not
invent a background or goal for them.

- skill: the skill or topic to learn, short (e.g. "Python for data analysis").
  Empty string if they did not name one.
- current_level: what they already know, in their words. Empty if not stated.
- goal: what they want to be able to do at the end. Empty if not stated.
- hours_per_week: a number if they gave one (convert "an hour a day" to 7),
  otherwise 0.
- needs_clarification: true ONLY if you cannot tell what skill they want to
  learn. Missing level, goal or hours is fine: the roadmap will state its
  assumptions instead.
- question: if needs_clarification is true, one short friendly question that
  would let you continue; otherwise an empty string."""

INTAKE_SCHEMA = {
    "type": "object",
    "properties": {
        "skill": {"type": "string"},
        "current_level": {"type": "string"},
        "goal": {"type": "string"},
        "hours_per_week": {"type": "number"},
        "needs_clarification": {"type": "boolean"},
        "question": {"type": "string"},
    },
    "required": ["skill", "current_level", "goal", "hours_per_week",
                 "needs_clarification", "question"],
    "additionalProperties": False,
}


def _strip_additional_properties(schema):
    """Copy of a JSON schema without "additionalProperties".

    Used for Gemini, because I could not confirm in Google's docs that its
    response_json_schema accepts that keyword. The result is checked by
    _check_roadmap() instead.
    """
    if isinstance(schema, dict):
        return {k: _strip_additional_properties(v) for k, v in schema.items()
                if k != "additionalProperties"}
    if isinstance(schema, list):
        return [_strip_additional_properties(v) for v in schema]
    return schema


def _check_roadmap(roadmap: dict) -> dict:
    """Make sure the fields the renderers need exist, so a slightly-off reply
    from a model gives a clear error (or an empty list) instead of a crash."""
    if not isinstance(roadmap, dict) or not isinstance(roadmap.get("phases"), list):
        raise RuntimeError("The model returned a roadmap in an unexpected shape. Please try again.")
    for key in ["title", "summary", "starting_level", "target_outcome"]:
        roadmap.setdefault(key, "")
    for key in ["assumptions", "prerequisites", "tools_needed",
                "next_steps_after_roadmap", "caveats"]:
        roadmap.setdefault(key, [])
    for phase in roadmap["phases"]:
        for key in ["name", "goal", "milestone"]:
            phase.setdefault(key, "")
        phase.setdefault("tasks", [])
        for task in phase["tasks"]:
            for key in ["title", "objective", "deliverable"]:
                task.setdefault(key, "")
            task.setdefault("steps", [])
            task.setdefault("resources", [])
            try:
                task["minutes"] = int(task.get("minutes") or 60)
            except (TypeError, ValueError):
                task["minutes"] = 60
            for res in task["resources"]:
                for key in ["title", "url", "type", "cost"]:
                    res.setdefault(key, "")
    return roadmap


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def normalize_url(url: str) -> str:
    url = url.strip().rstrip(").,;")
    url = re.sub(r"#.*$", "", url)
    url = re.sub(r"^http://", "https://", url)
    url = re.sub(r"^https://www\.", "https://", url)
    return url.rstrip("/").lower()


def research_prompt(skill: str, level: str, goal: str) -> str:
    return (
        f"Skill to learn: {skill}\n"
        f"Learner's current level: {level or 'not stated - assume beginner and say so'}\n"
        f"Learner's goal: {goal or 'not stated - assume solid practical competence and say so'}\n\n"
        "Research the best resources and the sub-skills needed."
    )


def plan_prompt(skill, level, goal, hours, notes, verified) -> str:
    url_list = "\n".join(f"- {v}" for v in verified.values()) or "(none found)"
    return (
        f"Skill: {skill}\nCurrent level: {level or 'not stated'}\n"
        f"Goal: {goal or 'not stated'}\nTime available: {hours} hours per week\n\n"
        f"RESEARCH NOTES:\n{notes}\n\n"
        f"VERIFIED URL LIST (the only URLs you may use):\n{url_list}"
    )


# ---------------------------------------------------------------------------
# Provider: Claude (paid)
# ---------------------------------------------------------------------------

def _client(api_key: str | None = None):
    try:
        import anthropic
    except ImportError:
        sys.exit("Missing dependency: run  pip install -r requirements.txt")
    return anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()


def _stream(client, **params):
    """One streamed request with refusal fallback enabled. Returns the final message."""
    with client.beta.messages.stream(
        model=MODEL,
        betas=[FALLBACK_BETA],
        fallbacks="default",
        **params,
    ) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        details = getattr(msg, "stop_details", None)
        raise RuntimeError(f"Claude declined this request ({details}).")
    return msg


def collect_urls(content) -> dict[str, str]:
    """URLs that really appeared in web_search / web_fetch results.

    Returns {normalized_url: "original_url | page title"}.
    """
    found: dict[str, str] = {}

    def add(url, title=""):
        found[normalize_url(url)] = f"{url} | {title}" if title else url

    for block in content:
        btype = getattr(block, "type", "")
        if btype == "web_search_tool_result":
            results = block.content
            if isinstance(results, list):  # a list on success, an error object otherwise
                for r in results:
                    url = getattr(r, "url", None)
                    if url:
                        add(url, getattr(r, "title", ""))
        elif btype == "web_fetch_tool_result":
            res = block.content
            url = getattr(res, "url", None)
            if url:
                add(url)
        elif btype == "text":
            for c in getattr(block, "citations", None) or []:
                url = getattr(c, "url", None)
                if url:
                    add(url, getattr(c, "title", ""))
    return found


class ClaudeProvider:
    key = "claude"
    label = "Paid: Claude"
    env_key = "ANTHROPIC_API_KEY"
    model = MODEL
    search_note = ("Claude runs up to 12 web searches and 6 page fetches. Every link is checked "
                   "against the pages it really found.")

    def __init__(self, api_key: str | None = None):
        self.client = _client(api_key)

    def json_call(self, system: str, user: str, schema: dict, effort: str = "high") -> dict:
        msg = _stream(
            self.client,
            max_tokens=64000,
            system=system,
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": user}],
        )
        if msg.stop_reason == "max_tokens":
            raise RuntimeError("The answer was cut off (max_tokens). Try a narrower skill.")
        text = next(b.text for b in msg.content if getattr(b, "type", "") == "text")
        return json.loads(text)

    def research(self, skill: str, level: str, goal: str, log) -> tuple[str, dict[str, str], dict]:
        messages = [{"role": "user", "content": research_prompt(skill, level, goal)}]
        tools = [
            {"type": "web_search_20260209", "name": "web_search", "max_uses": 12},
            {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 6},
        ]
        verified: dict[str, str] = {}
        notes = ""
        for _ in range(6):  # resume paused server-tool turns a few times at most
            msg = _stream(
                self.client,
                max_tokens=32000,
                system=RESEARCH_SYSTEM,
                tools=tools,
                output_config={"effort": "high"},
                messages=messages,
            )
            verified.update(collect_urls(msg.content))
            notes += "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            log(f"Research turn done; {len(verified)} source pages found so far")
            if msg.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": msg.content})
        return notes, verified, {}


# ---------------------------------------------------------------------------
# Provider: Google Gemini (free tier)
# ---------------------------------------------------------------------------
# Checked against Google's docs on 2026-12-01: on the Gemini API free tier,
# gemini-2.5-flash is "Free of charge" and "Grounding with Google Search" is
# "Free of charge, up to 500 RPD" (shared with Flash-Lite). Newer Gemini 3.x
# Flash models list grounding as "Not available" on the free tier, which is why
# 2.5 Flash is the default. Override with the GEMINI_MODEL setting.
# Free-tier prompts may be used by Google to improve its products.

GEMINI_DEFAULT_MODEL = "gemini-2.5-flash"

GEMINI_RESEARCH_SYSTEM = RESEARCH_SYSTEM.replace(
    "using the web_search and web_fetch tools.", "using Google Search."
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401 - stop at the first hop
        return None


def resolve_redirect(url: str, timeout: float = 10.0) -> str | None:
    """Gemini's grounding sources come back as Google redirect links
    (vertexaisearch.cloud.google.com/grounding-api-redirect/...). Read the
    first redirect's Location header to get the real page URL without loading
    the page itself. Returns None if it can't be resolved."""
    if "grounding-api-redirect" not in url:
        return url
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": "roadmap-agent/1.0"})
    try:
        with opener.open(req, timeout=timeout):
            return None  # no redirect at all
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            return e.headers.get("Location")
        return None
    except Exception:  # noqa: BLE001 - network problems just mean "unresolved"
        return None


class GeminiProvider:
    key = "gemini"
    label = "Free: Google Gemini"
    env_key = "GEMINI_API_KEY"
    search_note = ("Gemini makes one Google Search-grounded call. It usually finds fewer sources "
                   "than Claude, so more links may end up UNVERIFIED. Free tier: about 500 grounded "
                   "requests a day, and Google may use free-tier prompts to improve its products.")

    def __init__(self, api_key: str | None = None, model: str | None = None):
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            sys.exit("Missing dependency: run  pip install -r requirements.txt")
        self.types = types
        self.model = model or os.environ.get("GEMINI_MODEL") or GEMINI_DEFAULT_MODEL
        key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        self.client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=600_000))

    def _generate(self, user: str, config):
        from google.genai import errors
        try:
            resp = self.client.models.generate_content(model=self.model, contents=user, config=config)
        except errors.APIError as e:
            if e.code == 429:
                raise RuntimeError(
                    "Gemini's free-tier limit was reached (HTTP 429). Wait a minute, or until the "
                    "daily quota resets (midnight Pacific time), or switch to the paid option."
                ) from e
            raise
        if not resp.candidates:
            raise RuntimeError("Gemini returned no answer (it may have blocked the request). Try rephrasing.")
        return resp

    def json_call(self, system: str, user: str, schema: dict, effort: str = "high") -> dict:
        t = self.types
        resp = self._generate(user, t.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=_strip_additional_properties(schema),
        ))
        reason = str(resp.candidates[0].finish_reason or "")
        if "MAX_TOKENS" in reason:
            raise RuntimeError("The answer was cut off (max tokens). Try a narrower skill.")
        try:
            return json.loads(resp.text or "")
        except json.JSONDecodeError as e:
            raise RuntimeError("Gemini returned something that isn't valid JSON. Please try again.") from e

    def research(self, skill: str, level: str, goal: str, log) -> tuple[str, dict[str, str], dict]:
        from concurrent.futures import ThreadPoolExecutor
        t = self.types
        resp = self._generate(research_prompt(skill, level, goal), t.GenerateContentConfig(
            system_instruction=GEMINI_RESEARCH_SYSTEM,
            tools=[t.Tool(google_search=t.GoogleSearch())],
        ))
        notes = resp.text or ""
        gm = resp.candidates[0].grounding_metadata
        chunks = [c.web for c in (getattr(gm, "grounding_chunks", None) or []) if getattr(c, "web", None)]
        log(f"Google Search returned {len(chunks)} source pages; resolving their real addresses")
        with ThreadPoolExecutor(max_workers=8) as pool:
            real = list(pool.map(lambda w: resolve_redirect(w.uri or ""), chunks))
        verified: dict[str, str] = {}
        for web, url in zip(chunks, real):
            if url:
                verified[normalize_url(url)] = f"{url} | {web.title}" if web.title else url
        unresolved = sum(1 for u in real if not u)
        if unresolved:
            log(f"{unresolved} source address(es) could not be resolved and were left out")
        extras = {}
        entry = getattr(gm, "search_entry_point", None)
        if entry and entry.rendered_content:
            # Google's terms ask apps to show these "Search Suggestions" with grounded results.
            extras["search_suggestions_html"] = entry.rendered_content
        return notes, verified, extras


PROVIDERS = {"gemini": GeminiProvider, "claude": ClaudeProvider}


# ---------------------------------------------------------------------------
# The pipeline (used by both the CLI and the web app)
# ---------------------------------------------------------------------------

def interpret_request(provider, text: str) -> dict:
    """Turn a free-text request ("I'm a teacher and want to learn...") into fields."""
    out = provider.json_call(INTAKE_SYSTEM, text, INTAKE_SCHEMA, effort="low")
    for key in ["skill", "current_level", "goal", "question"]:
        out[key] = str(out.get(key) or "").strip()
    try:
        out["hours_per_week"] = float(out.get("hours_per_week") or 0)
    except (TypeError, ValueError):
        out["hours_per_week"] = 0.0
    out["needs_clarification"] = bool(out.get("needs_clarification")) or not out["skill"]
    return out


def plan(provider, skill, level, goal, hours, notes, verified) -> dict:
    roadmap = provider.json_call(PLAN_SYSTEM, plan_prompt(skill, level, goal, hours, notes, verified),
                                 ROADMAP_SCHEMA)
    return _check_roadmap(roadmap)


def build_roadmap(provider, skill, level, goal, hours, check_links, log) -> tuple[dict, dict]:
    """Research -> plan -> verify. Returns (roadmap, extras)."""
    log("Searching the web for resources")
    notes, verified, extras = provider.research(skill, level, goal, log)
    if not verified:
        log("Warning: no sources were found, so every link will be marked UNVERIFIED")
    log("Building the 1-hour tasks")
    roadmap = plan(provider, skill, level, goal, hours, notes, verified)
    log("Checking links")
    roadmap = verify(roadmap, verified, check_links, log)
    roadmap["_sources_found"] = sorted(verified.values())
    roadmap["_engine"] = {"provider": provider.key, "model": provider.model}
    return roadmap, extras


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

def check_link(url: str, timeout: float = 10.0) -> str:
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "roadmap-agent/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return f"OK {r.status}"
    except urllib.error.HTTPError as e:
        # Many sites block scripts (403/429) but work in a browser.
        return f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001 - report any network failure as text
        return f"failed ({type(e).__name__})"


def verify(roadmap: dict, verified: dict[str, str], live_check: bool, log) -> dict:
    stats = {"resources": 0, "unverified": 0, "dead": 0}
    cache: dict[str, str] = {}
    for phase in roadmap["phases"]:
        for task in phase["tasks"]:
            for res in task["resources"]:
                stats["resources"] += 1
                res["verified"] = normalize_url(res["url"]) in verified
                if not res["verified"]:
                    stats["unverified"] += 1
                if live_check:
                    if res["url"] not in cache:
                        cache[res["url"]] = check_link(res["url"])
                    res["link_check"] = cache[res["url"]]
                    if not cache[res["url"]].startswith("OK"):
                        stats["dead"] += 1
    if live_check:
        log(f"  checked {len(cache)} unique links live")
    roadmap["_verification"] = stats
    return roadmap


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def _all_tasks(roadmap):
    n = 0
    for p in roadmap["phases"]:
        for t in p["tasks"]:
            n += 1
            yield n, p, t


def render_markdown(roadmap: dict, meta: dict) -> str:
    tasks = list(_all_tasks(roadmap))
    total_hours = sum(t["minutes"] for _, _, t in tasks) / 60
    weeks = total_hours / meta["hours"] if meta["hours"] else 0
    v = roadmap["_verification"]
    out = [f"# {roadmap['title']}", ""]
    out += [
        f"*Generated {meta['date']} by the Learning Roadmap Agent ({meta.get('model', MODEL)}).*", "",
        f"**Starting point:** {roadmap['starting_level']}  ",
        f"**Target:** {roadmap['target_outcome']}  ",
        f"**Size:** {len(tasks)} tasks, about {total_hours:.0f} hours; "
        f"about {weeks:.1f} weeks at {meta['hours']} h/week", "",
        roadmap["summary"], "",
        "## How to read this roadmap", "",
        "- Each task is one focused hour. Tick the box when its deliverable is done.",
        "- Links marked **UNVERIFIED** did not appear in the agent's web search results. "
        "Check them yourself before relying on them.",
        f"- Resource check: {v['resources']} links, {v['unverified']} unverified"
        + (f", {v['dead']} failed the live link check" if "dead" in v and meta["live"] else "")
        + ".",
        "- Prices, course availability and versions change. Re-check paid items before buying.",
        "",
    ]
    for title, key in [("Assumptions", "assumptions"), ("Prerequisites", "prerequisites"),
                       ("Tools you'll need", "tools_needed")]:
        if roadmap[key]:
            out += [f"## {title}", ""] + [f"- {x}" for x in roadmap[key]] + [""]
    out += ["## Roadmap", ""]
    current = None
    for n, phase, t in tasks:
        if phase is not current:
            current = phase
            out += [f"### {phase['name']}", "", f"**Goal:** {phase['goal']}  ",
                    f"**Milestone:** {phase['milestone']}", ""]
        out += [f"#### Task {n}: {t['title']} ({t['minutes']} min)", "", "- [ ] Done", "",
                f"**Objective:** {t['objective']}", ""]
        out += [f"{i}. {s}" for i, s in enumerate(t["steps"], 1)] + [""]
        out += [f"**Deliverable:** {t['deliverable']}", ""]
        if t["resources"]:
            out += ["**Resources:**", ""]
            for r in t["resources"]:
                flag = "" if r.get("verified") else " **UNVERIFIED**"
                chk = f" (link check: {r['link_check']})" if "link_check" in r else ""
                out.append(f"- [{r['title']}]({r['url']}) - {r['type']}, {r['cost']}{flag}{chk}")
            out.append("")
    for title, key in [("After this roadmap", "next_steps_after_roadmap"), ("Caveats", "caveats")]:
        if roadmap[key]:
            out += [f"## {title}", ""] + [f"- {x}" for x in roadmap[key]] + [""]
    out += ["## Progress tracker", "", "| # | Task | Phase | Done |", "|---|---|---|---|"]
    out += [f"| {n} | {t['title']} | {p['name']} | [ ] |" for n, p, t in tasks]
    return "\n".join(out) + "\n"


def render_pdf(roadmap: dict, meta: dict, path: Path) -> None:
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (KeepTogether, ListFlowable, Paragraph,
                                    SimpleDocTemplate, Spacer, Table, TableStyle)

    font, bold = "Helvetica", "Helvetica-Bold"
    for cand in [os.environ.get("ROADMAP_FONT", ""),
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                 "/Library/Fonts/Arial Unicode.ttf",
                 "C:/Windows/Fonts/arial.ttf"]:
        if cand and Path(cand).exists():
            pdfmetrics.registerFont(TTFont("Body", cand))
            font = bold = "Body"
            break

    ss = getSampleStyleSheet()
    st = {k: ParagraphStyle(k, parent=ss[p], fontName=f, **kw) for k, p, f, kw in [
        ("h1", "Title", bold, {}),
        ("h2", "Heading2", bold, {"textColor": colors.HexColor("#1f4e79")}),
        ("h3", "Heading3", bold, {}),
        ("body", "BodyText", font, {"fontSize": 9.5, "leading": 13}),
        ("small", "BodyText", font, {"fontSize": 8, "leading": 10, "textColor": colors.grey}),
    ]}
    P = lambda txt, s="body": Paragraph(escape(str(txt)), st[s])  # noqa: E731

    def bullets(items):
        return ListFlowable([P(i) for i in items], bulletType="bullet", leftIndent=12)

    tasks = list(_all_tasks(roadmap))
    total_hours = sum(t["minutes"] for _, _, t in tasks) / 60
    v = roadmap["_verification"]
    story = [P(roadmap["title"], "h1"),
             P(f"Generated {meta['date']} by the Learning Roadmap Agent ({meta.get('model', MODEL)})", "small"),
             Spacer(1, 4 * mm),
             P(f"Starting point: {roadmap['starting_level']}"),
             P(f"Target: {roadmap['target_outcome']}"),
             P(f"{len(tasks)} one-hour tasks, about {total_hours:.0f} hours "
               f"(about {total_hours / max(meta['hours'], 1):.1f} weeks at {meta['hours']} h/week)"),
             Spacer(1, 3 * mm), P(roadmap["summary"]), Spacer(1, 3 * mm),
             P(f"Resource check: {v['resources']} links, {v['unverified']} not found in the "
               "agent's search results (marked UNVERIFIED). Prices and availability change; "
               "re-check before paying for anything.", "small")]
    for title, key in [("Assumptions", "assumptions"), ("Prerequisites", "prerequisites"),
                       ("Tools you'll need", "tools_needed")]:
        if roadmap[key]:
            story += [P(title, "h2"), bullets(roadmap[key])]

    current = None
    for n, phase, t in tasks:
        if phase is not current:
            current = phase
            story += [P(phase["name"], "h2"), P(f"Goal: {phase['goal']}"),
                      P(f"Milestone: {phase['milestone']}")]
        block = [P(f"[  ]  Task {n}: {t['title']}  ({t['minutes']} min)", "h3"),
                 P(f"Objective: {t['objective']}"),
                 ListFlowable([P(s) for s in t["steps"]], bulletType="1", leftIndent=14),
                 P(f"Deliverable: {t['deliverable']}")]
        for r in t["resources"]:
            flag = "" if r.get("verified") else "  [UNVERIFIED]"
            chk = f"  (link check: {r['link_check']})" if "link_check" in r else ""
            block.append(Paragraph(
                f"&bull; <link href='{escape(r['url'], {chr(39): '&#39;'})}' color='blue'>"
                f"{escape(r['title'])}</link> - {escape(r['type'])}, {escape(r['cost'])}"
                f"{escape(flag + chk)}<br/><font size=7 color='grey'>{escape(r['url'])}</font>",
                st["body"]))
        story.append(KeepTogether(block))
        story.append(Spacer(1, 2 * mm))

    for title, key in [("After this roadmap", "next_steps_after_roadmap"), ("Caveats", "caveats")]:
        if roadmap[key]:
            story += [P(title, "h2"), bullets(roadmap[key])]

    story.append(P("Progress tracker", "h2"))
    rows = [["#", "Task", "Phase", "Done"]] + [
        [str(n), P(t["title"]), P(p["name"]), "[  ]"] for n, p, t in tasks]
    table = Table(rows, colWidths=[10 * mm, 95 * mm, 55 * mm, 15 * mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dde6f0")),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(table)

    SimpleDocTemplate(str(path), pagesize=A4, title=roadmap["title"],
                      leftMargin=16 * mm, rightMargin=16 * mm,
                      topMargin=16 * mm, bottomMargin=16 * mm).build(story)


def render_docx(roadmap: dict, meta: dict, path: Path) -> None:
    from docx import Document
    from docx.enum.text import WD_COLOR_INDEX
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    def add_link(paragraph, url, text):
        r_id = paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
        link = OxmlElement("w:hyperlink")
        link.set(qn("r:id"), r_id)
        run = OxmlElement("w:r")
        props = OxmlElement("w:rPr")
        color = OxmlElement("w:color")
        color.set(qn("w:val"), "0563C1")
        underline = OxmlElement("w:u")
        underline.set(qn("w:val"), "single")
        props.extend([color, underline])
        run.append(props)
        t = OxmlElement("w:t")
        t.text = text
        run.append(t)
        link.append(run)
        paragraph._p.append(link)

    def bullets(items, style="List Bullet"):
        for i in items:
            doc.add_paragraph(str(i), style=style)

    tasks = list(_all_tasks(roadmap))
    total_hours = sum(t["minutes"] for _, _, t in tasks) / 60
    v = roadmap["_verification"]
    doc = Document()
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.add_heading(roadmap["title"], level=0)
    note = doc.add_paragraph(f"Generated {meta['date']} by the Learning Roadmap Agent ({meta.get('model', MODEL)})")
    note.runs[0].font.color.rgb = RGBColor(0x80, 0x80, 0x80)
    for label, val in [("Starting point", roadmap["starting_level"]),
                       ("Target", roadmap["target_outcome"]),
                       ("Size", f"{len(tasks)} one-hour tasks, about {total_hours:.0f} hours "
                                f"(about {total_hours / max(meta['hours'], 1):.1f} weeks at "
                                f"{meta['hours']} h/week)")]:
        para = doc.add_paragraph()
        para.add_run(f"{label}: ").bold = True
        para.add_run(str(val))
    doc.add_paragraph(roadmap["summary"])
    doc.add_paragraph(
        f"Resource check: {v['resources']} links, {v['unverified']} not found in the agent's "
        "search results (marked UNVERIFIED). Prices and availability change; re-check before "
        "paying for anything.").runs[0].italic = True
    for title, key in [("Assumptions", "assumptions"), ("Prerequisites", "prerequisites"),
                       ("Tools you'll need", "tools_needed")]:
        if roadmap[key]:
            doc.add_heading(title, level=1)
            bullets(roadmap[key])

    current = None
    for n, phase, t in tasks:
        if phase is not current:
            current = phase
            doc.add_heading(phase["name"], level=1)
            for label, val in [("Goal", phase["goal"]), ("Milestone", phase["milestone"])]:
                para = doc.add_paragraph()
                para.add_run(f"{label}: ").bold = True
                para.add_run(val)
        doc.add_heading(f"\u2610  Task {n}: {t['title']} ({t['minutes']} min)", level=2)
        para = doc.add_paragraph()
        para.add_run("Objective: ").bold = True
        para.add_run(t["objective"])
        bullets(t["steps"], "List Number")
        para = doc.add_paragraph()
        para.add_run("Deliverable: ").bold = True
        para.add_run(t["deliverable"])
        if t["resources"]:
            doc.add_paragraph().add_run("Resources:").bold = True
            for r in t["resources"]:
                para = doc.add_paragraph(style="List Bullet")
                add_link(para, r["url"], r["title"])
                para.add_run(f" - {r['type']}, {r['cost']}")
                if not r.get("verified"):
                    flag = para.add_run("  UNVERIFIED")
                    flag.bold = True
                    flag.font.highlight_color = WD_COLOR_INDEX.YELLOW
                if "link_check" in r:
                    para.add_run(f"  (link check: {r['link_check']})")

    for title, key in [("After this roadmap", "next_steps_after_roadmap"), ("Caveats", "caveats")]:
        if roadmap[key]:
            doc.add_heading(title, level=1)
            bullets(roadmap[key])

    doc.add_heading("Progress tracker", level=1)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, ["#", "Task", "Phase", "Done"]):
        cell.text = text
    for n, p, t in tasks:
        row = table.add_row().cells
        row[0].text, row[1].text, row[2].text, row[3].text = str(n), t["title"], p["name"], "\u2610"
    doc.save(str(path))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "roadmap"


def save_outputs(roadmap: dict, meta: dict, out_dir: Path, skill: str, formats: set[str]) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / f"{slugify(skill)}-roadmap"
    written = []
    if "json" in formats:
        p = base.with_suffix(".json")
        p.write_text(json.dumps(roadmap, indent=2, ensure_ascii=False), encoding="utf-8")
        written.append(p)
    if "md" in formats:
        p = base.with_suffix(".md")
        p.write_text(render_markdown(roadmap, meta), encoding="utf-8")
        written.append(p)
    if "pdf" in formats:
        p = base.with_suffix(".pdf")
        render_pdf(roadmap, meta, p)
        written.append(p)
    if "docx" in formats:
        p = base.with_suffix(".docx")
        render_docx(roadmap, meta, p)
        written.append(p)
    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build a 1-hour-task learning roadmap for any skill.")
    ap.add_argument("skill", nargs="?", default="",
                    help='What to learn or upgrade, e.g. "Kubernetes" or "public speaking"')
    ap.add_argument("--ask", help='Describe it in your own words instead, e.g. '
                    '"I teach maths and want to learn Python for data analysis, 5 hours a week"')
    ap.add_argument("--provider", choices=sorted(PROVIDERS), default="gemini",
                    help="gemini = free tier (GEMINI_API_KEY), claude = paid (ANTHROPIC_API_KEY)")
    ap.add_argument("--level", default="", help="Your current level / background")
    ap.add_argument("--goal", default="", help="What you want to be able to do at the end")
    ap.add_argument("--hours-per-week", type=float, default=0, help="Time you can spend per week (default 5)")
    ap.add_argument("--out", default="roadmaps", help="Output folder (default: ./roadmaps)")
    ap.add_argument("--formats", default="md,pdf,docx,json", help="Any of md,pdf,docx,json")
    ap.add_argument("--check-links", action="store_true", help="Also test every link live")
    ap.add_argument("--from-json", help="Re-render an existing roadmap JSON without calling any API")
    args = ap.parse_args(argv)
    log = lambda m: print(m, file=sys.stderr)  # noqa: E731
    formats = {f.strip() for f in args.formats.split(",") if f.strip()}
    skill, level, goal, hours = args.skill, args.level, args.goal, args.hours_per_week

    if args.from_json:
        roadmap = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        model = roadmap.get("_engine", {}).get("model", MODEL)
        skill = skill or roadmap.get("title", "roadmap")
    else:
        if not (skill or args.ask):
            ap.error("give a skill, or describe what you want with --ask")
        provider = PROVIDERS[args.provider]()
        if args.ask:
            req = interpret_request(provider, args.ask)
            if req["needs_clarification"]:
                log(f"Need a bit more detail: {req['question'] or 'what skill do you want to learn?'}")
                return 2
            skill = skill or req["skill"]
            level = level or req["current_level"]
            goal = goal or req["goal"]
            hours = hours or req["hours_per_week"]
        hours = hours or 5
        log(f"Using {provider.label} ({provider.model})")
        roadmap, _ = build_roadmap(provider, skill, level, goal, hours, args.check_links, log)
        model = provider.model

    meta = {"date": dt.date.today().isoformat(), "hours": hours or 5,
            "live": args.check_links, "model": model}
    for p in save_outputs(roadmap, meta, Path(args.out), skill, formats):
        print(p)
    v = roadmap.get("_verification", {})
    if v.get("unverified"):
        log(f"Heads up: {v['unverified']} resource link(s) are marked UNVERIFIED in the file.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
