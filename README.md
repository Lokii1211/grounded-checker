# Grounded or not — a grounded-answer checker

Given a **source text** and a **model answer**, this tool decides whether
every claim in the answer is supported by the source. It returns a verdict
(`grounded` / `not_grounded` / `insufficient_source` / `no_claims`) and quotes the
unsupported claims with the reason each one failed.

It is deliberately small: no API keys, no network calls, no dependencies
beyond the Python standard library. The point is that every decision it
makes can be explained line by line.

## Why I built it this way

I build AI systems and I sell them — so I live on both sides of a wrong
claim. As a builder, a hallucinated number is a bug. As a seller, one
wrong claim in front of a customer loses the deal and the trust behind
it. That is why I don't trust model output: I test it before I ship it,
I know where my own solution breaks, and I review generated code as
carefully as my own. This checker is that habit in code — small enough
to explain line by line, tested on the failures that actually hurt
(changed numbers, invented names, added details, flipped meanings), and
honest about what it still misses instead of hiding behind a feature
list. That is how I would build for your customers too.


## Why this matters for ID8NXT

ID8NXT is an AI-first go-to-market studio building for technology
platforms and enterprises across India and APAC — clients named in the
role post include AWS, Google, GitHub, Salesforce and Adobe, with
developer programs through ID8DevHub and GenAI content through ID8Films.
In that world a grounded checker is not an academic exercise: AI-generated
campaign, developer and product content goes out under a client's brand,
so one invented price, date, feature or "free forever" promise is a
brand-trust failure, not just a model bug. That is why this checker
treats numbers, dates, names, links, currency and promise words as
deterministic must-match checks, and why I built it to be auditable:
zero API cost, no network latency, no failure mode where the checker
itself hallucinates — the cost / latency / failure-handling trade-off
made explicit. The next step is the same one your role describes:
wrap this in an eval set from real client content, measure where it
false-flags, and only then add an LLM semantic step if the evals prove
it beats the deterministic baseline.

## How to run

```bash
# Python 3.9+, standard library only. On Windows use `python` if `python3` is not on PATH.
# Demo: four cases (grounded, changed number, added detail, negation flip)
python3 examples.py

# Check your own source/answer pair
python3 grounded_checker.py \
  --source "PostPilot costs ₹1,999 per month." \
  --answer "PostPilot costs ₹3,500 per month."

# Tests
python3 -m unittest -v
```

Example output for the changed-number case:

```json
{
  "verdict": "not_grounded",
  "grounded": false,
  "unsupported_claims": [
    {
      "claim": "PostPilot costs ₹3,500 per month",
      "reasons": ["number '3500' is not in the source"],
      "overlap": 1.0
    }
  ],
  "claims_checked": 1
}
```

Note the `overlap: 1.0` — the sentence overlaps the source perfectly
except for the number. That is exactly why the deterministic checks run
first and cannot be overridden by the semantic score.

## How it decides

```
answer ──► split into claims (sentences)
              │
              ├─► deterministic checks (must match source exactly)
              │     • every number  (₹1,999 in source ≠ ₹3,500 in answer)
              │     • every date, proper name, currency, link/email
              │     • negation / antonym flips, promise words
              │       ("free forever"), qualifiers ("only", "up to")
              │
              └─► semantic check
                    content-word overlap between claim and source,
                    with a small explicit synonym map (drafts→writes,
                    sends→emails, monthly→month) and light stemming,
                    so a genuine paraphrase passes but an added detail
                    ("free mobile app for iPhone users") does not.
                    Threshold: 60% of content words must appear.
```

An empty source always returns `insufficient_source` — the checker never
calls an answer grounded against nothing.

An LLM could replace the overlap step for the semantic part. I kept it
deterministic here so the tests run offline and every flag is auditable;
the number/date/name checks should stay deterministic either way, because
those are the failures overlap-style scoring misses.

## Where it breaks

