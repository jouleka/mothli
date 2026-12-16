# ADR 0061 — Cheaper story memory: trimming, a model per step, and waiting for the half-price lane

**Status:** Proposed (2026-12-15). Accepted when merged, with the owner's answers to the questions
at the end. Amends ADR 0044 section 5 (money) only in how much a chapter costs; who pays, the
ceilings and the guards do not change. Leaves the door, the editions and local mode's defaults
unchanged. All three switches are off by default, and with them off every call is made exactly as
before.

File references are to the branch `feat/cheaper-story-memory`, on top of `main` at cdb188d8. The
ledger numbers were read from the live ledger, read-only, and handed to this record; the
measurement was run on 14–15 December 2026 with `backend/scripts/story_memory_eval.py`, mounted
into a one-off container (the script is not in the production image).

## Amended (2026-12-16): one chapter built 40 times

**What happened.** On 15 December 2026 the worker restarted at 09:11 UTC on commit `5336036` with
`STORY_MEMORY_TRIM_FLAGGED=true` and `FLEX_WAIT_SECONDS=30`. From 09:36 to 10:13 UTC chapter 4 of
one edition was built 40 times by 40 jobs in a row: 100 extraction calls, 214 review calls and
about 2 embedding reservations a run, $1.08 in all. Each job ended `cancelled` with
`internal_error` (retryable) after 1 of its 3 attempts, and the next job was the one left
waiting behind it. It stopped only when the provider's credit ran out. The same
cancelled-with-`internal_error` pattern appeared 2–3 times in a row on 26 and 27 November and on
10 December, before trimming existed.

**Why it repeated.** The cause was found and fixed in #258. The worker container runs
`python -m app.hosted.worker`, which loads the worker module twice, so the failure a handler
reports on purpose (`HandledJobFailure`) was never recognised and was recorded as a retryable
`internal_error`. This had been so since the hosted jobs were first built, in November 2026. A
chapter that fails its review after the repair is meant to fail as `grounding_rejected`, queue the
next run and count towards being kept unremembered after two failed runs. Recorded as
`internal_error` instead, it counted for nothing, the job was cancelled in favour of the waiting
one, and the chapter was written and checked again on every run.

Nothing else bounded it. A failed job with a job waiting behind it is cancelled, and the
waiting job starts again from 0 attempts, so the 3-attempt limit does not apply while a job is
waiting. And a chapter counts towards being kept unremembered only failed jobs whose code is
`grounding_rejected` or `invalid_model_output`, so a failure nobody foresaw, a crash or a lost
lease counts for nothing.

**Trimming's part is not known.** The chapter failed on 40 runs in a row, where the earlier days
show 2 or 3. Whether the check used with trimming rejects this chapter more often than the plain
check was not measured, and the worker's log of that hour is gone. Trimming was run on the hosted
worker against real PostgreSQL with stand-ins for the models (each detail that can be trimmed,
alone and in every combination, chapters of one and of four parts, with and without a rejected
first try, and a randomised run) and nothing failed. Stand-ins are not the real models.

**What changed.** A cap on what one chapter may cost, read from the money itself. Before a run
builds a chapter it adds up what that chapter of that edition has cost, by any run of any reader:
its calls in the ledger and its calls still held (a run that died left them). At `$0.25`
(`CHAPTER_SPEND_CAP`) the run publishes the chapter as unremembered, with no model call, and the
book goes on. So a chapter costs about the cap and one run at the most, however its runs end: a
failure no rule names, a crash, a lost lease, a cancelled job.

A call that failed at the provider (`-failed-reserved` in the ledger) is not counted. Its
reservation is booked because what the provider billed is not known, but an account out of
credit or an outage bills nothing, and counting those would keep chapter after chapter
unremembered for good though nothing was written. What is left open by this: a call that the
provider does bill and that still fails every time (a timeout on a very long chapter) is held
only by the day's ceilings (`HOSTED_BACKGROUND_USD_PER_DAY`), as before.

The figure comes from the ledger to 15 December 2026: a chapter cost 2 cents at the median and 13
cents at the most, so the cap is some ten runs of a usual chapter.

