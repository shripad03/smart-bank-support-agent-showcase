# Reference material

Read-only reference for the Smart Bank Customer Support Agent. Nothing here is runnable on its own: the tests import the `agent` and `service` packages, which are maintained in a private repository.

| Path | Purpose |
|---|---|
| `tests/test_queries.json` | The 15 regression scenarios (5 standard, 5 edge case, 5 adversarial) with expected category, expected behaviour and grader notes. |
| `tests/fakes.py` | Scripted stand-in for the chat model and the expected router output for each scenario. Defines what a perfect router would say. |
| `tests/test_graph.py`, `test_phase1_config_kb.py`, `test_tools_policy_guards.py` | The pipeline: configuration and knowledge base, retrieval, customer isolation, policy and guards, and all scenarios through the full graph. |
| `tests/test_handoff_and_policy_boundaries.py`, `test_deposit_safety.py`, `test_hallucination_corpus.py`, `test_spanish.py` | Escalation score boundaries, deposit-safety wording, the invented-figure corpus and Spanish fixed text. |
| `tests/test_redteam.py`, `test_resilience.py`, `test_live_fixes.py`, `test_golden_fixes.py` | Red-team corpus, provider failure and the circuit breaker, and regression tests for failures found on the live model. |
| `tests/test_retrieval_set.py`, `test_embeddings.py`, `test_golden_dataset.py`, `test_golden_scoring.py`, `test_eval_runner.py` | The evaluation sets, their labels and scorers, and semantic retrieval. |
| `tests/test_api.py`, `test_persistence.py`, `pg.py` | The API (sign-in, refresh tokens, streaming, handoff status) and persistence against a real PostgreSQL. |
| `evals/data/` | The labelled evaluation sets: retrieval (60 rows), golden dataset (120 rows), hallucination corpus (50 cases) and red-team corpus (116 rows). |
| `data/knowledge_base.json` | 17 synthetic knowledge-base entries (technical, billing, general). |
| `data/customer_profiles.json` | 10 synthetic customer profiles. |

The suite proves pipeline behaviour, not language-model quality; see [../docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) and [../results/PHASE3_RESULTS.md](../results/PHASE3_RESULTS.md).
