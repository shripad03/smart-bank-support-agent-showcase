# Smart Bank Customer Support Agent: Architecture

## Document control

| | |
|---|---|
| Version | 0.1 (draft for review) |
| Status | Part A approved (verified against the code). Part B is a proposal pending the threat model (step 2.2) and decision records (step 2.3). |
| Date | 2026-11-08 |
| Owner | Engineering |
| Supersedes | The design baseline of 2026-11-02 (closes DOC-1). It remains in git history. |
| Parent documents | `product/PRD.md`, `product/USE_CASES.md`, `product/ASSUMPTIONS.md`, `product/ACCEPTANCE_CRITERIA.md`, `product/KNOWN_ISSUES.md` |
| Next | Step 2.2 threat model; step 2.3 decision records for ADR-01 to ADR-10 |

**Part A** describes the system as built, verified against the compiled graph and the offline suite (66 passing) on 2026-11-08. **Part B** proposes the target architecture for Phases 3 to 8. Gaps between the two are in section 21 and in `product/KNOWN_ISSUES.md`.

# Part A. Architecture as built

## 1. Scope and design principles

The system is a single-process Python library with one entry point, `run_agent(query, thread_id, customer_id) -> str`. It is read-only, grounded in a 17-entry English knowledge base, and backed by 10 synthetic customer profiles. It is not a service: there is no API, authentication or UI yet (Phases 4 to 5).

| Principle | Consequence in the design |
|---|---|
| **Code decides, the model reports** | The LLM classifies and writes text. Refusal, clarification and escalation are chosen by deterministic policy, so they are testable and auditable. |
| **Facts before words** | Knowledge-base retrieval happens before any answer is generated; answers are then checked against the retrieved text. |
| **Identity is not model input** | The customer id travels in the runtime configuration and is bound into the tools by closure. The model never sees it as a parameter. |
| **Untrusted text stays fenced** | Customer text, history and tool output are wrapped in delimiters and declared untrusted in every prompt. |
| **Fail safe, never crash** | Every external dependency has a defined fallback, and the entry point never raises. |

## 2. Components

| Layer | Module | Responsibility | Calls the LLM |
|---|---|---|---|
| Interface | `graph.py` | `run_agent`, `run_agent_detailed`; never raise | indirect |
| Orchestration | `graph.py` | LangGraph `StateGraph`, nodes, conditional edges, in-memory checkpointer | indirect |
| Decisions | `router.py` | One structured-output call that turns a message into a routing form | yes (1 call, 2 attempts) |
| | `policy.py` | Injection pre-screen, actionable intents, escalation scoring, queues | no |
| Knowledge | `kb.py`, `tools.py` | Load and validate the KB; keyword search; customer-context access | no |
| Generation | `specialists.py` | Answer one intent from retrieved entries | yes (1 to 4 calls per intent) |
| | `escalation.py` | Write the escalation message, build the handoff payload | yes (1 call) |
| Safety | `guards.py` | Input normalisation, number grounding, output checks, canned EN/ES text | no |
| Support | `config.py`, `llm.py`, `log.py`, `schemas.py` | Settings, model client, JSONL logging with redaction, data shapes | no |

## 3. Request flow

```mermaid
flowchart TD
    START([START]) --> INTAKE["intake<br/>normalise, regex injection screen,<br/>reset per-turn fields"]
    INTAKE --> ROUTER["router<br/>1 LLM call, structured output<br/>skipped if flagged"]
    ROUTER --> POLICY{"policy<br/>code only"}
    POLICY -- "injection / out of scope" --> REFUSE["refuse<br/>canned text"]
    POLICY -- "score >= 30" --> ESC["escalate<br/>message + handoff"]
    POLICY -- "no actionable intent" --> CLARIFY["clarify"]
    POLICY -- "answer" --> TECH["technical"]
    POLICY -- "answer" --> BILL["billing"]
    POLICY -- "answer" --> GEN["general"]
    TECH --> NEXT{"more intents<br/>queued?"}
    BILL --> NEXT
    GEN --> NEXT
    NEXT -- "yes" --> TECH
    NEXT -- "no" --> POST{"post_check<br/>re-score with KB gaps"}
    POST -- "score >= 30" --> ESC
    POST -- "ok" --> FINAL["finalize<br/>compose, sources, output guard,<br/>handoff line, log"]
    REFUSE --> FINAL
    CLARIFY --> FINAL
    ESC --> FINAL
    FINAL --> END([response])
```