Two earlier versions of this amendment were dropped after independent reviews that ran them.
The first counted failed attempts from the jobs' rows: a provider error after paying, a crash, a
lost lease and a job whose row no longer named its chapter all got around it, and it kept a
sound chapter unremembered. The second counted every reservation, failed calls too, with the
harm described above.

No default changed. The chapter of the incident has cost more than the cap, so its next run
keeps it unremembered.

**Do not turn trimming on again** until both of these are true:

- its hosted test passes:
  `test_with_every_cost_lever_on_a_chapter_is_trimmed_and_published_by_the_hosted_worker`;
- one chapter has been built on the server with trimming on, while someone watches the worker's
  log and the job's row.

## In plain words

**What is wrong.** Story memory (who's who and the story so far, ADR 0044) is most of what Mothli
pays its AI provider for. From 25 November to 13 December 2026 it cost $1.24 of a $1.70 total.
Two calls make each chapter's notes: one that **writes** them (extraction) and one or more that
**check** them against the chapter (review). The checking is 67% of story memory's money and the
writing 33%. Since 1 December a chapter has cost 2.28 cents, with 1.89 writing calls and 3.14
checking calls per chapter. Two things make it dearer than it needs to be:

1. When the check finds one detail it cannot support (say, one relationship), the whole chapter's
   notes are thrown away and written again, then checked again from the start.
2. Background calls ask for the provider's half-price lane (Flex). When Flex has no room at that
   moment, the call is sent at once at full price. Since Flex was switched on (27 November 2026),
   41 of 170 story-memory calls (24%) were charged full price.

**What this record decides.** Three switches, each off by default:

1. **Trimming** (`STORY_MEMORY_TRIM_FLAGGED`): when the check flags only small details (a
   person's current state, a relationship, an event, a theme), remove those details and keep the
   rest, instead of writing the whole chapter again. **On.**
2. **A model per step** (`STORY_MEMORY_EXTRACTION_MODEL`, `STORY_MEMORY_REVIEW_MODEL`): the
   writing and the checking may each use another model. **Kept on today's model (terra) for both
   for now.**
3. **Waiting for the half-price lane** (`FLEX_WAIT_SECONDS`): when Flex has no room, ask it again
   a few times over up to this many seconds before paying full price. **On, at 30 seconds.**

**What it should save** (an estimate, not a promise): trimming about 12% per chapter in the
measured sample (measured with an earlier, looser trimming rule, so less now, possibly much
less: section 1), the wait up to about 20%, together roughly 20–30%.

**What does not change.** What a reader is shown and when, the door, the review's rules for
anything that is not trimmed, who pays and every ceiling, chapter notes and recollections (they
only gain the wait, as background calls), and the chat.

## Words used here

- **Writing** or **extraction**: the one call per chapter (or per chunk of a long chapter) that
  writes its notes: a summary, the people, their states, the ties, the events, the themes
  (`ChapterExtraction`, `backend/app/ingest/chapter_extraction.py`).
- **Checking** or **review**: the calls that check every one of those details against the
  chapter's text, a batch of details per call (`review_extraction`,
  `backend/app/ingest/extraction/validation.py`). A **flag** is a detail it finds unsupported.
- **Written twice**: a chapter whose first notes were rejected and written again (the repair pass,
  `for repair in (False, True)` in `_complete_extraction`). A chapter rejected twice is failed;
  two failed runs keep it as an unremembered chapter (ADR 0042 section 2).
- **terra** and **luna**: `gpt-6.1-terra`, today's model for both steps, and `gpt-6-luna`, a
  cheaper one.
- **Flex**: the provider's slower lane at half price (`use_flex_for_background`,
  `backend/app/llm/client.py`). Only the hosted worker's background calls ask for it.

## Context

### What the code does today

- One chapter is written once by the client's cheap tier and checked by its large tier, both
  terra. Any flag, of any kind, rejects the whole candidate at the first flagging batch; the
  chapter is written again with the criticism, and checked again from the start.
