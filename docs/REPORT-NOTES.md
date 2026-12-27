# Report notes

Material for the project report, organised so each section can be adapted
directly. Figures below are facts about this build, verified at the time of
writing — re-run the commands before quoting them.

```
249 tests, all passing          .venv\Scripts\python manage.py test
~6,800 lines of Python          (of which ~2,800 are tests)
22 templates
10 database tables
22 architecture decisions        AD-1 to AD-22
```

---

## 1. The design argument, in one paragraph

Most blood bank directories answer the question "is blood available?" — which
they cannot actually answer, because they hold *records* of what a blood bank
typed in at some past moment, not a live count of what is on a shelf. LifeLink
refuses to pretend otherwise. Every quantity it displays carries the time it was
recorded; figures older than a threshold are badged stale; a submitted request is
never shown as an allocation; and an empty search result says "nothing was
recorded", not "nothing is available". The requirements document restates this
distinction in ten separate sections, and the architecture turns it into a rule
the code cannot quietly break.

Use that paragraph, or something like it, early. It is the project's thesis and
it is unusual enough to be worth stating before any technology is mentioned.

---

## 2. Stack: the substitution and its justification

The requirements document (§9) specifies **React + Node.js/Express +
PostgreSQL**. This build uses **Django 5.2 LTS + htmx 2.0 + PostgreSQL
(Supabase)**. The report must not present this silently.

**The argument:**

- A decision matrix across the candidate stacks scored Django at 83 and Flask at
  81 — inside scoring noise. The tie was broken on developer fluency, which is
  the honest tiebreaker for a solo project.
- The developer does not write React. On a ten-day build, a framework the author
  cannot write is not a neutral choice; it is the single largest delivery risk.
- §9.12 of the requirements document states the stack "should be updated if
  implementation decisions change", which is the clause this substitution uses.

**What it costs, stated rather than hidden:** React is desired roughly three
times more than Django or htmx among surveyed developers. This trades
employability signal for delivery probability. A report that admits that reads as
more credible than one that claims the chosen stack is better in every respect.

**What follows:** §9 and §9.11 of the requirements need updating, and §9.9's
Postman reference now applies only to internal endpoints, since this design has
no separate public REST API.

**Why htmx rather than a SPA:** the pages are mostly forms and tables, which is
exactly what server rendering is good at. htmx adds fragment swaps — an inventory
row, a search result list, an assistant answer — without a build step, a
bundler, or a second language. Every htmx endpoint in this project also returns a
valid standalone response, so the application works with JavaScript disabled.

---

## 3. Architecture

**A modular Django monolith.** One deployable, with Django apps as module
boundaries (AD-1), and a one-way dependency direction (AD-2). Microservices were
considered and rejected: the research found that the one verifiable post-mortem
on the subject reported integration and deployment burden, not feature logic, as
where a small team's pain lives.

**Each app has the same shape**, which is worth a figure in the report:

```
apps/<module>/
  models.py       tables
  selectors.py    reads  - every query lives here
  services.py     writes - every mutation lives here
  views.py        thin: resolve, authorise, delegate, render
  forms.py        input validation
```

**Why this shape earns its place twice over:**

1. The AI assistant's tools call the *same selectors* the public pages call. That
   is not a convention — it is why the assistant structurally cannot see more
   than the website shows. A record hidden from the public pages is hidden from
   the model.
2. Services centralise the rules that are easy to forget at a call site. The
   inventory service stamps the editing user and moves the timestamp; the request
   service writes the status and its history row in one transaction. Neither can
   be half-done by a caller who forgot.

**Authorization is always in the application layer (AD-4).** PostgreSQL
row-level security was in an earlier draft and was cut on review: the application
already enforces authorization at every entry point, and session-variable RLS
interacts badly with the connection pooling a Supabase-backed deployment uses. It
would have added a subtle failure mode to buy a second lock on an already locked
door.

---

## 4. The AI assistant: the two-tier data rule

This is the most defensible engineering idea in the project and deserves the most
space.

**The problem.** A useful assistant needs to answer both "which blood banks have
O-negative in Hyderabad?" and "what is happening with my request?". The first
needs public data. The second needs a patient's ward and clinical need. Sending
the second to a third-party model provider is not acceptable, and no amount of
prompt instruction makes it acceptable.

**The rule (AD-5).**

| | Tier A | Tier B |
| --- | --- | --- |
| Data | already public on the site | the asker's own records |
| Example | "any O- in Pune?" | "status of my request?" |
| Sent to a provider | yes, with a strict grounding prompt | **never** |
| Answer produced by | the model, from supplied rows | Django templates |

**Tier A, step by step** — this sequence is worth a diagram:

1. The model is given the question and a **fixed registry of tools**. It never
   writes SQL (AD-6); it picks a name and supplies arguments.
2. **Every argument is validated against reference data** before execution
   (AD-7). An invented blood group is rejected, not coerced. Invented parameters
   such as `limit=10000` are dropped before any queryset sees them. The
   typographic minus `O−` that models readily emit is normalised to ASCII
   (AD-19), which would otherwise match nothing at all.
