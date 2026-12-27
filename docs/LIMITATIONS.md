# Limitations

Everything this build does not do, and why. Written to be adapted directly into
the report's Limitations chapter.

A note on tone, worth keeping: an examiner trusts a project more when its author
can say precisely where its edges are. Several entries below are shortcuts taken
knowingly to fit a ten-day proof of concept, not oversights — saying which is
which is the point of the chapter.

---

## 1. It is a proof of concept, not a deployment

**What:** LifeLink runs on Django's development server, on one machine, for the
demonstration. There is no production deployment, no WSGI server, no static file
pipeline, no HTTPS, no backups.

**Why:** the scope was a working proof of concept inside ten days. Deployment was
designed in an earlier draft of the architecture and then deliberately removed.

**What production would need:** Gunicorn or uWSGI behind a reverse proxy, static
files served by the proxy or a CDN, HTTPS, `DEBUG=False`, a real
`DJANGO_SECRET_KEY`, an allowed-hosts list, and database backups.

**What is already right:** application processes hold no state (AD-3), so the
design *supports* horizontal scaling even though it was never deployed that way.
The report should claim exactly that and no more.

---

## 2. Organization verification is seeded, not reviewed

**What:** blood banks and hospitals are created already marked `verified`. The
administrator dashboard lists organizations and accounts but does not approve or
reject them.

**Why:** first on the cut list when the schedule compressed. The data model
carries it fully — `organization_verification` is an append-only table recording
who decided what, when, and why — so the workflow is a set of views away, not a
redesign.

**What production would need:** an admin queue of pending organizations, with
each decision writing an `OrganizationVerification` row. Full record editing is
available through Django admin in the meantime.

**Already enforced:** unverified organizations are excluded from *every* public
surface — search, the blood bank list, the map, the detail page (which returns
404, not 403, so an unverified id is indistinguishable from a nonexistent one),
and from everything the AI assistant can see. Tests assert each exclusion.

---

## 3. Staff memberships are auto-approved

**What:** choosing "blood bank staff" at registration and naming an organization
grants an active membership immediately.

**Why:** a membership approval queue would have blocked every demonstration path
behind a second account.

**Risk being accepted:** anyone registering can claim to work at any listed blood
bank and edit its published figures.

**What production would need:** new memberships created `pending`, with an
existing manager at that organization approving them. The `org_role` field
(staff / manager) and `membership_status` field (active / revoked) already exist
for exactly this.

**Already enforced:** membership is scoped per organization, so staff at one
blood bank cannot touch another's inventory or request queue even by
constructing the URL by hand. The administrator role is **not** self-assignable
at registration — a privilege-escalation hole was the one shortcut not taken.

---

## 4. The database is Supabase, with a SQLite fallback

**What:** `DATABASE_URL` points at Supabase-managed PostgreSQL. With no
`DATABASE_URL` set, the project runs on SQLite.

**Consequences to state plainly:**
- the demonstration needs internet for the database
- free Supabase projects pause after roughly seven days idle, so the project must
  be woken before a demonstration
- SQLite is adequate for a single-user demonstration but has no concurrent-write
  story, so the row-locking in the request status service (`select_for_update`)
  is meaningful on Supabase and close to a no-op on SQLite

**Why it is safe:** all database access is through the Django ORM. No raw SQL is
written anywhere in the project, so the two backends are interchangeable.

---

## 5. The AI assistant degrades rather than guarantees

**What:** the assistant needs an OpenAI-compatible provider to phrase answers. If
the provider is unreachable, the key is invalid, or the model returns something
unusable, the assistant answers from the database in plainer wording and says so.

**Why this is a feature, not a gap:** requirements §15.10 asks for graceful
degradation explicitly. The fallback is a deterministic answer built from the
same rows, so it is always correct, just less fluent.

**Known state at time of writing:** the configured OpenAI key returns
HTTP 401. The assistant therefore demonstrates on its fallback path until a valid
key is supplied. `manage.py check_llm` reports provider health.

**Offline insurance:** `LLM_BASE_URL` pointed at a local Ollama endpoint gives a
working model with no internet, with no code change (AD-9). This was designed for
but not set up, so it is untested.

**Also untested:** the provider conformance command runs against whatever
provider is configured. It has never been run successfully against a working
provider, so the quality of model-phrased answers is unmeasured. The grounding
checks that *reject* bad answers are tested thoroughly, against a fake.

---

## 6. The assistant's rate limit is per-process

**What:** the assistant accepts ten questions a minute per actor, counted in the
Django cache, which is per-process local memory by default.

**Consequence:** restarting the server resets every counter, and a multi-process
deployment would give each worker its own allowance.

**What production would need:** Redis or Memcached as the cache backend. One
settings change; no code change.

---

## 7. Tier B intent detection is regular expressions, not a model

**What:** questions about the asker's own records are identified by pattern
matching before any provider call.

**Why, and this belongs in the report as a decision rather than a limitation:**
the architecture spine has the model classify intent for both tiers. That
protects the *record* but not the *question* — somebody typing "what is happening
with my request for Ward 7B Oncology?" puts a ward into the prompt themselves.
Detecting Tier B locally means a question about private records never reaches a
provider at all: not the record, and not the wording.

**Cost accepted:** an unusually phrased private question may be missed and
treated as a public one. That failure is safe — it returns public availability
data — but it is less capable than a model would be.

---

## 8. Scope deliberately not built

| Not built | Why |
| --- | --- |
| Donor registration drives, donation scheduling, donor eligibility | Priority 3 in the requirements. Never started, by plan. |
| Email or SMS notification | No notification channel was in scope for a local proof of concept. Status changes are visible on the dashboards instead. |
| A public REST API | The design is a server-rendered monolith with no separate API tier. Requirements §9.9's Postman reference therefore applies only to internal endpoints. |
| Password reset by email | Needs an email backend. Administrators can reset passwords through Django admin. |
| Pagination | Querysets are capped (25 rows for assistant tools, 20 for private records). Adequate at demonstration scale, inadequate for a real network. |
| Audit logging beyond request history | Request status changes are fully traced (AD-12). Inventory edits record who and when, but not a full history of prior values. |

---

## 9. Testing: what is and is not covered

**Covered, with 249 automated tests:** authorization at every entry point
including direct-URL attempts by every role, cross-organization access attempts,
the status transition table, the two-tier data rule, grounding rejection of
invented figures, graceful degradation with a dead provider, every empty-state
branch, and every route walked as every role looking for server errors.

**Not covered:**
- **No browser-level testing.** Responsive layout, the htmx swaps, and the
  Leaflet map were verified by hand, not by automation. The tests assert the
  fragments and marker data are correct server-side; they cannot assert the page
  looks right.
- **No load or performance testing.** One query-count test pins the map page
  against an N+1 regression; nothing measures throughput.
- **No accessibility audit.** Semantic HTML and labelled form fields were used
  throughout, but no screen reader or contrast audit was performed.
- **The real AI provider is never tested.** Deliberate (AD-21): tests must not
  depend on a network, cost money, or be flaky. The consequence is that provider
  behaviour is unverified by the suite.

---

## 10. Honest summary for the viva

If asked "what would you do next", the answer in priority order:

1. The organization verification workflow — the data model is ready and waiting.
2. Membership approval — closes the one real authorization gap.
3. A shared cache for the rate limit, and a real deployment.
4. Browser-level tests for the htmx and map behaviour.
5. Notifications, so a requester learns of an answer without refreshing.