- A background call asks for Flex with a five-minute timeout. A 429 from Flex ("no room"; the
  provider does not charge it) or a Flex timeout sends the same call at once on the standard lane,
  at full price. A refusal of the tier itself (a 400 naming `service_tier`) does the same and the
  client stops asking for Flex. The worker's clients are built with no retries of their own
  (`max_retries=0`, `backend/app/llm/factory.py`), so the first 429 is the last word.
- The worker's job lease is renewed before each paid call, never while one is out. With Flex on it
  is eight minutes (`FLEX_LEASE`, `backend/app/hosted/companion/jobs.py`): five on Flex, two for
  the standard retry, one to spare.

### What the ledger shows

From 25 November to 13 December 2026, story memory cost $1.24 of a $1.70 total: the review 67% of
it, the writing 33%. Since 1 December: 2.28 cents per chapter, 1.89 writing calls and 3.14 review
calls per chapter.

Since Flex was switched on, 41 of 170 story-memory calls (24%) were charged the full price. They
came in bursts, interleaved with half-price calls in the same minutes, and took only about 20 s
each: Flex said "no room", it did not time out. Story memory paid $0.7576 where all at half price
would have been $0.6098: 19.5% of what it paid could have been saved (put the other way, it paid
24% more than necessary).

### The measurement (14–15 December 2026)

`backend/scripts/story_memory_eval.py` built the same 12 chapters of two public-domain books
(*Frankenstein*, story chapters 4–9; *Pride and Prejudice*, chapters 1–6) once per combination,
each combination in its own book, through the app's own `ChapterExtraction`, every call reserved,
priced and settled by the app's own code. Half-price lane on; a hard stop at $1.40; it spent $1.35
(plus $0.05 on a one-chapter trial).

| Combination | Chapters kept | Failed | Cost per chapter (mean) | Median | Written twice | Chapters trimmed (fields removed) | Fields kept per chapter | Final check: fields flagged / checked |
|---|---|---|---|---|---|---|---|---|
| Today (terra writes, terra checks, rewrite on any flag) | 11 | 1 | 3.12¢ | 3.48¢ | 6 | – | 39.4 | 2 / 186 |
| Trimming on | 12 | 0 | 2.74¢ | 2.08¢ | 2 | 5 (6) | 37.9 | 1 / 212 |
| luna writes, terra checks, trimming on | 9 | 3 | 1.81¢ | 1.58¢ | 4 | 5 (6) | 42.6 | 3 / 216 |
| terra writes, luna checks, trimming on | 7 | 5 | 1.23¢ | 1.13¢ | 5 | 4 (5) | 36.4 | 0 / 114 |
| luna writes and checks, trimming on | 5 | 7 | 0.48¢ | 0.46¢ | 5 | 4 (7) | 38.0 | 0 / 26 |

How to read it:

- The cost per chapter includes the failed chapters: a cheap combination that fails often looks
  cheaper than it is per chapter actually kept.
- The final check is today's checker re-reading each combination's kept notes. The spending stop
  cut it short, so it covers only part of the kept chapters (the "checked" counts differ for that
  reason).
- The planted-mistake test (deliberately wrong notes given to both checkers) did not run, for the
  same reason. **There is no evidence yet on whether luna catches mistakes as well as terra.**
- Twelve chapters is a small sample, and each combination wrote its own notes, so differences
  chapter by chapter are noisy.
- **Why luna failed.** All 5 failed luna writing calls ended with exactly 4,096 output tokens (the
  output limit) after repeated attempts, and 2 of the 5 failed luna reviews ended the same way.
  Luna used roughly three times the output tokens of terra for the same chapter (about 3,100
  against about 1,070 per writing call). It was also slow on the half-price lane: 163 s per
  chapter when writing (terra: 66 s) and 188–338 s when checking.
- **What was trimmed.** Every trimmed field was an event summary, an event's participants, an
  entity state, a relationship or a theme. No trim touched a chapter summary or an identity.
- In the measurement itself, roughly a third of the money for today's combination was also paid at
  the full price: the same "no room" answers as in the ledger.

## Decision

### 1. Trimming flagged details (`STORY_MEMORY_TRIM_FLAGGED`)