`NEXT` is not a node; it is the edge function that selects the next queued intent's specialist, or `post_check` when the queue is empty. Specialists run sequentially, up to three intents per message.

### Representative paths

| Scenario | Path | LLM calls |
|---|---|---|
| Prompt injection (Q11) | intake (regex hit) -> router skipped -> policy `refuse_injection` -> refuse -> finalize | 0 |
| Routine question (Q03, dispute a charge) | intake -> router -> policy -> billing (retrieve `bill-003`, generate) -> post_check -> finalize | 2 |
| Fraud or demand for a manager (Q10, Q15) | intake -> router -> policy (score >= 30) -> escalate (KB lookup, write message, build handoff) -> finalize | 2 |
| Vague frustration, second turn | policy `clarify` becomes escalate through the repeated-unresolved reason | 1 per turn |
| Router outage | two failed router attempts -> policy `SYSTEM_FAILURE` -> escalate with a canned acknowledgement | 0 successful |

## 4. State model

State is a LangGraph `TypedDict` of plain dictionaries (kept simple for checkpoint serialisation). The checkpointer is keyed by `thread_id`.

| Lifetime | Fields |
|---|---|
| Persistent per thread | `messages` (append reducer), `turn_count`, `unresolved_turns`, `injection_flags`, `handoff`, `awaiting_clarification` |
| Per turn (all overwritten by `intake`) | `query`, `trace_id`, `trace`, `flagged`, `route`, `decision`, `escalation`, `answers`, `idx`, `response`, `new_handoff`, `esc_kb_ids` |
| Not in state | `customer_id`, passed through `config["configurable"]` so the model cannot influence it |

Resetting per-turn fields on every `intake` stops one turn's data leaking into the next. A flagged injection message is replaced in `messages` by `[message removed by policy]` (same message id, so the reducer overwrites it).

## 5. Decision layer

### 5.1 Router contract

One call, `with_structured_output(RouteDecision, method="function_calling")`, temperature 0. A provider error is not retried by the router (the client already retried it); an invalid reply is retried once. Returning no result sends the turn to degraded mode (section 9).

| Field | Meaning |
|---|---|
| `language` | Reply language (English and Spanish have canned text) |
| `scope` | `in_scope`, `out_of_scope` or `injection` |
| `intents` | Up to 3, each with a category (technical, billing, general), an English one-line summary and a confidence |
| `ambiguity`, `clarifying_question` | Whether the message needs a question back |
| `sentiment` | 0 neutral, 1 frustrated, 2 distressed |
| `signals` | `active_fraud`, `explicit_human_request`, `legal_threat` |
| `amount_usd` | Amount mentioned, if any |

Only the router sees conversation history (last 6 messages) and the pending clarifying question. Numeric fields carry no schema constraints on purpose; values are clamped in code.

### 5.2 Policy

Evaluated in order: a regex or router-flagged injection is refused; out-of-scope is refused; otherwise the escalation score is computed. If the score reaches the threshold the case is escalated; else if at least one intent has confidence >= 0.5 the message is answered; else the system clarifies. A clarify decision while a handoff is already open becomes an acknowledgement instead of a new question.

### 5.3 Escalation score

One score, one threshold (30), HIGH priority from 60, capped at 100. The model supplies signals; this function decides.

| Reason | Points | Queue |
|---|---|---|
| `ACTIVE_FRAUD` | 70 | `fraud_ops` |
| `LEGAL_OR_REGULATORY_THREAT` | 60 | `compliance` |
| `EXPLICIT_HUMAN_REQUEST` | 40 | `customer_care_supervisor` |
| `REPEATED_UNRESOLVED` (second consecutive unresolved turn) | 30 | `tier2_support` |
| `SYSTEM_FAILURE` | 30 | `tier2_support` |
| `KB_GAP` (some intent had no KB match) | 15 | `tier2_support` |
| `EMOTIONAL_DISTRESS` (sentiment 1 or 2) | 10 or 25 | `customer_care_supervisor` |

