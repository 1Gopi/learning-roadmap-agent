"""Shareable web page for the Learning Roadmap Agent (Streamlit).

Run locally:   streamlit run streamlit_app.py
Secrets (in .streamlit/secrets.toml locally, or the host's secrets settings):
    ANTHROPIC_API_KEY = "sk-ant-..."
    APP_PASSWORD = "something-you-share-with-friends"   # optional but recommended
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


def secret(name: str) -> str:
    try:
        return str(st.secrets.get(name, "")) or os.environ.get(name, "")
    except Exception:  # no secrets file at all
        return os.environ.get(name, "")


# --- Access gate ------------------------------------------------------------
password = secret("APP_PASSWORD")
if password and not st.session_state.get("authed"):
    st.title("Learning Roadmap Agent")
    entered = st.text_input("Password", type="password")
    if entered:
        if hmac.compare_digest(entered, password):
            st.session_state["authed"] = True
            st.rerun()
        else:
            st.error("Wrong password.")
    st.stop()

api_key = secret("ANTHROPIC_API_KEY")
if api_key:
    os.environ["ANTHROPIC_API_KEY"] = api_key

# --- Form -------------------------------------------------------------------
st.title("Learning Roadmap Agent")
st.write(
    "Tell it what you want to learn. It searches the web for real resources, then builds "
    "a step-by-step roadmap where every task fits in about one hour. You can download it as "
    "PDF, Word, Markdown or JSON."
)

with st.form("roadmap"):
    skill = st.text_input("What do you want to learn or upgrade?", placeholder="e.g. Python for data analysis")
    level = st.text_area("Where are you now?", placeholder="e.g. I use Excel daily, no programming", height=80)
    goal = st.text_area("What do you want to be able to do?", placeholder="e.g. Analyse monthly sales data with pandas", height=80)
    hours = st.number_input("Hours per week you can spend", min_value=1.0, max_value=60.0, value=5.0, step=1.0)
    check_links = st.checkbox("Also test every link live (slower)")
    go = st.form_submit_button("Build my roadmap", type="primary")

if go:
    if not skill.strip():
        st.warning("Please enter a skill.")
        st.stop()
    if not api_key:
        st.error("This app has no ANTHROPIC_API_KEY configured. The owner needs to add it to the app's secrets.")
        st.stop()
    with st.status("Building your roadmap. This usually takes a few minutes...", expanded=True) as status:
        try:
            client = ra._client()
            st.write("1/3 Searching the web for resources")
            notes, verified = ra.research(client, skill, level, goal, st.write)
            st.write("2/3 Building the 1-hour tasks")
            roadmap = ra.plan(client, skill, level, goal, hours, notes, verified)
            st.write("3/3 Checking links")
            roadmap = ra.verify(roadmap, verified, check_links, st.write)
            roadmap["_sources_found"] = sorted(verified.values())
            meta = {"date": dt.date.today().isoformat(), "hours": hours, "live": check_links}
            with tempfile.TemporaryDirectory() as tmp:
                paths = ra.save_outputs(roadmap, meta, Path(tmp), skill, {"md", "pdf", "docx", "json"})
                st.session_state["files"] = {p.suffix: (p.name, p.read_bytes()) for p in paths}
            st.session_state["markdown"] = ra.render_markdown(roadmap, meta)
            st.session_state["stats"] = roadmap["_verification"]
            status.update(label="Roadmap ready", state="complete")
        except Exception as e:  # show any failure to the user instead of a stack trace
            status.update(label="Something went wrong", state="error")
            st.error(f"{type(e).__name__}: {e}")
            st.stop()

if "files" in st.session_state:
    files = st.session_state["files"]
    stats = st.session_state["stats"]
    if stats.get("unverified"):
        st.warning(f"{stats['unverified']} of {stats['resources']} links did not appear in the web "
                   "search results and are marked UNVERIFIED. Check them before relying on them.")
    cols = st.columns(4)
    mimes = {".pdf": "application/pdf",
             ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             ".md": "text/markdown", ".json": "application/json"}
    for col, (suffix, label) in zip(cols, [(".pdf", "PDF"), (".docx", "Word"), (".md", "Markdown"), (".json", "JSON")]):
        if suffix in files:
            name, data = files[suffix]
            col.download_button(label, data, file_name=name, mime=mimes[suffix], use_container_width=True)
    st.divider()
    st.markdown(st.session_state["markdown"])