3. The query runs through the ordinary selector, authorization-scoped.
4. **If there are no rows, the model is never consulted** (AD-8). There is
   nothing to ground on, so anything it said would be invention.
5. Rows are checked against the criteria they were fetched with (AD-10).
6. The rows go to the provider with a grounding prompt.
7. **The model's sentence is checked for numbers it was never given** (AD-10
   again, on the way out). The allowed set is every integer in the records it saw,
   plus the row count and the distinct blood bank count. Any other number is a
   fact the model supplied itself, and the sentence is discarded in favour of the
   database answer.

**Tier B, and a decision that departs from the spine.** The architecture spine has
the model classify intent for both tiers, then render Tier B from templates. This
build detects Tier B *locally*, by pattern matching, **before any provider call*.
The reason: the spine's flow protects the record but not the question. Somebody
typing "what is happening with my request for Ward 7B Oncology?" puts a ward into
the prompt themselves. Detecting locally means nothing about a private question
reaches a provider — not the record, not the wording. The cost is a cruder intent
match, and a missed detection falls through to Tier A, which is safe.

**Two structural choices that make the rule hard to break later:**

- **There is no serialised form of a private row anywhere in the codebase.**
  Tier B records stay as ORM objects. No `to_dict`, no JSON. The reasoning is in
  the module docstring: the moment a dict form exists, somebody passes it to a
  prompt builder.
- **`Answer.rows` (Tier A, public) and `Answer.private` (Tier B) are separate
  fields**, so no code path — including future ones — can confuse one for the
  other.

**Provider portability (AD-9).** `apps/assistant/llm/` is the only package that
imports a provider SDK. Everything above it talks to an abstract port with two
methods. Switching from OpenAI to a local Ollama model is three environment
variables and no code change. **A test walks every Python file under `apps/` and
fails if anything outside that package imports the SDK** — which is what keeps
the claim true rather than aspirational.

---

## 5. Testing: what the suite actually proves

The suite is deliberately weighted away from happy paths. Worth presenting as a
table of claims rather than a count.

| Claim | How it is proved |
| --- | --- |
| Role separation is enforced, not just hidden | Every role attempts every other role's dashboard by direct URL. All return 403. |
| Staff cannot reach another organization's data | Blood bank staff at one bank get 403 on another's inventory and request queue, and their dashboard is asserted *not* to contain the other bank's name. |
| A posted row id cannot cross organizations | Staff post their own `org_pk` with a foreign row id. 403, and the target row is asserted unchanged. |
| Request references cannot be harvested | A foreign reference returns 404, byte-identical to a nonexistent one, so probing reveals nothing. |
| A status change and its history are atomic | An illegal transition is attempted; both the status and the history row count are asserted unchanged. |
| Only legal status moves are possible | `submitted → fulfilled` is refused; a cancelled request cannot be reopened. The on-screen buttons are generated from the same transition table, so a visible button can never be a refused action. |
| Private data never reaches the provider | The fake provider records every byte it receives. A Tier A question runs with a real private request in the database, and the ward and email are asserted absent. |
| A Tier B question contacts no provider at all | `choose_calls == 0`, `phrase_calls == 0`, `everything_sent == ""`. |
| Hallucinated figures never reach a user | The fake is told to answer "500 units reserved for you". `500` is asserted absent; the real figure appears instead. |
| The system survives a dead provider | With the provider unreachable, the assistant still names the bank and the figure, and core search still returns 200. |
| Nothing geocodes at render time | The map page is pinned to one query, then re-asserted at one query with thirteen markers. |
| Every "nothing here yet" branch works | Each empty state is rendered once — they are invisible during a seeded demonstration. |

**Faking the provider (AD-21)** is itself a decision worth defending: tests that
call a real model are slow, flaky, cost money, and — most importantly — cannot
reproduce the failures that matter. A fake can be *told* to hallucinate.

---

## 6. Requirements traceability

Useful if the report needs a coverage table.

| Requirement area | Where it lives |
| --- | --- |
| §1.3 core promise: find blood | `/` — public search, no login |
| §6.5 blood bank discovery | `/blood-banks/` list and `/blood-banks/map/`; the list alone satisfies it |
| §6.14 direct-URL access attempts | `apps/accounts/tests.py`, `apps/inventory/tests_manage.py` |
| §7.8 request traceability | `request_status_history`, written in the same transaction as every change |
| §7.15 Priority 1 | Search, requests, blood bank and hospital dashboards — all built |
| §9 stack | Substituted, with the argument in section 2 above |
| §14 testing | 249 automated tests; gaps listed in `LIMITATIONS.md` §9 |
| §15.10 graceful degradation | Assistant fallback, tested with a dead provider |
| Priority 3 (donation drives, scheduling) | Not built, by plan — `LIMITATIONS.md` §8 |

---

## 7. What to say if asked "what was hardest?"

An honest answer that reflects well: keeping the recorded-versus-confirmed
distinction intact at every surface. It is easy to state and easy to erode —
every convenience ("just show the number", "mark it as reserved") erodes it a
little. The defence was to make it structural rather than editorial: quantities
and timestamps travel together in the same row shape, the staleness rule lives in
one property every surface reads, and there are tests asserting the word
"reservation" does *not* appear where it must not.