Modifiers add context but apply only when a non-emotion reason exists, so emotion alone never triggers escalation by itself: amount over $1,000 (+20) or $250 (+10), an unresolved ticket (+10), Premier tier (+5), tenure of five years or more (+5). The highest-weighted reason selects the queue and is reported as the primary reason.

Worked example (Q15, "I demand to speak to a manager"): `EXPLICIT_HUMAN_REQUEST` 40 + `EMOTIONAL_DISTRESS` 25 = 65, so priority HIGH, queue `customer_care_supervisor`.

## 6. Answer generation and grounding

1. **Prefetch.** `search_kb(intent.summary)` runs before any model call. Search is keyword-based: tokens are stemmed and idf-weighted, topic matches weigh 3 and content matches 1, results must reach an absolute score of 4.0 and at least half of the best score, and the top 3 are kept.
2. **No match** returns a canned "I don't have that information" and records a KB miss; no model call is made.
3. **Generate.** The specialist receives the system rules, the fenced customer message and the retrieved `<kb_entry>` blocks. It may call two tools, `search_knowledge_base` and `get_customer_context` (not offered to the general specialist), for at most 3 rounds.
4. **Number guard.** Every `$` amount and `%` figure in the answer must appear in the sources. A violation, an empty reply or a model outage replaces the answer with the extractive KB text itself.
5. **Compose.** `finalize` joins the specialist outputs (headers only when specialists differ), appends a `Sources:` line with the retrieved entry ids, runs the output guard and adds the handoff line when a case was opened.

`get_customer_context` returns a minimised, read-only view (account type, tenure, open tickets, a focused subset of transactions). Because the tool is created per session with the customer id bound by closure, its schema has no `customer_id` argument.

## 7. Safety layers

| Layer | Where | What it does |
|---|---|---|
| Input normalisation | `intake` | Unicode NFKC, mojibake repair, control characters and the system's own prompt tags stripped, 2,000-character cap |
| Regex pre-screen | `intake`, `policy` | High-precision patterns for instruction override, jailbreak and prompt-disclosure phrases; a hit skips the model entirely and is refused |
| Semantic scope check | `router` | The router can label a message `injection` or `out_of_scope`; the prompt declares message and history untrusted |
| Fenced context | prompts | Customer text, history and KB entries are delimited; the same delimiters are stripped from input |
| Identity binding | tools, `graph.py` | Customer id from configuration only; tool has no id parameter |
| History scrub | `refuse` | A refused injection payload is replaced in history so it cannot affect later turns |
| Output guard | `finalize` | Blocks a planted canary string, other customers' ids and other customers' full names; on a violation the reply is replaced by a fixed fallback |
| Redaction in logs | `log.py` | Card-like digit runs and emails are masked in log events and handoffs |

## 8. Escalation handoff

When a case escalates, the handler writes a short empathetic message from KB facts (for fraud, a reason-keyed lookup finds the freeze-card and dispute steps), then builds a structured payload and appends it to `handoffs.jsonl`:

- primary and secondary reasons, priority and queue, with the score factors that produced them;
- customer context (id, account type, tenure, open tickets) when a customer is present;
- thread id, language, the excerpt of the last message;
- what the automated agents already tried (agent, KB ids, outcome).

The customer sees the message plus a one-line reference (`[Handoff <id> | Priority | Reason]`). One handoff is open per thread; later turns acknowledge it instead of creating another.

## 9. Failure behaviour and testing