With the switch on, the review is `review_and_trim_extraction` instead of `review_extraction`.
Same prompts, same calls (one per batch), same gates. Two things change: the verdict's shape, and
what a flag does.

- **Located claims.** The checker explains every unsupported fragment in its list of claims (the
  prompt asks it to), and a claim may be about any field, or about none. So with trimming on, the
  review asks for a slightly different verdict (`LocatedExtractionVerdict`): each claim names the
  one listed field it is about (its id exactly as given in the batch), or null when it is not
  about exactly one listed field (a link between two fields, or something outside the batch),
  with the claim's text. The prompts are the same; only this part of the schema differs. With
  trimming off, the verdict, the prompts and the calls are byte for byte those of `main` at
  cdb188d8 (a test pins them).

- **Every batch is checked** while the flags so far are trimmable (today the first flagging batch
  ends the review).
- **A batch is trimmable only when all of these hold:** it does not say the notes refer to a
  later part of the story (`references_future`); every field it flags is one of the prunable
  kinds below; and **every** claim it states names a field that this batch flags, and so removes.
  A claim with null, with an id not in the batch, or naming a field that was not flagged (the
  summary, an identity, a theme that is kept) makes the batch untrimmable: the notes are rejected
  at once, as for an untrimmable flag. The text passed on to the fresh extraction stays plain:
  the claims' own words, the rejecting batch's first, then those of the trimmable batches before
  it, in order.
- **What may be trimmed** (`_PRUNABLE`, `validation.py`): an entity's state (set to none); a
  relationship; an event, flagged in its summary or its participants; a theme (each left out).
  **Never** the chapter summary, and never an entity itself or its identity (name, aliases, type):
  a flag there rejects the notes as today.
- **Then** the flagged details are removed and the rest is cleared with no further model call.
  This is safe because each remaining field was checked as supported against the chapter's own
  text on its own (a field's support is cited from chapter passages, never from another field),
  the summary and every entity stay, and an event's or tie's names still name those entities. The
  clearance is bound to the trimmed notes, and the trimmed notes are what is stored.
- **Anything else** rejects the notes with the criticism, exactly as today: written again once,
  then failed. A batch that is not trimmable stops the review there (no more paying for later
  batches).

The cost: a few details per chapter are missing that a rewrite might have kept (37.9 fields kept
per chapter against 39.4 in the sample). The gain: most "written twice" chapters are not (2
against 6), and no chapter failed (0 against 1).

**The measurement ran with an earlier, looser rule.** On 14–15 December a batch's claims were
ignored as soon as it flagged a trimmable field; a claim about the summary beside a flagged
theme still let the theme be trimmed and the summary cleared. An independent review found it,
and the located-claim rule above replaced it before any of this was switched on. The stricter
rule may trim somewhat less often than measured, and save somewhat less.

### 2. A model per step (`STORY_MEMORY_EXTRACTION_MODEL`, `STORY_MEMORY_REVIEW_MODEL`)

Each, when set, must be exactly the name of a chat model in the app's price list
(`priced_chat_model`), so every call is priced and capped: not an embedding or checker entry,
not a name that merely contains a priced one, and the offline stub's names only with the stub
provider. Anything else refuses startup, with an error that names only the variable. Unset, the writing is the client's cheap tier
and the checking its large tier, as today. No other call (the chat, chapter notes, the identity
review) changes model. The step's client is a copy of the worker's (`with_models`), which shares
its account, transport, health record, Flex lane and the provider's refusals (`_Shared`); only
the model changes, and with it the
reasoning effort and the price each call is reserved and settled at.

**The pinning rule for the writing model** (`_extraction_client`). A book's first committed
chapter pins its writing model, and one book never mixes writers:

- Unset: the worker's own client, unchanged. A book pinned to another writer is refused as today
  (it needs a migration).
- Set: a book with no pin is written with the configured model, which its first commit pins. A
  book pinned to another model of the same provider keeps its pinned model, provided the price list
  knows it. A pin of another provider, or of an unpriced model, is left to the usual check, which
  refuses it.

The checking model is stateless and may change at any time, mid-book included.

**Rollback from a cheaper writing model.** Set the variable to the old model by name,
`STORY_MEMORY_EXTRACTION_MODEL=gpt-6.1-terra`. **Never unset it while books begun on another
model exist.** Set to terra, books already pinned to the cheaper model keep it and every new book
is written with terra. Unset, the worker goes back to "a book pinned to another writer is
refused": every book begun with the cheaper model stops building (`ModelMigrationRequired`,
which is not retried). "A book keeps its writing model" holds only while the variable is set.