Honest limits, in roughly the order I would hit them in production:

1. **Negation scope.** A simple flip is now caught deterministically
   ("does not email" against a source with no negation, and antonym
   swaps like before/after — `test_negation_is_flagged`,
   `test_antonym_swap_is_flagged`). What still breaks: scoped negation
   ("not free, but discounted"), double negatives, and a source that
   negates one claim while the answer negates a different one. That
   needs sentence-level comparison, not cue words.
2. **Multi-hop inference.** If the source says "founded in 2026" and
   "three years later it expanded", the answer "expanded in 2029" is a
   correct inference my checker flags, because 2029 is not in the source.
   Strict grounding and correct inference are different targets; I chose
   strict, and a real deployment should decide this explicitly.
3. **Synonyms I did not list.** The synonym map is small and manual.
   "Authored" for "wrote", or domain terms, will false-flag until added.
   This is the first thing an embedding/LLM semantic step would fix.
4. **Claims needing outside knowledge.** "Bengaluru is in Karnataka" is
   true but unsupported by the source; my checker flags it. That is
   correct for grounding, wrong if the product wants fact-checking.
5. **Very long sources.** Overlap against a whole document gets weaker as
   the document grows — unrelated sections supply matching words. The fix
   is checking each claim against the best-matching source passage, not
   the full text.
6. **Word order / roles.** "Meera hired Priya" vs "Priya hired Meera",
   and a swapped range ("10 to 20" vs "20 to 10"), pass — overlap has no
   notion of who did what to whom. That needs claim-level semantic
   comparison against the best-matching source sentence.
7. **Numbers in words.** One–ten are matched ("five posts" = 5), but
   "three thousand rupees" vs "₹3,000" are not. Same for relative dates ("next month"), ambiguous slash
   dates (03/04/2026 is read as 3 April, Indian format), and accented
   names ("José" vs "Jose" false-flags; unicode normalisation is the fix).

## What I'd do next

1. **Claim-level citations** — return the exact source span supporting
   each claim, so a human can verify in seconds.
2. **An eval set of ~50 labelled cases** (grounded / changed fact /
   added detail / paraphrase / negation) and tune the 60% threshold
   against it instead of choosing it by feel.
3. **An LLM semantic step behind the deterministic checks**, with the
   eval set above measuring whether it actually beats overlap before
   trusting it.

## AI-use note

I used AI assistance to draft this, then reviewed and tested it line by
line before keeping any of it. Two things the first draft got wrong that
my tests caught:

- The first version relied on word overlap for everything, so
  "₹3,500 per month" passed against a "₹1,999" source — every other word
  matched. That is why numbers/dates/names are now checked
  deterministically before the semantic score
  (`test_changed_number_is_flagged`).
- A second adversarial pass caught more: "10%" passed against "10 users"
  (the % was being stripped), "$100" passed against "₹100" (currency
  symbols were ignored), and a changed link (example.com → example.org)
  passed on overlap. Percent, currency and links/emails are now
  deterministic checks too, each with a regression test.
- Auditing my own draft before submitting caught more: a sentence-initial
  invented name ("Priya founded...") was skipped as capitalisation, the
  same date in a different format false-flagged, and "1999.00" did not
  match "₹1,999". Each now has a regression test.
- The name extractor initially flagged the first word of every sentence
  as an unknown proper name ("For ₹1,999 monthly, ..." → name "for"),
  which false-flagged a correct paraphrase. Known sentence starters are
  now exempt, while a sentence-initial invented name is still caught
  (`test_paraphrase_passes`, `test_sentence_initial_invented_name_is_flagged`).
- A later pass probed meaning-changing qualifiers: "only", "up to 50%",
  "5 pm" against "5 am", and "-5" against "5" all passed on overlap.
  They are now deterministic must-match checks, and Indian units are
  normalised ("1 lakh" = 100000) so a correct claim does not false-flag.