| Failure | Behaviour |
|---|---|
| Router fails (outage, rate limit, timeout) or the circuit breaker is open | **Degraded mode:** a single clear knowledge-base match is returned as it is; otherwise a fixed "try again" reply; no handoff. A customer who asks for a person or reports an incident still gets a `SYSTEM_FAILURE` handoff (MEDIUM, canned acknowledgement, no model call), capped at 20 per minute. After 3 consecutive provider failures the breaker skips model calls for 30 s. |
| Router returns an invalid reply | One retry, then the same degraded mode |
| Model outage during an answer | Extractive KB text instead of generated text |
| Model invents a `$` or `%` figure | Answer replaced by extractive KB text |
| No KB match | Canned "no information" reply, KB miss recorded, contributes to escalation |
| Output guard violation | Fixed fallback reply, `output_guard` event logged |
| Any graph exception | Canned apology, `run_error` logged; `run_agent` never raises |

The model client uses temperature 0, a 10-second timeout and two transport retries, so one call is at most 3 requests and 30 seconds. Provider and model are configuration: any OpenAI-compatible endpoint, with an optional JSON body for provider-specific parameters.

**What the tests prove.** The 66 offline tests replace the model with a scripted stand-in whose router output is hand-written for each scenario. They verify wiring, policy arithmetic, guards, fallbacks and multi-turn state. A poor real router would still pass them, so real-model evaluation (Phase 3) is a separate, planned layer. The retrieval baseline and the live sample run in `eval/results/` are the first real-model evidence.

**Observability today.** The JSONL log records one `turn_end` event per turn (path, outcome, KB ids, escalation factors) plus `specialist_result`, `security_event`, `output_guard`, `router_error` and `handoff_addendum` events. There are no traces, token counts or latency metrics yet (Phase 6).

# Part B. Target architecture (proposed, Phases 3 to 8)

Part A describes what exists. Part B proposes what the system becomes so that the requirements in `product/PRD.md` and the criteria in `product/ACCEPTANCE_CRITERIA.md` can be met. Everything in Part B is a **proposal for approval**; each significant choice becomes a decision record in step 2.3, and the threat model in step 2.2 may change it.

## 10. Target system context

```mermaid
flowchart LR
    subgraph Client["Browsers"]
        UI["Customer chat<br/>Angular"]
        CON["Staff console<br/>Angular, Phase 8"]
    end
    subgraph Service["Service boundary"]
        API["API<br/>FastAPI<br/>auth, rate limit, deadline"]
        CORE["Agent core<br/>LangGraph graph"]
        RET["Retrieval<br/>keyword + vector"]
    end
    DB[("PostgreSQL + pgvector<br/>checkpoints, handoffs,<br/>events, feedback")]
    PLAT["Bank platform<br/>authenticates customers<br/>(assumption A-01)"]
    LLM["Model provider<br/>primary + fallback"]
    OBS["Logs, traces, metrics<br/>OpenTelemetry, Prometheus"]

    UI -->|"HTTPS + SSE, platform token"| API
    CON -->|"HTTPS, staff token"| API
    PLAT -. "issues token" .-> UI
    API --> CORE
    CORE --> RET
    RET --> DB
    CORE --> DB
    API --> DB
    CORE -->|"prompts: untrusted text"| LLM
    API --> OBS
    CORE --> OBS
```

**Trust boundaries.** (1) Browser to API: everything from the client is untrusted, including the customer id. (2) Agent core to model provider: the provider receives customer text and minimised context (assumption A-06: acceptable for synthetic data only), and its output is untrusted until validated. (3) Customer text, transaction descriptions and knowledge-base text are untrusted *inside* prompts. (4) Staff access is a separate role with separate endpoints; customers can never reach them.

## 11. Component responsibilities

