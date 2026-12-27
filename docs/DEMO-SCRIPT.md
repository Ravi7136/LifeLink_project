# Demonstration script

Fifteen minutes, in an order that builds. Every step below was rehearsed against
the seeded database and passes.

Keep this open on a second screen. The bracketed lines are what to *say*, not
read aloud.

---

## Before you start

```bash
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_demo
.venv\Scripts\python manage.py runserver
```

**Checklist:**

- [ ] If using Supabase, open the project first — a free project pauses after
      about a week idle and takes a moment to wake
- [ ] `manage.py check_llm` — know *before* you start whether the assistant will
      use a model or its fallback. Either is demonstrable; being surprised is not
- [ ] Two browser windows, one normal and one private, so you can hold two roles
      signed in at once
- [ ] Zoom the browser to about 110% — the tables read better from the back of a room

Password for every demo account: **`lifelink-demo-2026`**

---

## Act 1 — The public promise (3 minutes)

**Signed out. Start at `/`.**

> "This is the part a member of the public uses, and it needs no account."

1. Search **O-** in **Hyderabad**. Point at the **Last updated** column.

   > "Every figure here carries the time a blood bank recorded it. That column is
   > the whole point of the project."

2. Point at a row badged **stale**.

   > "Past twenty-four hours we stop presenting a figure as current. We don't
   > hide it — we tell you it's old, and let you decide."

3. Read the line under the table aloud. It is the thesis:

   > "These are quantities each blood bank recorded at the time shown, not
   > confirmed availability."

4. Search a group with nothing recorded.

   > "Note the wording: *nothing was recorded*, not *nothing is available*. A
   > blank result is a statement about our records, not about the world."

5. Click a blood bank → **`/blood-banks/<id>/`**. Show the zero rows.

   > "Zeros are shown deliberately. 'We hold none of this' is useful. Hiding the
   > row would read as 'not stocked here', which is a different claim."

6. **`/blood-banks/map/`**

   > "Coordinates are written once, when the blood bank is recorded — nothing is
   > geocoded when you load this page. And the full list is rendered below the
   > map, so if the tile service is unreachable the page still answers the
   > question."

---

## Act 2 — The request loop (4 minutes)

**Window 1: sign in as `donor@lifelink.demo`.**

1. From a blood bank page → **Raise a request with this blood bank**.
2. Fill it in: **O-**, Packed Red Cells, 2 units, a location. Submit.
3. You land on the request detail page.

   > "Opaque reference, not a sequential id — otherwise anyone could count
   > through other people's requests. And note the status history: one entry
   > already, recording who raised it and when."

4. Point at the notice.

   > "'This is a request, not a reservation.' Nothing is being held."

**Window 2: sign in as `bank@lifelink.demo`.**

5. The dashboard shows **Requests awaiting you**. The new request is there.
6. Open it → **Acknowledged**, with remarks "Stock confirmed, collect Wednesday."

   > "Only the moves the transition table allows are offered. From submitted, I
   > can acknowledge or decline — I cannot mark it fulfilled, because
   > acknowledging it is how the requester learns anyone has looked."

7. Now **Fulfilled** appears. Use it.

**Back to window 1, refresh the donor's page.**

8. The timeline now has three entries, each naming who acted and when.

   > "The status and its history are written in one transaction. There is no
   > state in which the request says one thing and its history says another."

---

## Act 3 — Authorization, shown rather than claimed (2 minutes)

This is the act that separates a project from a prototype. Do it live.

**As the donor, type URLs into the address bar:**

| Type this | What happens |
| --- | --- |
| `/inventory/manage/1/` | **403** |
| `/requests/incoming/1/` | **403** |
| `/accounts/dashboard/admin/` | **403** |

> "Nothing here depends on hiding a link. Every one of these views refuses on its
> own. There are tests that attempt every role against every other role's pages
> by direct URL."

**Then the sharper one.** Copy the reference of the request raised in Act 2.
Sign in as `hospital@lifelink.demo` and paste `/requests/<that-reference>/`.

> "404 — not 403. A 403 would confirm the reference is real. An unknown reference
> and someone else's reference give byte-identical responses, so you cannot probe
> for which ones exist."

---

## Act 4 — Inventory, and the staleness rule working (2 minutes)

**As `bank@lifelink.demo` → Manage inventory.**

1. Find a row badged **stale**. Change nothing. Press **Save**.
2. The row refreshes; the badge is gone; the timestamp is now.

   > "Re-recording the same number isn't a no-op. It moves the timestamp — it's
   > how a blood bank says 'still accurate'. That's the only honest way to clear
   > a stale badge."

