# Grounded or not

Give it a source text and a model answer. It checks whether the answer
actually sticks to the source, claim by claim, and tells you which claims
don't hold up and why.

No API key, no network call, nothing to install. Python standard library
only. I wanted every flag it raises to be something I can point at in the
code and explain, not a score I have to take on faith.

## Why I built it this way

I build AI systems and I also sell them, which means a wrong claim costs
me twice. In code it's a bug. In front of a customer it's the deal, and
the trust that came with it. So I don't trust model output by default. I
test it, I look for where it breaks, and I read generated code the same
way I'd read my own.

That habit is most of what this tool is. The checks that matter most
(numbers, dates, names, prices) are plain deterministic comparisons,
because those are exactly the failures a similarity score waves through.
"Costs ₹3,500 a month" looks almost identical to "costs ₹1,999 a month"
if you're only measuring word overlap. A customer would notice the
difference. The checker should too.

## Where this fits at ID8NXT

Your team builds AI-first go-to-market work for tech platforms and
enterprises across India and APAC, with clients like AWS, Google,
GitHub, Salesforce and Adobe, developer programs through ID8DevHub and
GenAI content through ID8Films. In that setting, generated content goes
out under a client's name. An invented price, a wrong date, a "free
forever" promise nobody approved: that's not a model quirk, that's a
brand problem, and it lands on the client relationship.

This is the kind of guardrail I'd want in front of that content. It's
also a fair sample of how I work on LLM apps more generally, whether
that's a RAG pipeline answering from client documents or an agent
drafting campaign copy: build the smallest version that works, write
evaluations before trusting it, and be explicit about cost, latency and
failure handling instead of bolting them on later. Here the trade-off
was easy. Deterministic checks cost nothing per call, add no latency
worth measuring, and can't hallucinate a verdict of their own. If an LLM
semantic step earns its place later, the eval set should be what proves
it, measured against this baseline. Prototype to production, in that
order.

## Running it

```bash
# Python 3.9+. On Windows, use `python` if `python3` isn't on PATH.
python3 examples.py

python3 grounded_checker.py \
  --source "PostPilot costs ₹1,999 per month." \
  --answer "PostPilot costs ₹3,500 per month."

python3 -m unittest -v
```

The changed-number case comes back like this:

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

Look at that overlap: 1.0. The sentence matches the source perfectly
except for the one thing that matters. That's the whole argument for
running the deterministic checks first and never letting the semantic
score overrule them.

Verdicts are `grounded`, `not_grounded`, `insufficient_source` (empty
source; it will never call an answer grounded against nothing) and
`no_claims` (empty answer).

## How it decides

```
answer -> split into claims (sentences)
             |
             +-> must-match checks against the source
             |     numbers, dates, proper names, currency,
             |     links and emails, negation and antonym flips,
             |     promise words ("free forever"),
             |     qualifiers ("only", "up to", "more than")
             |
             +-> overlap check
                   content words in the claim vs the source, with a
                   small synonym map (drafts -> writes, sends ->
                   emails, monthly -> month) and light stemming.
                   60% of content words need to appear.
```

Formats get normalised before comparison, so ₹1,999, Rs. 1999 and
1999.00 are the same number, 1 lakh is 100000, and "21 December 2026"
matches "December 21, 2026". Percent stays distinct though: 10 users is
not 10% of users, and the checker treats it that way.

Could an LLM replace the overlap step? Probably, and for paraphrases it
would do better. I kept it deterministic here so the tests run offline
and every decision stays auditable. The must-match checks should stay
deterministic either way.

## Where it breaks

Things I know it gets wrong, roughly in the order I'd expect to hit
them:

1. **Negation scope.** A straight flip is caught ("does not email"
   against a source with no negation, before/after swaps). Scoped
   negation isn't: "not free, but discounted" will confuse it, and so
   will a source that negates one claim while the answer negates a
   different one. Fixing that means comparing sentences properly, not
   hunting for cue words.
2. **Inference.** Source says "founded in 2026" and "expanded three
   years later", answer says "expanded in 2029". Correct reasoning, and
   my checker flags it because 2029 never appears in the source. Strict
   grounding and correct inference are different targets. I picked
   strict; a real deployment should make that call on purpose.
3. **Synonyms I didn't list.** The map is small and manual. "Authored"
   for "wrote" false-flags until someone adds it. This is the first
   thing an embedding or LLM step would fix.
4. **True but unsupported.** "Bengaluru is in Karnataka" gets flagged if
   the source doesn't say so. Right for grounding, wrong if what you
   actually wanted was fact-checking.
5. **Long sources.** Overlap against a whole document weakens as the
   document grows, because unrelated sections supply matching words.
   Each claim should be checked against its best-matching passage
   instead. For RAG answers that's the natural unit anyway: the
   retrieved chunk.
6. **Who did what.** "Meera hired Priya" and "Priya hired Meera" both
   pass. So does a swapped range, 10 to 20 vs 20 to 10. Overlap has no
   sense of roles.
7. **Numbers written out.** One to a hundred in words are matched
   ("five posts" is 5, "thirty percent" is checked against 30%).
   "Three thousand rupees" against ₹3,000 is not. Neither are relative
   dates like "next month", and slash dates are read the Indian way,
   so 03/04/2026 is 3 April. Accented names false-flag too: José is not
   Jose yet. Unicode normalisation fixes that one.

## What I'd do next

First, citations: return the exact source span behind each claim so a
person can verify a flag in seconds instead of re-reading the document.
Then an eval set, around 50 labelled cases across grounded, changed
fact, added detail, paraphrase and negation, and tune that 60%
threshold against real cases instead of feel. Only after that would I
try an LLM semantic step, and only keep it if the evals show it beating
overlap. Adding a model call before measuring the baseline is how you
end up paying latency and cost for a worse checker.

## A note on how this was built

I used AI assistance to draft this, then went through it line by line
and kept only what I could defend. The review earned its keep. A few
things my own tests caught before this was fit to submit:

The first version leaned on word overlap for everything, so ₹3,500
passed against a ₹1,999 source. Every other word matched. That's why
numbers, dates and names moved to deterministic checks.

Later passes kept finding the same family of bug. "10%" passed against
"10 users" because the % was being stripped. "$100" passed against
"₹100" because currency symbols were ignored. A changed link,
example.com to example.org, sailed through on overlap. Each one is now
a must-match check with a regression test.

Some bugs ran the other way and false-flagged correct answers, which
matters just as much if people are going to trust the tool. The same
date in a different format failed. "1999.00" didn't match "₹1,999".
"Rs. 999" didn't match "₹999". And the name extractor once flagged the
first word of every sentence as an unknown proper name, so a correct
paraphrase starting "For ₹1,999 monthly..." failed on the name "for".
Sentence starters are exempt now, but a genuinely invented name at the
start of a sentence ("Priya founded...") is still caught.

The last round was about words that quietly change meaning: "only",
"up to 50%", "more than 100", "5 pm" against "5 am", "-5" against "5",
"thirty percent" against a 20% source. All of them passed on overlap.
All of them are checked now.

27 tests, all passing, and the limits above are the ones I couldn't
fix without making the tool bigger than the problem. I'd rather hand
you a small checker with known edges than a long feature list I
haven't verified.