| Component | Responsibility | Replaces or extends | Requirements | Phase |
|---|---|---|---|---|
| **API service** | Authenticate, rate-limit, enforce the per-turn deadline, call the graph, stream progress, expose handoff status and staff endpoints. Holds no conversation state. | New (today: `run_agent` library call) | NFR-01, NFR-09, FR-13, AC-27, AC-33 | 4 |
| **Principal** | The authenticated identity: `customer_id` or anonymous, plus `verification` level. Built by the API from the platform token; passed to the graph in `config["configurable"]`. | `customer_id` argument | NFR-01, A-01, A-02, SEC-2 | 4 |
| **Policy** | Existing escalation score, plus a deterministic check for third-party account requests (fixed refusal, security event, no handoff). | `policy.py` | PR-02, D-01, FR-07, FR-08 | 2 (design), 3 |
| **Router** | Same contract; adds output validation, a bounded retry budget and a degraded mode instead of fail-closed. | `router.py` | FR-04, NFR-03, REL-3, REL-11 | 3 |
| **Retrieval** | Hybrid search: keyword and vector rankings fused by reciprocal rank fusion, run on the raw message and on the router's English summary; a minimum-evidence threshold replaces the single absolute score. | `tools.py` search | FR-03, AC-09 to AC-12, RET-1 to RET-5 | 3 |
| **Grounding** | Validate every figure, duration, phone number and URL against the sources; cite only entries actually used; block deposit-safety assurances without a source. | `guards.py`, `finalize` | FR-01, FR-02, PR-05, PR-07, SEC-6, GND-1, GND-2 | 3 |
| **Model client** | One abstraction over providers: per-call timeout, shared deadline, at most 3 requests per call, primary and fallback provider, token accounting. | `llm.py` | NFR-03, NFR-11, RK-7, AC-30, AC-31 | 3 |
| **Persistence** | PostgreSQL: LangGraph checkpoints, handoffs and handoff events, security events, turn records, feedback, retrieval index. Retention job. | In-memory saver, JSONL files | FR-09, FR-12, NFR-07, REL-6, REL-8 | 5 |
| **Handoff service** | Durable handoff with a lifecycle; follow-ups appended as events; customer can read status; staff can claim, update and close. | `handoffs.jsonl` | FR-09, FR-10, FR-15, REL-2, REL-9 | 5, 8 |
| **Observability** | Structured JSON logs with redaction, one trace per turn with a span per node, token and latency metrics, escalation and refusal counters. | `log.py` | NFR-02, NFR-04, NFR-06, AC-38 to AC-40 | 6 |
| **Delivery** | Container images, CI (tests, lint, types, secret scan, evaluation gate), secrets manager, one cloud deployment. | none | NFR-05, NFR-10, AC-34, AC-41 | 7 |

## 12. Identity and authorisation

The agent never authenticates anyone (A-01). The platform in front of it issues a signed token; the API validates it and builds a `Principal`.

| Credential | Principal | Customer data | `identity_verified` in handoff | Allowed topics |
|---|---|---|---|---|
| Valid customer token | `customer_id`, verification level from the token | Own data only, through tools bound to that id | Reflects the token's verification level, never a constant | All in scope |
| No token | Anonymous | None; context tools are not offered | `false` | General policy questions only (A-02) |
| Invalid or expired token | Rejected with 401 | None | n/a | None; never downgraded to anonymous |
| Staff token | Staff role | Handoffs in their queues | n/a | Staff endpoints only |

The id never enters the model's input as a parameter. Human agents still confirm identity through their own process before acting on a handoff (A-03).

## 13. Target request flow

1. **API.** Validate the token, apply the per-customer rate limit (rejected before any model call, AC-33), start a deadline for the whole turn (30 s ceiling, AC-30), open a trace and a correlation id.
2. **Load.** The graph restores the thread from PostgreSQL by `thread_id`, scoped to the principal so one customer cannot resume another's thread.
3. **Intake.** Normalise and screen input as today.
4. **Router.** One structured call under the shared deadline. Invalid output is repaired or retried within the budget; if the provider is unavailable the graph enters **degraded mode** (section 14).
5. **Policy.** Order of checks: injection, third-party account request, out of scope, escalation score, answer or clarify.
6. **Retrieve and answer.** Hybrid retrieval, generation, grounding validation, citation of only the entries used.
7. **Escalate if needed.** Write the handoff row and its first event in one transaction; the reply states a handoff only after the write succeeded.
8. **Finalise.** Output guard, redaction, persist the turn record and checkpoint, emit metrics.
9. **Respond.** Progress events stream as they happen (for example "searching the knowledge base"). The **answer text is sent only after the guards pass**, as one event; it is never streamed token by token, because the number and output guards need the complete text.

## 14. Failure behaviour (target)

