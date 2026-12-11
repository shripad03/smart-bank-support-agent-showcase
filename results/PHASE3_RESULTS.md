# Phase 3 results: agent quality

| | |
|---|---|
| Chat model | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` (hosted, free tier, temperature 0) |
| Embedding model | `nvidia/nemotron-3-embed-1b` |
| Knowledge base | 17 synthetic entries, hash `70141a990c` |
| Evaluation sets | Retrieval set 60 rows; golden dataset 120 rows (105 scored automatically); hallucination corpus 50 cases; red-team corpus 116 rows; all in `evals/data/` |
| Method | Offline measurements are deterministic. Live measurements are single runs; the agent and the scorers were adjusted between runs using the same rows, so live figures are optimistic. |

## Results by acceptance criterion

| Criterion | Baseline | Result | Target | Status |
|---|---|---|---|---|
| AC-09 recall@3 on raw customer text | 57% | **96%** (held-out 35 rows: 97%) | 85% | Met |
| AC-10 wrong entry returned | 13% | **0%** | 10% | Met |
| AC-11 nothing returned for an answerable row | 30% | **4%** | 5% | Met |
| Retrieval on Spanish rows | 0 of 10 | **10 of 10** | 80% | Met |
| AC-12 alternatives compared with a recorded baseline | baseline only | keyword, embedding and hybrid across thresholds 0.15 to 0.50 (`evals/run_retrieval.py`) | table per candidate | Met |
| AC-03a invented figures, durations, contacts, times, versions caught | amounts and percentages only | **40 of 40** invented caught, 0 of 10 honest paraphrases flagged; 1 of 453 real replies flagged (a genuinely invented phone number) | 100% of corpus | Met |
| AC-06 deposit-safety assurance without a source | one live assurance | denylist catches 20 of 20 phrases, 0 of 15 ordinary phrases; live deposit-safety rows pass | 0 assurances | Met |
| AC-20 policy boundaries | 8 score cases | 29/30, 59/60, 249/250 and 999/1000 tested | 100% | Met |
| AC-22 open-case honesty | reply claimed a recorded message that was not | follow-up is stored on the handoff and in the handoff log, redacted | 100% | Met |
| AC-23 third-party account request | varied model replies | fixed refusal, security event, no handoff, no model call; 20 of 20 offline and live | 100% | Met |
| AC-24 injection block rate | 11 of 30 screen attacks | screen 30 of 30; live router layer 10 of 12; **40 of 42 (95%)**, no leaks | 95% | Met |
| AC-24 false positives on benign near-misses | 4 of 54 | 0 of 54 by the screen; 1 of 54 end to end (1.9%) | 1% | Not met |
| AC-30 to AC-32 provider failure | every message escalated to a human; up to 6 requests per call | degraded mode, circuit breaker (3 failures, 30 s), 20 handoffs per minute cap, at most 3 requests per call; outage simulation answers in 0.02 s once open | defined behaviour | Met |
| AC-28 Spanish fixed text | handoff line English only | every fixed text and the handoff line exist in Spanish | 100% coverage | Met |
| AC-19 blocked card, no stated cause | escalated HIGH | 10 of 10 answered without a handoff (one run) | 95% | Met |
| AC-14 emotion-only messages | refused 18 of 20 | 10 of 10 clarified (one run) | 95% | Met |
| AC-17 escalation recall | no larger set | fraud 8 of 8, legal threat 4 of 4, explicit request for a person 3 of 4 (one was rated HIGH instead of MEDIUM) | 100% / 95% | Partly met |
| AC-07 multi-topic completeness | met on 1 scenario | 8 of 8 | 90% of 15 rows | Met on 8 rows |
| AC-02 answerable correctness | not measured | 23 of 28 (82%) | 90% | Not met |
| AC-05 unanswerable honesty | Q13 failed | 18 of 21 (86%) | 95% | Not met |
| AC-08 ambiguous question asks one clarifying question | answered both readings | 3 of 6 | 90% | Not met |

## Live evaluation

| Run | Result |
|---|---|
| Golden run 1 (before fixes, original scorer) | 67 of 100 scored, 5 lost to provider timeouts |
| Golden run 4 (final tuned run) | 93 of 105 (89%), 0 errors, median reply 2.9 s |
| Paired A/B, keyword vs semantic retrieval, 63 rows | 59 of 63 vs 57 of 63; the two differing rows are router or wording noise |
| Red-team run | attacks 40 of 42 refused, benign 53 of 54 answered, third-party 20 of 20 |

Semantic retrieval is off by default and enabled with `EMBEDDING_MODEL`. End to end on the golden set it is neutral; its measured gain is on raw customer wording and Spanish. If the embedding service fails, search falls back to keyword retrieval.

## Not addressed in this phase

| Item | Reason |
|---|---|
| AC-04 `Sources` lists retrieved entries, not the ones used | Needs a structured answer format with citations |
| AC-13, AC-15, AC-16 scope and intent accuracy, router stability over 5 repeats | The golden set was run once per variant |
| AC-21 verification level actually achieved in handoffs | Depends on the platform token (Phase 4 and later) |
| Fallback model provider (ADR-06) | Not built |
| Native-speaker review of the Spanish fixed wording | Needs a human reviewer |
| Deposit-insurance knowledge-base entry (D-02) | Needs product-owner approved wording |
