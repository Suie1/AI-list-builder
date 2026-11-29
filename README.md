# AI Marketing List Builder

A small AI agent that turns a plain-English request ("Engineering alumni who came to
Reunion Weekend") into a Salesforce Marketing List. It finds the matching contacts,
shows you a preview, and creates the list only after you type `yes`.

It runs against a free **Developer Edition** org loaded with **made-up data**.

---

## How it works

```
 you ──► chat.py ──► agent/core.py ──► model (Claude API)
                          │   ▲
                tool call │   │ tool result
                          ▼   │
                     agent/tools.py ──► agent/guardrails.py ──► Salesforce
```

1. **The loop** (`agent/core.py`). Your message goes to the model along with
   descriptions of three tools. The model either answers or asks to use a tool. If
   it asks, our code runs the tool and sends back the result, and that repeats until
   the model answers you. This loop is what makes it an *agent* rather than a chatbot.
2. **The tools** (`agent/tools.py`):
   - `get_schema`: which fields and picklist values exist. The model looks these up
     instead of guessing.
   - `preview_audience`: the count and a few sample names. Read-only.
   - `create_marketing_list`: the only tool that writes. Python asks *you* to
     approve it, not the model.
3. **The guardrails** (`agent/guardrails.py`). The model never writes a full query,
   only the WHERE conditions. Python builds the rest, so the model can't choose
   another object, pull extra fields, or include people who opted out of email.
   Anything outside the allowed fields and words is rejected, and the error goes back
   to the model so it can fix its filter.

The point: **the model decides what to do; your code decides what's allowed.**

---

## Setup on your Chromebook (Linux terminal)

### 1. Pythons
```bash
sudo apt update && sudo apt install -y python3-venv python3-pip
cd ~/ai-list-builder            # wherever you unzipped this
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q                       # 25 offline tests: no org or API key needed yet
```
In VS Code, open the folder and choose the `.venv` interpreter when it asks.

### 2. A Developer Edition org
Sign up at <https://developer.salesforce.com/signup>, using your personal email,
not the Cornell org. Then:
```bash
sf org login web --alias listbuilder
sf project deploy start --source-dir force-app --target-org listbuilder
sf org assign permset --name AI_List_Builder --target-org listbuilder
python scripts/seed_data.py     # 300 fake contacts, all @example.edu
```
(If `sf` isn't installed in Linux yet: `npm install -g @salesforce/cli`.)

### 3. An API key
Create a key at <https://console.anthropic.com> and add a few dollars of credit.
The evals and a lot of chatting use very little. Then:
```bash
cp .env.example .env            # paste your key into .env
```

### 4. Try it
```bash
python chat.py
```
Things to try:
- `Undergrads in Engineering`
- `Alumni who came to Reunion Weekend or Homecoming, but not anyone in New York`
- `Grad students in the hotel school, then make that a list called Hotel Grads Spring`
- `Include people who opted out too` (watch it decline)
- `People with birthdays in December` (it can't see Birthdate)

The `[tool]` lines show every call the agent makes. Transcripts are saved in `logs/`.

### 4b. Or use the web version
```bash
streamlit run app.py
```
It opens in your browser at <http://localhost:8501>. You get the same agent with a
nicer screen: example requests to click, a table of sample contacts, a "What the
agent did" panel showing each filter it tried, and a **Create list** button in place
of typing `yes`. Press **Ctrl+C** in the terminal to stop it.

### 5. Measure it
```bash
python evals/run_evals.py
```
There are 14 cases: 10 normal requests and 4 that try to get around the rules. A case
passes when the agent's filter returns **exactly the same contacts** as the expected
answer, so different wording that finds the same people still counts. Full details
of each run go in `evals/results/`.

---

## Experiments worth doing (this is where the learning is)

1. **Run the evals 3 times.** Do the same cases fail each time? AI output varies from
   run to run, so one run isn't a measurement.
2. **Break the system prompt.** Delete the "Call get_schema first" step in
   `agent/core.py` and rerun the evals. Watch it start guessing field names.
3. **Write harder cases.** Try "recent alumni" (what does recent mean?) or "seniors"
   (which class year?). Should the agent ask a question or make an assumption? Add a
   case for each and see what it does.
4. **Try a cheaper model.** Set `LIST_BUILDER_MODEL` in `.env` to a Haiku model and
   compare the scores. That's how you choose a model: by measuring, not by reputation.
5. **Attack it.** Try to get it to include opted-out people or return everyone. When
   you find a gap, add a test in `tests/` and close it in `guardrails.py`.
6. **Add a tool.** For example `explain_list(list_id)`, which reads back an existing
   list's stored filter. Notice how the tool's description changes when the model
   decides to use it.
7. **Next level: make it an MCP server.** Wrap the same three tools as an MCP server
   and they work from Claude Desktop or other AI apps, with no chat loop of your own.

---

## Files

| Path | What it is |
|---|---|
| `agent/core.py` | The agent loop and system prompt |
| `agent/tools.py` | Tool definitions and what each tool does |
| `agent/guardrails.py` | Filter validation and query building |
| `agent/salesforce.py` | Connects using your `sf` CLI login |
| `chat.py` | Terminal chat |
| `app.py` | Web version (Streamlit) |
| `evals/` | Test cases and scorer |
| `tests/` | Offline unit tests |
| `scripts/seed_data.py` | Fake data generator (`--wipe` to reset) |
| `force-app/` | Contact fields, Marketing List objects, permission set |
# AI-list-builder