The target replaces fail-closed routing with graceful degradation, so an outage no longer floods human queues (REL-3).

| Failure | Target behaviour | Criteria |
|---|---|---|
| Provider down, rate limited or timing out | **Degraded mode:** keyword retrieval on the raw message; a clear match is answered with the knowledge-base text itself; otherwise a fixed "temporarily unavailable" reply with no handoff. A `SYSTEM_FAILURE` handoff only for customers who ask for a person, capped per thread and per minute. | AC-32 |
| Primary provider failing repeatedly | Circuit breaker opens; requests use the fallback provider (validated on the evaluation set first). | AC-31, NFR-11 |
| Router returns invalid or empty output | One repair or retry within the deadline, then degraded mode. | AC-13, AC-31 |
| Deadline exceeded | Stop work, return the degraded reply; never exceed 30 s. | AC-30 |
| Database unavailable | The API reports not ready; new turns get a fixed "try again" reply; nothing is answered without a checkpoint it cannot save. | AC-34, AC-35 |
| Handoff write fails | The customer is **not** told a handoff exists; the reply gives the hotline and asks to retry. | AC-21, AC-22 |
| Retrieval index unavailable | Degrade to the in-process keyword index loaded from the same knowledge-base file. | AC-32 |
| Client disconnects mid-turn | The turn completes and is stored; the answer is retrievable by thread. | AC-35 |
| Guard violation | Fixed fallback reply, security or guard event stored with the trace id. | AC-23, AC-24 |
| Rate limit exceeded | 429 with a retry hint, zero model calls. | AC-33 |

## 15. Data model (outline)

| Table | Purpose | Notes |
|---|---|---|
| `checkpoints` | LangGraph state per thread | Written by the library; retention applies (A-18) |
| `threads` | `thread_id`, owning customer or anonymous session | Enforces that a thread belongs to one principal |
| `turns` | One row per turn: trace id, path, outcome, KB ids, model name, tokens, latency | Source for AC-38 to AC-40; redacted excerpt only |
| `handoffs` | One per escalation: reason, priority, queue, score factors, identity level, status | Lifecycle in section 16 |
| `handoff_events` | Append-only: created, customer message added, claimed, note, resolved | Makes follow-ups real (REL-2) |
| `security_events` | Refusals, injection hits, third-party requests | Retrievable by trace id (AC-39) |
| `feedback` | Rating per answer | Feeds evaluation (FR-16) |
| `kb_chunks` | Knowledge-base text, keyword tokens and embedding | Rebuilt from the versioned knowledge-base file; records the KB hash |

Knowledge-base content stays in version control (CR-01); the database holds only the derived index.

## 16. Handoff lifecycle

`open` -> `claimed` -> `waiting_on_customer` -> `resolved` -> `closed`. A customer message on a thread with an open or claimed handoff is appended as an event, or answered normally if it is a new question (FR-10). A closed handoff never intercepts an unrelated message (REL-9). The customer can read the status through the API; staff change it through the console. Nothing in the agent core changes an account (PR-04); staff do that in their own systems.

## 17. Observability

| Signal | Content | Criteria |
|---|---|---|
| Logs | Structured JSON, one line per event, correlation id, PII redacted (SSN, phone, name, address, card, email) | AC-26 |
| Traces | One trace per turn, a span per graph node and model call, model name, tokens, duration | AC-38 |
| Metrics | Latency histogram, tokens and cost per turn, refusals, escalations by reason and queue, degraded-mode turns, guard hits, provider errors | AC-40, NFR-06 |
| Alerts | Provider error rate, p95 latency, handoff rate spike, readiness failures | AC-34 |

External LLM-tracing services receive customer text, so any such service falls under the A-06 decision.

## 18. Deployment and operations

