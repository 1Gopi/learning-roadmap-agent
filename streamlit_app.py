"""Chat-style web app for the Learning Roadmap Agent (Streamlit).

Run locally:   streamlit run streamlit_app.py
Secrets (in .streamlit/secrets.toml locally, or the host's Secrets settings):
    GEMINI_API_KEY = "..."          # free option (Google AI Studio key)
    OPENROUTER_API_KEY = "sk-or-..."  # free open models (optional)
    ANTHROPIC_API_KEY = "sk-ant-..."  # paid option, optional
    APP_PASSWORD = "something-you-share-with-friends"   # strongly recommended
    GEMINI_MODEL = "gemini-3.8-flash"                    # optional: model that writes the plan
    GEMINI_SEARCH_MODEL = "gemini-2.5-flash"             # optional: model that does Google Search
At least one of the API keys is needed. The app only offers the engines
whose key is set.
"""

from __future__ import annotations

import datetime as dt
import hmac
import os
import tempfile
from pathlib import Path

import streamlit as st

import roadmap_agent as ra

st.set_page_config(page_title="Learning Roadmap Agent", page_icon="🗺️", layout="centered")

st.markdown(
    """
<style>
.hero {
  padding: 1.6rem 1.6rem 1.3rem; border-radius: 18px; margin-bottom: 1.2rem;
  background: linear-gradient(135deg, #4f46e5 0%, #7c3aed 55%, #db2777 100%);
  color: #ffffff;
}
.hero h1 { color: #ffffff; font-size: 2rem; margin: 0 0 .35rem; padding: 0; }
.hero p { color: rgba(255,255,255,.9); margin: 0; font-size: 1.02rem; line-height: 1.5; }
.hero .chips { margin-top: .9rem; display: flex; flex-wrap: wrap; gap: .4rem; }
.hero .chip {
  background: rgba(255,255,255,.16); border: 1px solid rgba(255,255,255,.28);
  border-radius: 999px; padding: .15rem .65rem; font-size: .82rem; color: #fff;
}
.understood { font-size: .92rem; opacity: .85; }
</style>
""",
    unsafe_allow_html=True,
)


def secret(name: str) -> str:
    try:
        return str(st.secrets.get(name, "")) or os.environ.get(name, "")
    except Exception:  # no secrets file at all
        return os.environ.get(name, "")


def hero() -> None:
    st.markdown(
        """
<div class="hero">
  <h1>🗺️ Learning Roadmap Agent</h1>
  <p>Tell me what you want to learn, where you are now and how much time you have.
  I search the web for real resources and build a step-by-step plan of one-hour tasks.</p>
  <div class="chips"><span class="chip">⏱ 1-hour tasks</span><span class="chip">🔎 searched links, checked</span>
  <span class="chip">⬇ PDF · Word · Markdown · JSON</span></div>
</div>
""",
        unsafe_allow_html=True,
    )


# --- Access gate ------------------------------------------------------------
password = secret("APP_PASSWORD")
if password and not st.session_state.get("authed"):
    hero()
    with st.form("login"):
        entered = st.text_input("This app is private. Enter the password to continue.", type="password")
        ok = st.form_submit_button("Unlock", type="primary")
    if ok:
        if hmac.compare_digest(entered.encode(), password.encode()):
            st.session_state["authed"] = True
            st.rerun()
        else:
            st.error("Wrong password.")
    st.stop()

# --- Engines ------------------------------------------------------------------
keys = {"gemini": secret("GEMINI_API_KEY") or secret("GOOGLE_API_KEY"),
        "openrouter": secret("OPENROUTER_API_KEY"),
        "claude": secret("ANTHROPIC_API_KEY")}
available = [k for k in ("gemini", "openrouter", "claude") if keys[k]]


def pick(label: str, options: dict, configured: str, default: str, **kw) -> str:
    """Selectbox over known models, plus the owner's configured model if it isn't listed."""
    models = list(options)
    chosen = configured or default
    if chosen not in models:
        models.insert(0, chosen)
    value = st.selectbox(label, models, index=models.index(chosen), **kw)
    st.caption(options.get(value, "Set by the app owner"))
    return value


