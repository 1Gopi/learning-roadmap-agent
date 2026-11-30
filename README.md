# Learning Roadmap Agent

Give it any skill. It researches real resources on the web, then writes a
step-by-step roadmap where every task fits in about one hour, and saves it as
**Markdown, PDF, Word (.docx) and JSON** files you can download, print or tick off.

## How it works

1. **Research** – Claude (`claude-opus-5-5`) uses the web search and web fetch
   tools to find current docs, courses, books, practice sites and project ideas.
2. **Plan** – a second call turns the research into phases → 1-hour tasks.
   Each task has an objective, 2–5 steps, a checkable deliverable and resources.
   The output is forced into a fixed JSON shape (structured outputs), so the
   files always render.
3. **Verify** – every resource link is compared with the URLs that actually came
   back from the web search. Anything else is marked **UNVERIFIED** in the file.
   `--check-links` also tests each link live from your computer.
4. **Export** – `roadmaps/<skill>-roadmap.md`, `.pdf`, `.docx`, `.json`, with a progress
   tracker table at the end.

## Setup (once)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Set your API key **on your own computer** (get one at console.anthropic.com →
API keys). Never paste it into chat or commit it to git.

```bash
export ANTHROPIC_API_KEY="sk-ant-..."      # macOS / Linux
setx ANTHROPIC_API_KEY "sk-ant-..."        # Windows (open a new terminal after)
```

## Run

```bash
python roadmap_agent.py "Python for data analysis" \
  --level "I use Excel daily, no programming" \
  --goal "Clean and analyse monthly sales data with pandas" \
  --hours-per-week 6 --check-links
```

Options: `--out FOLDER`, `--formats md,pdf,docx,json`, `--from-json FILE`
(re-render a saved roadmap without calling the API again).

## Cost and time

Each run is two Claude calls plus up to 12 web searches and 6 page fetches.
I have not measured a real run yet, so I can't give a reliable cost figure.
Check current prices at https://platform.claude.com/docs/en/about-claude/pricing (web search is
billed per search on top of tokens). Expect a run to take a few minutes.

## Known limits

- "Verified" means the link appeared in search results, not that the content
  is good. Still skim each resource.
- Some sites block scripts, so `--check-links` can show HTTP 403 for pages that
  open fine in a browser.
- The PDF uses DejaVu Sans / Arial if found, otherwise Helvetica (which can't
  show non-Latin scripts). Set `ROADMAP_FONT=/path/to/font.ttf` to override.

## Shareable web app (Streamlit)

`streamlit_app.py` puts the same agent behind a simple web page: a form, a
progress view, the roadmap on screen, and download buttons for PDF, Word,
Markdown and JSON. It uses the same web search and link checks as the CLI.

**Run it on your computer first**

```bash
pip install -r requirements.txt
mkdir -p .streamlit
cat > .streamlit/secrets.toml <<'TOML'
ANTHROPIC_API_KEY = "sk-ant-..."
APP_PASSWORD = "choose-a-password"
TOML
streamlit run streamlit_app.py
```

`.streamlit/secrets.toml` is in `.gitignore`, so it is never committed.

**Host it so others can use it (Streamlit Community Cloud, free tier)**

These steps are from memory of Streamlit's flow; check the current
Streamlit Community Cloud docs if a screen looks different.

1. Sign in at https://share.streamlit.io with your GitHub account.
2. Create a new app: pick this repository, branch `main`, file `streamlit_app.py`.
3. In the app's advanced settings / Secrets, paste the same two lines as in
   `secrets.toml` above.
4. Deploy, then share the app link **and the password** with people you trust.

**Important:** every roadmap anyone builds is billed to your API key. Keep the
password set, share it only with people you trust, and consider a monthly spend
limit in the Anthropic Console.