3. Change a quantity to something memorable — 23.
4. Sign out, go to `/`, search for it.

   > "The public page is downstream of the dashboard. There's one test that does
   > exactly this walk and asserts the number appears."

5. Try `/inventory/manage/2/` in the address bar.

   > "403. Bhavya works at bank one. Holding the blood-bank-staff role isn't
   > enough — you need an active membership in *that* organization."

---

## Act 5 — The assistant, and the two-tier rule (4 minutes)

**`/assistant/`, signed out.**

1. Ask: *"Which blood banks have recorded O- in Hyderabad?"*

   Point at the footer line — it says whether a model was involved.

   > "Two things crossed the network here: my question, and the public rows you
   > can already see on the search page. Nothing else."

2. Ask something off-topic: *"What is the capital of France?"*

   > "It declines. The model is given a fixed set of tools and never writes a
   > query — it picks a tool name and supplies arguments, and every argument is
   > checked against reference data before anything runs."

**Now sign in as `donor@lifelink.demo`.**

3. Ask: *"What is the status of my requests?"*

   > "This is the part I'd most like to be asked about. This answer never touched
   > a model provider — not the record, and not even my question, which might
   > itself have named a ward or a diagnosis. The question was recognised as being
   > about my own records *before* any call was made, and the answer was rendered
   > by the application from the database."

4. Point at: *"No language model was involved, and nothing here left this machine."*

5. Paste another user's reference.

   > "Same 'not found' wording as a reference I invented. The assistant is scoped
   > by exactly the same rule as the pages."

**If the provider is down** — lean into it rather than apologising:

> "The key isn't working today, which is actually worth showing. The assistant
> still answers — it reads the database directly and tells you no model was
> involved. The requirements ask for graceful degradation, and there's a test
> that runs the whole assistant against a provider that's guaranteed to fail."

---

## Act 6 — The tests (1 minute)

```bash
.venv\Scripts\python manage.py test
```

While it runs:

> "249 tests. They're weighted towards the things that would be embarrassing
> rather than the happy paths — authorization at every entry point, the status
> transition rules, and the two-tier data rule. No test touches the network: the
> AI provider is faked, which also lets me *make* it hallucinate. There's a test
> that tells the fake model to claim '500 units reserved for you' and asserts the
> user never sees that number."

Show one test if there's time — `test_a_hallucinated_number_is_replaced_by_the_database_answer`
in `apps/assistant/tests.py`.

---

## Questions you should expect, and short answers

**"Why not React, when your own requirements say React?"**
> The matrix put Django and Flask within two points of each other, so I broke the
> tie on what I can actually write well in ten days. I don't write React. §9.12 of
> my requirements allows the stack to be updated when implementation decisions
> change. It costs me employability signal and I've said so in the report.

**"Is the availability data real-time?"**
> No, and the project is built around refusing to imply that it is. It's whatever
> a blood bank last recorded, with the time shown and a stale badge past a
> threshold.

**"What stops the AI making things up?"**
> Four things. It never writes a query — it picks from a fixed tool set. Every
> parameter it supplies is validated against reference data. If there are no rows
> it's never asked. And its sentence is rejected if it contains any number it
> wasn't given.

**"What's the biggest weakness?"**
> Organization verification isn't built — blood banks are seeded as verified. The
> table and the append-only decision log exist; the approval screens don't. It was
> first on my cut list and it's the first thing I'd build next.

**"Could this handle a real city?"**
> The design supports horizontal scaling — processes hold no state. But I've never
> deployed it or load-tested it, so I'd only claim the design supports it, not
> that it's been shown.

---

## If something breaks

| Problem | Do this |
| --- | --- |
| Database unreachable | The search page *says so* with the fix. Remove `DATABASE_URL` from `.env` and restart — SQLite takes over immediately. |
| Assistant errors | It shouldn't — every provider failure is caught. If answers look plain, that's the fallback path. Say so and move on. |
| Map blank | Tiles need internet. The list below is the real answer; requirements §6.5 is satisfied by the list alone. |
| Rate limit hit | Ten questions a minute. Wait sixty seconds or restart the server — the counter is in memory. |
| Anything 500s | `runserver` prints the traceback in your terminal. Don't debug live: move to the next act and come back. |

**Fallback plan:** if the whole app won't start, run the test suite. 249 passing
tests with names that read as English sentences is a demonstration in itself.