with st.sidebar:
    st.subheader("Settings")
    if available:
        engine = st.radio(
            "Engine",
            available,
            format_func=lambda k: ra.PROVIDERS[k].label,
            captions=[ra.PROVIDERS[k].search_note for k in available],
        )
    else:
        engine = None
        st.error("No API key is configured. The app owner needs to add GEMINI_API_KEY (free), "
                 "OPENROUTER_API_KEY (free) and/or ANTHROPIC_API_KEY (paid) to the app's secrets.")
    gemini_model = gemini_search_model = openrouter_model = None
    if engine == "gemini":
        gemini_model = pick("Model that writes the plan", ra.GEMINI_MODELS,
                            secret("GEMINI_MODEL"), ra.GEMINI_DEFAULT_MODEL)
    if engine == "openrouter":
        openrouter_model = pick("Model that writes the plan", ra.OPENROUTER_MODELS,
                                secret("OPENROUTER_MODEL"), ra.OPENROUTER_DEFAULT_MODEL)
    if engine == "gemini" or (engine == "openrouter" and keys["gemini"]):
        gemini_search_model = pick(
            "Model that searches Google", ra.GEMINI_SEARCH_MODELS,
            secret("GEMINI_SEARCH_MODEL"), ra.GEMINI_DEFAULT_SEARCH_MODEL,
            help="On Google's free tier, only Gemini 2.5 models include free Google Search. "
                 "Newer models are used for writing the plan instead.",
        )
    elif engine == "openrouter":
        st.warning("No Gemini key is set, so this engine can't search the web. "
                   "Every link in the roadmap will be marked UNVERIFIED.")
    if engine != "claude" and "claude" in available:
        st.caption("Tip: the free engines are weaker than Claude at finding sources. "
                   "Use Claude when link quality matters most.")
    default_hours = st.number_input("Hours per week (if you don't say)", 1.0, 60.0, 5.0, 1.0)
    check_links = st.toggle("Also test every link live (slower)")
    st.divider()
    if st.button("Start a new roadmap", width="stretch"):
        for k in ("messages", "pending"):
            st.session_state.pop(k, None)
        st.rerun()
    st.caption("Links marked UNVERIFIED did not come from the engine's own search results. "
               "Prices and course availability change, so check before paying for anything.")

messages: list[dict] = st.session_state.setdefault("messages", [])
pending: list[str] = st.session_state.setdefault("pending", [])

MIMES = {".pdf": "application/pdf",
         ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         ".md": "text/markdown", ".json": "application/json"}


def show_roadmap(msg: dict, idx: int) -> None:
    req, stats = msg["request"], msg["stats"]
    st.markdown(f"**{msg['title']}**")
    st.markdown(
        f"<div class='understood'>What I understood: <b>{req['skill']}</b>"
        + (f" · starting from: {req['current_level']}" if req["current_level"] else " · starting level not stated")
        + (f" · goal: {req['goal']}" if req["goal"] else "")
        + f" · {msg['hours']:g} h/week · engine: {msg['engine_label']}</div>",
        unsafe_allow_html=True,
    )
    c1, c2, c3 = st.columns(3)
    c1.metric("Tasks", msg["tasks"], border=True)
    c2.metric("Hours", f"{msg['total_hours']:.0f}", border=True)
    c3.metric("Weeks", f"{msg['total_hours'] / max(msg['hours'], 1):.1f}", border=True)
    if stats.get("unverified"):
        st.warning(f"{stats['unverified']} of {stats['resources']} links did not appear in the web "
                   "search results and are marked UNVERIFIED. Check them before relying on them.")
    elif stats.get("resources"):
        st.success(f"All {stats['resources']} links came from the engine's own search results.")
    cols = st.columns(4)
    for col, (suffix, label) in zip(cols, [(".pdf", "PDF"), (".docx", "Word"),
                                           (".md", "Markdown"), (".json", "JSON")]):
        if suffix in msg["files"]:
            name, data = msg["files"][suffix]
            col.download_button(label, data, file_name=name, mime=MIMES[suffix],
                                key=f"dl{idx}{suffix}", icon=":material/download:", width="stretch")
    with st.expander("Read the full roadmap here"):
        st.markdown(msg["markdown"])
    if msg.get("search_suggestions_html"):
        st.caption("Google Search suggestions used for this roadmap:")
        st.html(msg["search_suggestions_html"])