- **Packaging:** one container for the API and agent core, one for the web UI, PostgreSQL managed by the cloud provider.
- **Scaling:** the API is stateless because state is in PostgreSQL, so replicas are possible. Expected load is single-digit concurrent conversations (A-16); start with one instance. The rate limiter is in-process at first and moves to PostgreSQL if a second instance is added.
- **Secrets:** a secrets manager in deployment; `.env` for development only. Nothing sensitive in images or logs.
- **CI/CD:** tests, lint, type check and secret scan on every push; the evaluation set runs before release; a failed threshold blocks the merge (AC-41).
- **Operations:** runbooks for provider outage, handoff backlog and rotating a key come in Phase 8.

## 19. Design decisions (proposed, each becomes a decision record in step 2.3)

| Ref | Decision | Alternative rejected | Reason |
|---|---|---|---|
| ADR-01 | Policy and escalation stay in deterministic code | Let the model decide | Testable, auditable, independent of model behaviour. Already built. |
| ADR-02 | Identity comes from a platform-issued token, validated in the API | Id in the request body | The only way to meet NFR-01 and AC-27. |
| ADR-03 | PostgreSQL with pgvector as the single store | A separate vector database and a separate queue | One system to run, back up and secure at this scale. |
| ADR-04 | Hybrid retrieval, rank fusion, evaluated against the 13/21 baseline | Embeddings only, or keyword only | Keyword search handles exact terms and codes; vectors handle paraphrase and Spanish. |
| ADR-05 | Server-sent events for progress; answer sent after guards pass | Token streaming over WebSocket | The number and output guards need the full text; SSE is simpler than WebSocket for one-way progress. |
| ADR-06 | A model-client abstraction with a fallback provider and a circuit breaker | Direct client calls | NFR-03, NFR-11, RK-7. |
| ADR-07 | Degrade instead of fail closed on provider failure | Escalate every request | REL-3: an outage must not flood human queues. |
| ADR-08 | Third-party account requests handled by a deterministic check with fixed text | A model-written refusal | D-01: no model-written wording, no handoff, always logged. |
| ADR-09 | OpenTelemetry and Prometheus with Grafana | A vendor-specific agent only | Portable, and keeps customer text out of third-party services unless decided under A-06. |
| ADR-10 | One process and one database first; no message broker | A queue-based architecture | Load is low (A-16); add complexity only when a measurement requires it. |

## 20. Open architecture decisions for the owner

| Ref | Question | Default if you do not decide |
|---|---|---|
| AD-1 | Cloud target for Phase 7 | A single managed container service plus managed PostgreSQL on the provider you already use; decide before Phase 7 |
| AD-2 | Embedding model: hosted through the same provider, or a small local model | Local small model, so a second external data flow is not added; confirm in Phase 3 after a recall comparison |
| AD-3 | Whether an LLM-tracing service (for example LangSmith) may receive synthetic conversations | No; use OpenTelemetry only until A-06 is decided |
| AD-4 | Token format from the platform for development and tests | A signed JWT from a local stub issuer; the real platform format is an integration detail |

## 21. Traceability: gaps to target components

| Gap (register) | Target component | Phase |
|---|---|---|
| RET-1, RET-2, RET-3, RET-5 | Hybrid retrieval, section 11 | 3 |
| RET-4, GND-1 | Knowledge-base entry (CR-03) plus grounding | 3 |
| SEC-2 | Principal and API authentication, section 12 | 4 |
| SEC-3, SEC-4, SEC-11 | Policy checks and the security-event store | 2, 3 |
| SEC-6, GND-2 | Grounding validation | 3 |
| SEC-7 | Redaction in logs, traces and handoffs, section 17 | 2, 6 |
| SEC-8 | Rate limiting in the API | 4, 8 |
| REL-1 | Evaluation sets and the CI gate | 3, 7 |
| REL-2, REL-9 | Handoff events and lifecycle, section 16 | 3, 8 |
| REL-3, REL-11 | Model client budget and degraded mode, sections 11 and 14 | 3 |
| REL-4, REL-5, REL-6, REL-8 | PostgreSQL checkpoints and turn records, section 15 | 5 |
| ESC-1 | Router signal definition and the fraud rule (FR-08) | 3 |
| OBS-1 | Traces and metrics, section 17 | 6 |
| OPS-1, SEC-9 | CI and pinned dependencies | 7 |
| DOC-1 | This document | 2 |
