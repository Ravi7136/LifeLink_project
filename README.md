# LifeLink

A blood bank network platform: public availability search, blood bank discovery
on a map, blood request creation and tracking, inventory management for blood
bank staff, four role-based dashboards, and an AI assistant grounded in
authorised database records.

Built as a solo final-year B.Tech project. Django 5.2 LTS, server-rendered with
htmx. No React, no build step.

---

## The one idea to understand first

**Recorded availability is not confirmed availability.**

Every quantity in this system is something a blood bank *recorded at a point in
time*. It is not a promise, a reservation, or a live count. So:

- every surface that shows a quantity also shows how old it is
- figures past a threshold are badged **stale**
- a submitted request is never rendered as an allocation
- an empty search result says "nothing was recorded", never "nothing is available"

If you change one thing in this codebase, do not change that. It is the
distinction the whole design exists to preserve.

---

## Running it

Requires Python 3.13 or newer.

```bash
# 1. Dependencies
.venv\Scripts\python -m pip install -r requirements.txt

# 2. Configuration
copy .env.example .env
#    then edit .env - see "Configuration" below

# 3. Database
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_demo

# 4. Run
.venv\Scripts\python manage.py runserver
```

Open http://127.0.0.1:8000/

### Demo accounts

`seed_demo` creates one account per role. Password for all four:
**`lifelink-demo-2026`**

| Email | Role |
| --- | --- |
| `donor@lifelink.demo` | Donor |
| `hospital@lifelink.demo` | Hospital staff, St. Anne General Hospital |
| `bank@lifelink.demo` | Blood bank staff, City Central Blood Bank |
| `admin@lifelink.demo` | Administrator (also Django admin at `/admin/`) |

These are deliberately obvious and shared. They are demo credentials, never
deployment credentials.

---

## Configuration

All configuration is environment variables, read from `.env` (AD-15). No secret
is ever committed - `.gitignore` excludes `.env`.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Supabase PostgreSQL connection string. **Omit it and the project falls back to SQLite**, so it runs with no setup at all. |
| `LLM_BASE_URL` | Any OpenAI-compatible endpoint. Point it at `http://localhost:11434/v1` for Ollama. |
| `LLM_API_KEY` | Provider key. `OPENAI_API_KEY` is accepted as a fallback. |
| `LLM_MODEL` | Model name, e.g. `gpt-4o-mini`. |
| `INVENTORY_STALENESS_HOURS` | How old a recorded figure may be before it is badged stale. Default 24. |
| `DJANGO_SECRET_KEY` | Set for anything beyond local development. |

### Supabase

Supabase is managed PostgreSQL, so Django's own migrations create every table -
you do not create any by hand, and you do **not** need the Supabase `anon` or
`service_role` API keys (those are for the Supabase REST client, which this
project does not use).

Project Settings → Database → Connection string → URI. Use the session pooler
(port 6543), which is IPv4-friendly. Then `manage.py migrate`.

### Checking the AI provider

```bash
.venv\Scripts\python manage.py check_llm
```

Makes real calls and reports whether the provider can pick a tool, extract
parameters, and phrase an answer without inventing numbers. The assistant works
without a provider - it answers from the database and says so - so a failure
here degrades the feature rather than breaking it.

---

## Layout

```
config/                 settings, urls
apps/
  core/                 enums, the transition table, permission helpers
  accounts/             custom user, auth, four roles
  catalog/              blood groups and components (reference data)
  organizations/        blood banks, hospitals, members, the map
  inventory/            inventory records, public search, staff management
  requests/             blood requests, status history
  assistant/
    llm/                the ONLY package that imports a provider SDK
    tools/              the fixed query set the model may call
templates/
  partials/             htmx fragments
```

Each app keeps its reads in `selectors.py` and its writes in `services.py`.
Views stay thin. The assistant's tools call the same selectors the public pages
call, which is why the assistant cannot see more than the website shows.

---

## Tests

```bash
.venv\Scripts\python manage.py test
```

249 tests. No test reaches the network: the LLM provider is faked (AD-21).

The suite is weighted towards authorization and the data rules rather than happy
paths - see `docs/REPORT-NOTES.md` for what it actually proves.

---

## Documents

| File | What it covers |
| --- | --- |
| `docs/REPORT-NOTES.md` | Material for the project report: architecture, decisions, testing |
| `docs/LIMITATIONS.md` | Every shortcut taken, and what a production version would need |
| `docs/DEMO-SCRIPT.md` | The demonstration walkthrough, with a failure plan |
| `_bmad-output/initiative-lifelink/architecture-lifelink/` | The architecture spine: 22 decisions, AD-1 to AD-22 |
| `_bmad-output/initiative-lifelink/research-.../` | The research the stack choice rests on |
| `project_requirement.docx` | The original requirements |
