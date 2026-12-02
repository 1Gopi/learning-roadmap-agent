# Learning Roadmap Agent

Describe what you want to learn in your own words. The agent researches real
resources on the web, then writes a step-by-step roadmap where every task fits
in about one hour, and saves it as **Markdown, PDF, Word (.docx) and JSON**.

It runs as a chat-style web page (Streamlit) or from the command line.

## Three engines: two free, one paid

| | Free: Google Gemini | Free: OpenRouter open models | Paid: Claude |
|---|---|---|---|
| Writes the plan | `gemini-3.8-flash` (pick 3.6 Flash, 3.5 Flash-Lite, 4 Hydrogen or 2.5 Flash in the sidebar) | `nvidia/nemotron-3-ultra-550b-a55b:free` (or Particle-1, Gemma 4 31B) | `claude-opus-5-5` |
| Web search | `gemini-2.5-flash` with Google Search | Borrows the Gemini search step if a Gemini key is set; otherwise **none** | Up to 12 searches + 6 page fetches |
| Free limits | Google lists 2.5 Flash search as "up to 500 RPD" (requests per day) | 50 requests/day (1000/day after buying 10 credits) | Billed per use |
| Privacy | Google: free-tier content "used to improve our products" | Depends on the model's provider; see OpenRouter's privacy settings | Paid API |
| Link quality | Medium | Medium with a Gemini key; **all links UNVERIFIED without one** | Best |

**Why two Gemini models?** On 2026-12-01 Google's pricing page listed the newest
models (3.8 Flash, 3.6 Flash, 3.5 Flash-Lite) as free, but "Grounding with
Google Search" as "Not available" on their free tier. 2.5 Flash still has free
search. So the newest model writes the plan, and 2.5 Flash does the search.

**What I verified on official pages (2026-12-01) and what I couldn't:**
- Verified: model IDs and "Stable" status of `gemini-3.8-flash`,
  `gemini-3.6-flash`, `gemini-3.5-flash-lite`, `gemini-4-hydrogen`; free-tier
  prices and search availability above; 2.5 Flash is "not deprecated" with "No
  shutdown date announced".
- Not found: any notice that 2.5 Flash or 2.5 Pro "auto-route" to 3.8 Flash
  from December 1, 2026. Google's changelog only says 3.7 Flash routes to 3.8
  Flash and 3.5 Flash routes to 3.6 Flash.
- Not confirmed: that `gemini-4-hydrogen` is free. It has no section on the
  pricing page. It's in the list, labelled as unconfirmed.
- OpenRouter: model IDs from its free-models page. OpenRouter says its
  rankings "reflect adoption, not model quality", so "best" here is my pick of
  the largest general models there. I found no free DeepSeek model on that page.
- ChatGPT and Claude.ai chat plans can't power this app: both companies say
  chat plans and the API are billed separately, and their free plans get no
  API credits.

Free tiers change often. Re-check https://ai.google.dev/gemini-api/docs/pricing
and https://openrouter.ai/docs/api_reference/limits before relying on them.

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

### 1. Get your API keys

Treat every key like a password: never paste it into chat, email or code.

**Gemini (free, recommended first)**
1. Open https://aistudio.google.com/apikey and sign in with your Google account.
2. Accept the terms if asked. Google says new users get a default project and
   API key automatically; otherwise click **Create API key**.
3. Copy the key. One key works for every Gemini model.

I could not confirm from Google's API-key page whether billing is needed for
the free tier. If AI Studio asks for billing, stop and check the pricing page.

**OpenRouter (free, optional)**
1. Sign up at https://openrouter.ai.
2. Open https://openrouter.ai/keys and create a key. Give it a name and set a
   credit limit (OpenRouter recommends one on every key).
3. Copy the key (it starts with `sk-or-v1-`).

I could not confirm whether OpenRouter needs a card to create a key. A new
account gets 50 free-model requests a day; each roadmap uses about 3.

**Claude (paid, optional)**: create a key in the Claude Console (Anthropic's
developer site). Claude's help center says chat plans and the API are billed
separately; only Max, Ultra and Team chat plans include monthly API credits.

### 2. Run it on your Mac first (optional but recommended)

Open **Terminal** (Cmd+Space, type Terminal, press Return), then:

```bash
git clone https://github.com/1Gopi/learning-roadmap-agent.git
cd learning-roadmap-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
open -e .streamlit/secrets.toml      # paste your keys and choose a password, then save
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
   OPENROUTER_API_KEY = "sk-or-v1-..."   # optional
   APP_PASSWORD = "a-password-you-share-with-friends"
   # ANTHROPIC_API_KEY = "sk-ant-..."    # only if you also want the paid engine
   ```
   Click **Save**, then **Deploy**. The first start takes a few minutes.
6. Share the app link **and the password** with people you trust.

To change secrets later: in your Streamlit workspace click the three-dot menu
next to the app, then **Settings**, then the **Secrets** tab, edit, **Save**.

**Keep the password set.** Anyone who gets in uses your Gemini quota (and your
OpenRouter and Anthropic limits, if you added those keys). The app only shows the engines whose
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

With OpenRouter: `python roadmap_agent.py --provider openrouter --ask "..."`
(set `OPENROUTER_API_KEY`, and `GEMINI_API_KEY` too if you want verified links).

Options: `--provider gemini|openrouter|claude` (default gemini),
`--model` (model that writes the plan), `--search-model` (Gemini search model), `--out FOLDER`,
`--formats md,pdf,docx,json`, `--from-json FILE` (re-render a saved roadmap
without calling any API).

## Known limits

- **Untested against the live APIs.** I had no Gemini, OpenRouter or
  Anthropic key in the build environment. The Gemini path was tested with the
  real `google-genai` SDK types and mocked responses; OpenRouter against a
  local fake server; redirect resolving against a local test server. The
  first real run may show problems I could not see.
- Some OpenRouter free models may not accept structured outputs. The app then
  asks for JSON in plain words and parses it, which is less reliable.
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