def render(msg: dict, idx: int) -> None:
    with st.chat_message(msg["role"], avatar="🧑" if msg["role"] == "user" else "🗺️"):
        if msg.get("kind") == "roadmap":
            show_roadmap(msg, idx)
        elif msg.get("kind") == "error":
            st.error(msg["content"])
        else:
            st.markdown(msg["content"])


hero()
for i, m in enumerate(messages):
    render(m, i)

EXAMPLES = [
    "I use Excel every day and want to analyse sales data with Python. About 6 hours a week.",
    "Complete beginner. I want to become a junior web developer and build my own portfolio site.",
    "I'm a nurse and want to speak conversational Spanish with patients, 30 minutes a day.",
]
queued = None
if not messages:
    st.markdown("**Try one of these, or write your own below:**")
    for i, ex in enumerate(EXAMPLES):
        if st.button(ex, key=f"ex{i}", width="stretch"):
            queued = ex

prompt = st.chat_input("Describe what you want to learn, your level, your goal and your time...",
                       disabled=engine is None) or queued

if prompt and engine:
    messages.append({"role": "user", "content": prompt})
    pending.append(prompt)
    render(messages[-1], len(messages) - 1)
    with st.chat_message("assistant", avatar="🗺️"):
        status = st.status("Reading your request...", expanded=True)
        try:
            if engine == "gemini":
                provider = ra.PROVIDERS["gemini"](api_key=keys[engine], model=gemini_model,
                                                 search_model=gemini_search_model)
            elif engine == "openrouter":
                search = (ra.PROVIDERS["gemini"](api_key=keys["gemini"], search_model=gemini_search_model)
                          if keys["gemini"] else None)
                provider = ra.PROVIDERS["openrouter"](api_key=keys[engine], model=openrouter_model,
                                                     search_provider=search)
            else:
                provider = ra.PROVIDERS[engine](api_key=keys[engine])
            req = ra.interpret_request(provider, "\n".join(pending))
            if req["needs_clarification"] and len(pending) < 3:
                status.update(label="I need one more detail", state="complete", expanded=False)
                messages.append({"role": "assistant", "content": req["question"]
                                 or "What skill would you like to learn?"})
            else:
                if not req["skill"]:
                    raise RuntimeError("I still couldn't tell which skill you want to learn. "
                                       "Try something like: \"I want to learn Python\".")
                hours = req["hours_per_week"] or default_hours
                status.update(label=f"Building your roadmap for {req['skill']}. This takes a few minutes...")
                roadmap, extras = ra.build_roadmap(provider, req["skill"], req["current_level"],
                                                   req["goal"], hours, check_links, status.write)
                meta = {"date": dt.date.today().isoformat(), "hours": hours,
                        "live": check_links, "model": provider.description}
                with tempfile.TemporaryDirectory() as tmp:
                    paths = ra.save_outputs(roadmap, meta, Path(tmp), req["skill"],
                                            {"md", "pdf", "docx", "json"})
                    files = {p.suffix: (p.name, p.read_bytes()) for p in paths}
                tasks = list(ra._all_tasks(roadmap))
                messages.append({
                    "role": "assistant", "kind": "roadmap", "title": roadmap["title"],
                    "request": req, "hours": hours, "files": files,
                    "engine_label": f"{provider.label} ({provider.description})",
                    "markdown": ra.render_markdown(roadmap, meta),
                    "stats": roadmap["_verification"], "tasks": len(tasks),
                    "total_hours": sum(t["minutes"] for _, _, t in tasks) / 60,
                    "search_suggestions_html": extras.get("search_suggestions_html", ""),
                })
                pending.clear()
                status.update(label="Roadmap ready", state="complete", expanded=False)
        except Exception as e:  # show any failure in the chat instead of a stack trace
            status.update(label="Something went wrong", state="error")
            messages.append({"role": "assistant", "kind": "error",
                             "content": f"{type(e).__name__}: {e}"})
            pending.clear()
    st.rerun()