**Decision for now: terra for both.** Luna is not ruled out for the writing, but before it is used
its output limit needs looking at (every failed luna write hit the 4,096-token limit) and a second
measurement is needed. Luna as the checker is not acceptable until the planted-mistake test has
run: a checker that flags less is cheaper for the wrong reason.

### 3. Waiting for the half-price lane (`FLEX_WAIT_SECONDS`)

An integer, 0 to 120, default 0 (`backend/app/config.py`). Only the hosted worker's clients ask
for Flex, so only they wait; it does nothing elsewhere.

- **What it does** (`send` in `_complete_openai`, `client.py`). When a background call's Flex
  attempt gets a 429 that means "no room", the client sleeps and asks Flex again, with growing
  pauses (`flex_pauses`): 5 s, 10 s, 20 s, 40 s and so on, the last one cut short so the pauses
  never add up to more than the setting. At 30: pauses of 5, 10 and 15 s, so four Flex attempts
  in all. Only when the budget is spent is the call sent on the standard lane, as today. The 429s
  cost nothing.
- **What never waits.** A 429 that says the account is out of money or quota: the SDK takes the
  error body's `code` and `type`, and any that names `quota` or `billing` (`insufficient_quota`,
  `billing_hard_limit_reached`) goes standard at once, as today; waiting would only delay the same
  refusal. The human-readable message is not looked at. A Flex timeout (it has already waited five
  minutes) and a refusal of the tier (a 400 naming `service_tier`) also go standard at once, as
  today.
- **At 0, nothing changes**: the same calls, in the same order, with the same log lines (a test
  checks it). Nothing new is counted in the database. Two info log lines say what happened: "flex
  had room for a background call after waiting N s", and "flex still had no room ... after waiting
  N s; sending it standard".
- **Copies wait the same way.** The Flex lane (whether it is asked for, the wait, and a provider's
  refusal of it), and a provider's refusal of the prompt cache options, are now one object shared
  by the worker's client and every `with_models` copy (`_Shared`). Before, a refusal met by one
  copy was not remembered by the others.
- **The lease.** The lease is renewed only before each paid call, so a call that waits must still
  fit inside it, or another worker could take the job and pay for the chapter again. With Flex on,
  the lease is now `FLEX_LEASE` plus the wait (`flex_lease`): eight and a half minutes at 30
  seconds. The worst case of one call is the wait, a few 429s answered at once, a last Flex attempt
  of up to five minutes, and a standard retry of up to two; the minute to spare is kept. The bound
  of 120 keeps the lease at ten minutes at most, which is also how long a dead worker's job waits
  before another worker takes it.

**Decision: on, at 30 seconds.** The full-price calls in the ledger came in bursts, in minutes
when other calls were served on Flex, so room comes back within seconds to a minute. Thirty
seconds gives four tries over half a minute for nothing paid. The price is time: a chapter makes
about five calls, so in a bad burst a chapter could take up to about two and a half minutes longer,
on top of the minute or so a chapter already takes on Flex. Story memory runs one chapter ahead of
the reader and nobody waits on a call, so that is acceptable. Longer waits would save little more
if room comes back quickly, and would hold every chapter longer when it does not. If the log shows
many "still had no room after waiting 30 s" lines, the next step is to raise it, not past 120.

### 4. Switches, order and rollback

| Setting | Default | Off, or what it means |
|---|---|---|
| `STORY_MEMORY_TRIM_FLAGGED` | off | any flag rejects the notes and they are written again, as today |
| `STORY_MEMORY_EXTRACTION_MODEL` | unset | the writing uses the client's cheap tier (terra), as today |
| `STORY_MEMORY_REVIEW_MODEL` | unset | the checking uses the client's large tier (terra), as today |
| `FLEX_WAIT_SECONDS` | 0 | a call Flex has no room for goes full price at once, as today |

