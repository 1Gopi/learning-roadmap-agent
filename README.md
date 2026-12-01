# Learning Roadmap Agent

Describe what you want to learn in your own words. The agent researches real
resources on the web, then writes a step-by-step roadmap where every task fits
in about one hour, and saves it as **Markdown, PDF, Word (.docx) and JSON**.

It runs as a chat-style web page (Streamlit) or from the command line.

## Two engines: free and paid

| | Free: Google Gemini | Paid: Claude |
|---|---|---|
| Model | `gemini-2.5-flash` (change with `GEMINI_MODEL`) | `claude-opus-5-5` |
| Web research | One call with Grounding with Google Search | Up to 12 web searches and 6 page fetches |
| Cost | Free tier of the Gemini API | Billed to your Anthropic API key |
| Limits | Google lists free grounding as "up to 500 RPD" (requests per day) for 2.5 Flash, shared with Flash-Lite | Your Anthropic spend limit |
| Privacy | Google's pricing page says free-tier content is "used to improve our products" | Paid API |
| Quality | **Weaker.** Fewer sources are found, so more links can end up UNVERIFIED | Stronger research |

The Gemini figures were read from Google's pricing page on 2026-12-01. Free
tiers change often, so check https://ai.google.dev/gemini-api/docs/pricing
before relying on them. On that date Google listed grounding as "Not
available" on the free tier for its newer Gemini 3.x Flash models, which is
why the app defaults to 2.5 Flash.

## How it works

1. **Understand** - a short call turns your free-text request into: skill,
   current level, goal, hours per week. If it can't tell what skill you mean,
   it asks you one question instead of guessing.
2. **Research** - the engine searches the web for docs, courses, books,
   practice sites and project ideas.
3. **Plan** - a second call turns the research into phases of 1-hour tasks,
   each with an objective, 2-5 steps, a checkable deliverable and resources,
   in a fixed JSON shape.
4. **Verify** - every resource link is compared with the pages the engine's
   search really returned. Anything else is marked **UNVERIFIED**.
   For Gemini, Google returns its sources as redirect links; the app reads
   each redirect to get the real page address before comparing. Sources whose
   address can't be resolved are left out (so their links show as UNVERIFIED).
   The optional live link check also opens every link.
5. **Export** - Markdown, PDF, Word and JSON, with a progress tracker table.

## Step by step on your Mac

### 1. Get a free Gemini API key

1. Open https://aistudio.google.com/apikey and sign in with your Google account.
2. Accept the terms if asked. Google says new users get a default project and
   API key automatically; otherwise click **Create API key**.
3. Copy the key. Treat it like a password: never paste it into chat or commit it to git.

I could not confirm from Google's API-key page whether a billing account is
needed for the free tier. The rate-limits page lists the free tier as needing
an "Active project or free trial". If AI Studio asks for billing, stop and
check the pricing page first.

### 2. Run it on your Mac first (optional but recommended)

Open **Terminal** (Cmd+Space, type Terminal, press Return), then:

```bash
git clone https://github.com/1Gopi/learning-roadmap-agent.git
cd learning-roadmap-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
open -e .streamlit/secrets.toml      # paste your key and choose a password, then save
streamlit run streamlit_app.py
```

Your browser opens the app. `.streamlit/secrets.toml` is in `.gitignore`,
so your key is never committed. Stop the app with Ctrl+C.

### 3. Put it on the internet (Streamlit Community Cloud, free)

These steps follow Streamlit's docs at
https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy
(read 2026-12-01). Screens may change.

1. Go to https://share.streamlit.io and sign in with your GitHub account.
2. In the upper-right corner click **Create app**, then **Yup, I have an app**.
3. Repository: `1Gopi/learning-roadmap-agent`, branch: `main`,
   main file path: `streamlit_app.py`.
4. Optional: in **App URL**, pick a name (it becomes `<name>.streamlit.app`).
5. Click **Advanced settings**. Leave the Python version at its default.
   In **Secrets**, paste:
   ```toml
   GEMINI_API_KEY = "your-gemini-key"
   APP_PASSWORD = "a-password-you-share-with-friends"
   # ANTHROPIC_API_KEY = "sk-ant-..."   # only if you also want the paid engine
   ```
   Click **Save**, then **Deploy**. The first start takes a few minutes.
6. Share the app link **and the password** with people you trust.

To change secrets later: in your Streamlit workspace click the three-dot menu
next to the app, then **Settings**, then the **Secrets** tab, edit, **Save**.

**Keep the password set.** Anyone who gets in uses your Gemini quota (and your
Anthropic credit, if you added that key). The app only shows the engines whose
key you added.

## Command line

```bash
export GEMINI_API_KEY="..."
python roadmap_agent.py --ask "I use Excel daily and want to analyse sales data with Python, 6 hours a week"

export ANTHROPIC_API_KEY="sk-ant-..."
python roadmap_agent.py --provider claude "Python for data analysis" \
  --level "I use Excel daily, no programming" \
  --goal "Clean and analyse monthly sales data with pandas" \
  --hours-per-week 6 --check-links
```

Options: `--provider gemini|claude` (default gemini), `--out FOLDER`,
`--formats md,pdf,docx,json`, `--from-json FILE` (re-render a saved roadmap
without calling any API).

## Known limits

- **Untested against the live APIs.** I had no Gemini or Anthropic key in the
  build environment. The Gemini path was tested with the real `google-genai`
  SDK types and mocked responses, and the redirect resolving against a local
  test server. The first real run may show problems I could not see.
- I could not confirm that Gemini's `response_json_schema` accepts
  `additionalProperties`, so the app removes that keyword for Gemini and checks
  the result itself.
- "Verified" means the link appeared in search results, not that the content
  is good. Still skim each resource.
- Some sites block scripts, so the live link check can show HTTP 403 for pages
  that open fine in a browser.
- The PDF uses DejaVu Sans / Arial if found, otherwise Helvetica (which can't
  show non-Latin scripts). Set `ROADMAP_FONT=/path/to/font.ttf` to override.
- Google's terms ask apps that show grounded results to also show its "Search
  Suggestions". The app shows them under each Gemini roadmap when Google
  returns them. I have not read those terms in full.