All four are read by the worker at startup: set them in `deploy/app.env` and restart the worker
(`docker compose -f deploy/compose.yaml up -d worker`). The first two switches to turn on are
trimming and the wait; they are independent and either may go first. Rollback: set the switch
back and restart the worker. Notes already trimmed stay as they are (they were cleared). The
writing model is the exception: to go back, set it to the old model by name
(`STORY_MEMORY_EXTRACTION_MODEL=gpt-6.1-terra`), never unset it while books begun on another
model exist (section 2). No migration, nothing in the database.

## Considered and not done

- **Building story memory only when a reader opens the people or story screens.** Rejected for
  now: a reader far into a book would wait minutes for every chapter before their place to be
  written, and Mothli's replies use the notes too, so they would be missing from the chat until
  then.
- **Luna for the writing now.** Not yet: see section 2.
- **Luna for the checking.** Not until the planted-mistake test has run.

## Consequences

- Story memory should cost roughly a fifth to a quarter less per chapter, an estimate from a small sample and
  the ledger, to be checked in the ledger after the switches are on.
- A chapter's notes may lack a few details that a rewrite would have kept. Nothing unsupported is
  stored: what remains was each checked on its own.
- **A trimmed state leaves the earlier one current.** When a chapter's flagged state for a person
  is trimmed, no state is written for that chapter, so a reader there is shown the person's state
  from an earlier chapter: out of date, not false. A rewrite might have given the new state. This
  is a known difference from rewriting, kept as it is (a test pins it).
- **A book pinned to a model the provider has stopped serving** fails each run as a provider
  outage and is retried up to the job's attempt limit, each attempt counting its reserved
  estimate. No existing book is affected by the pin rule today: all 46 chapter receipts in
  production on 15 December 2026 are `openai-compatible:gpt-6.1-terra`.
- Fewer chapters fail on a single unsupported detail.
- A background call may take up to the wait longer; the worker's lease grows by the same amount,
  so a dead worker's job is picked up up to that much later.
- The writing and checking models can be changed by a setting, with the pin keeping each book on
  one writer.

## Questions for the owner

1. **Turn trimming on?** Recommended: yes.
2. **Turn the wait on, at 30 seconds?** Recommended: yes.
3. **Pay for a second, smaller measurement** of luna as the writer, with its output limit looked
   at, and the planted-mistake test for luna as the checker? Recommended: yes, with a hard stop as
   before, before either luna setting is used.
4. **The deploy**: one worker restart with the two settings. Merging deploys nothing.

## What this record could not verify

1. How many of the "no room" answers would have been served on Flex within 30 seconds. The ledger
   shows they came in bursts amid half-price calls; the saving of up to about 20% assumes most of
   them would.
2. The exact error body Flex sends with "no room". The code waits on every 429 except one whose
   `code` or `type` names quota or billing, so it does not depend on Flex's own code, but a "no
   room" answer whose code named quota would not wait.
3. How often a real checker locates its claims on exactly the fields it flags. Every claim
   elsewhere, or with no field, now rejects the notes, so trimming may happen less often than in
   the measurement, which ran with the looser rule (section 1). A short paid run on 15 December
   2026 (trimming on with the located verdict, the wait at 30 s, *Frankenstein* story chapters 4
   and 5, $0.05 in all) showed only that the provider accepts the located verdict and that
   chapters complete with it: seven review calls answered, chapter 4 written twice and then
   cleared (2.1 cents), chapter 5 cleared with nothing flagged (1.4 cents). No chapter was
   trimmed in it, so how often the stricter rule trims, and what it saves, is still unmeasured.
   The ledger after the switch is on will show it: writing calls per chapter, 1.89 since
   1 December, should fall.
4. Whether trimming lowers the quality of the notes as readers see them: the final check covered
   only part of the kept chapters, and twelve chapters is a small sample.
5. Whether luna catches mistakes as well as terra: the planted-mistake test did not run.
6. Real timings of a chapter with the wait on, on the server.

## Built on

(Each step adds its note here when merged.)
