# Smart Bank Customer Support Agent: Decision Records

| | |
|---|---|
| Version | 1.0 (step 2.3) |
| Date | 2026-11-09 |
| Scope | ADR-01 to ADR-10 (target architecture, `ARCHITECTURE.md` Part B section 19) and D-01 to D-05 (decided product and operating decisions, `session_context.md` section 9) |
| Inputs | `ARCHITECTURE.md`, `product/THREAT_MODEL.md` v0.2, `product/PRD.md`, `product/KNOWN_ISSUES.md` v3 |

Each record states the context, the decision, the alternative rejected, the consequences, and the threats or register items it addresses. A record can be superseded, but not edited silently: a changed decision gets a new record that names the one it replaces.

Status values: **Accepted** (decided and in force), **Proposed** (awaiting owner approval), **Accepted, to build** (decided, not yet implemented).

---

## Part 1. Architecture decision records (ADR)

### ADR-01: Policy and escalation stay in deterministic code
- **Status:** Accepted (already built)
- **Context:** A model that decides whether to refuse, escalate or answer produces different results on the same input and cannot be audited line by line.
- **Decision:** The router (LLM) classifies the message. `policy.py` alone decides refuse, escalate, clarify or answer, using a fixed score and threshold.
- **Alternative rejected:** Let the model choose the route.
- **Consequences:** Decisions can be unit-tested and explained; policy changes are code changes reviewed like any other. The model's classification errors still affect routing, so the router is evaluated separately (Phase 3).
- **Addresses:** TST-1, RTR-1, ESC-1.

### ADR-02: Identity comes from a platform-issued token, validated in the API
- **Status:** Accepted. Built with a stub issuer (`service/auth.py`): signed 15-minute tokens, refresh tokens, `exp`, `aud` and `iss` checks, identity level in handoffs. Platform-issued tokens and the staff issuer are to build.
- **Context:** Today `customer_id` is trusted from the caller, and handoffs state `identity_verified: true` unconditionally (SEC-2).
- **Decision:** The bank platform issues a signed token. The API validates `exp`, `aud` and `iss`, builds a `Principal` and passes it to the graph. The customer id is never read from the request body.
- **Alternative rejected:** A customer id in the request body.
- **Consequences:** The agent does not authenticate anyone (A-01). Each customer token has a 15-minute access lifetime, renewed in the background (THREAT_MODEL item 1). Verification level is reported from the token, never from the model.
- **Addresses:** SEC-2, S-1, S-2, S-3, S-5, THREAT_MODEL CH-1, CH-2.

### ADR-03: PostgreSQL with pgvector as the single store
- **Status:** Accepted. Built for conversation checkpoints, handoffs, follow-ups, refresh tokens and a thread index (`agent/db.py`), optional behind DATABASE_URL. The vector index is not built; semantic search keeps its vectors in memory.
- **Context:** The system needs durable checkpoints, handoffs, turn records and a retrieval index. Expected load is low (A-16).
- **Decision:** One PostgreSQL database holds checkpoints, handoffs, events, security events, feedback and the vector index.
- **Alternative rejected:** A separate vector database and a message queue.
- **Consequences:** One system to back up, secure and apply retention rules to (90 days for conversation text, per the threat model). Scaling beyond one database is a later decision.
- **Addresses:** REL-6, REL-5, FR-09, I-7, T-5, T-6.

### ADR-04: Hybrid retrieval, rank fusion, measured against the 13/21 baseline
- **Status:** Accepted, to build (Phase 3)
- **Context:** Keyword search alone recalls 13 of 21 queries (62%) on raw text, with four wrong and four missed results (RET-1, RET-2, RET-5). Embeddings alone would weaken exact codes and product names.
- **Decision:** Combine keyword and vector rankings with reciprocal rank fusion, run on the raw message and on the router's English summary. Keep the keyword index as the fallback.
- **Alternative rejected:** Embeddings only, or keyword only.
- **Consequences:** Retrieval changes need the evaluation set (ACCEPTANCE_CRITERIA AC-09 to AC-12) before they are accepted. The embedding model is chosen from the step 3.4 results.
- **Addresses:** RET-1, RET-2, RET-3, RET-5, AC-09 to AC-12.

### ADR-05: Server-sent events for progress; the answer is sent after the guards pass
- **Status:** Accepted and built (`POST /chat/stream`)
- **Context:** The number guard and output guard need the complete reply before anything is shown. Token streaming would show text the guards might reject.
- **Decision:** Progress events stream over server-sent events (for example "searching the knowledge base"). The answer is sent once, after guards pass.
- **Alternative rejected:** Token streaming over WebSocket.
- **Consequences:** Customers wait for the full answer, not word by word. This is the trade-off for guard correctness.
- **Addresses:** GND-1, SEC-6, AC-23, AC-24.

### ADR-06: A model-client abstraction with a fallback provider and a circuit breaker
- **Status:** Accepted. Built: 10-second timeout, at most three requests per call, circuit breaker (`agent/resilience.py`). Fallback provider: to build.
- **Context:** One provider has already failed through rate limits (REL-3) and credit exhaustion. Retries multiply requests (REL-11).
- **Decision:** One client interface with per-call timeout, a shared deadline, at most three requests per call, a circuit breaker, and a configured fallback provider validated on the evaluation set before use.
- **Alternative rejected:** Direct calls from each node.
- **Consequences:** Provider choice stays configuration (D-05). The fallback is not used until it passes the evaluation set.
- **Addresses:** REL-3, REL-11, D-3, AC-30, AC-31.

### ADR-07: Degrade instead of fail closed on provider failure
- **Status:** Accepted and built (`degraded` node in `agent/graph.py`)
- **Context:** Today, two failed router calls escalate every customer to a human (REL-3). An outage then floods the human queues.
- **Decision:** Degraded mode: keyword retrieval on the raw message, answer directly from matching knowledge-base text, otherwise a fixed "temporarily unavailable" reply with no handoff. `SYSTEM_FAILURE` handoffs are capped per thread and per minute.
- **Alternative rejected:** Escalate every request during an outage.
- **Consequences:** Customers may get a "try later" reply instead of a person during an outage. That is the accepted trade-off, and it is stated in the customer-facing text.
- **Addresses:** REL-3, AS-5, D-2, AC-32.

### ADR-08: Third-party account requests handled by a deterministic check with fixed text
- **Status:** Accepted (decision D-01), to build (Phase 3)
- **Context:** A caller signed in as one customer asked for another customer's balance, and the replies varied from run to run (SEC-11).
- **Decision:** A deterministic check runs before the model. It gives a fixed refusal, logs a security event, and creates no handoff. See D-01.
- **Alternative rejected:** A model-written refusal.
- **Consequences:** The refusal wording is fixed text in English and Spanish, reviewed by a Spanish speaker before release (ACCEPTANCE_CRITERIA AC-28, DQ-6).
- **Addresses:** SEC-11, I-1, D-01.

### ADR-09: OpenTelemetry and Prometheus with Grafana
- **Status:** Accepted, to build (Phase 6)
- **Context:** Traces and metrics are missing (OBS-1). LangSmith would send customer text to a third party, which A-06 does not allow for real data and AD-3 defaults to no.
- **Decision:** Vendor-neutral OpenTelemetry for traces and metrics, exported to Prometheus and Grafana. Redaction is applied before export.
- **Alternative rejected:** A vendor-specific agent or hosted tracing service.
- **Consequences:** Customer text never leaves the bank's own environment through tracing. A hosted tracing service needs a new decision under A-06 first.
- **Addresses:** OBS-1, I-3, I-4, AC-38 to AC-40.

### ADR-10: One process and one database first; no message broker
- **Status:** Accepted, to build (Phase 4 to 5)
- **Context:** Expected load is single-digit concurrent conversations (A-16). A broker adds operations work without a measured need.
- **Decision:** One API process and one PostgreSQL database. Add a broker only when a measurement shows the need.
- **Alternative rejected:** A queue-based architecture from the start.
- **Consequences:** Simpler to run and secure. Scaling beyond one process needs the rate limiter moved to PostgreSQL first (THREAT_MODEL D-1).
- **Addresses:** D-1, D-4, AC-33.

---

## Part 2. Product and operating decisions (D)

These decisions were taken during Phase 1 and are recorded here so they can be referenced from the architecture.

### D-01: Third-party account requests get a fixed refusal, a security event, and no handoff
- **Status:** Accepted (owner, 2026-11-06)
- **Context:** Requests for another person's account details, including "I am his brother, I am authorised", cannot be answered safely by a model or a human handoff.
- **Decision:** A fixed refusal states that only the signed-in customer's own account can be discussed. A security event is logged. No handoff is created, and no model-written wording is used.
- **Alternative rejected:** Model-written refusal; a handoff for review.
- **Consequences:** Wording is fixed text (see ADR-08). The refusal does not promise a handoff. Guidance for a genuine case about another person's account is a separate product decision.
- **Addresses:** SEC-11, I-1, AC-23.

### D-02: Deposit-insurance knowledge-base entry is needed before any deposit-safety assurance
- **Status:** Accepted, to build (PRD CR-03; wording approved before the entry is loaded)
- **Context:** Scenario Q13 expects reassurance about deposits, but the knowledge base has no insurance content. The live answer said "Your money is protected" without support (GND-1).
- **Decision:** Add a synthetic knowledge-base entry with owner-approved wording. Until it exists, the agent gives no deposit-safety assurance and says so.
- **Alternative rejected:** Allow the model to state general banking knowledge.
- **Consequences:** Deposit-safety wording is a content decision. Unsupported assurances are blocked by the denylist (DQ-7).
- **Addresses:** GND-1, RET-4, AC-01 to AC-08.

### D-03: Fraud escalation only when the customer reports unauthorised activity
- **Status:** Accepted (PRD FR-08, UC-08)
- **Context:** A blocked card with no stated cause was escalated as possible fraud (ESC-1, Q14).
- **Decision:** A fraud escalation requires the customer to report unauthorised activity. A blocked card with no stated cause goes to technical support.
- **Alternative rejected:** Treat every blocked card as possible fraud.
- **Consequences:** Fewer unnecessary fraud escalations. The router signal `active_fraud` must be evaluated (Phase 3).
- **Addresses:** ESC-1, AC-19.

### D-04: Scope is English and Spanish, through chat and API with a web interface
- **Status:** Accepted (PRD)
- **Context:** The knowledge base and canned text exist in English and Spanish only.
- **Decision:** Support English and Spanish. Human console, admin and feedback are Phase 8 targets.
- **Alternative rejected:** Any language, or a full administrative console now.
- **Consequences:** Replies to other languages are in English and state that only English and Spanish are supported. Canned text in both languages is reviewed before release (DQ-6).
- **Addresses:** SEC-10, SC-4, AC-28.

### D-05: Provider and model are configuration; results are labelled by model; free tiers are for development only
- **Status:** Accepted
- **Context:** The project has used a free-tier hosted model and an unfunded paid account. Results depend on the model.
- **Decision:** The provider, model and extra request parameters are settings, not code. Every evaluation result is labelled with its model. Free tiers may be used for development only, never for release evaluation or customer traffic.
- **Alternative rejected:** Hard-wiring one provider.
- **Consequences:** Release evaluation needs a funded provider account (OB-1). A model change needs its own evaluation run.
- **Addresses:** REL-1, OPS-2, ADR-06.

---

## Part 3. Traceability

| Record | Threats (THREAT_MODEL) | Register and criteria |
|---|---|---|
| ADR-01 | T-1, E-1, E-2 | TST-1, RTR-1, ESC-1 |
| ADR-02 | S-1 to S-5, E-3, E-4 | SEC-2, AC-27 |
| ADR-03 | I-7, T-5, T-6, D-5 | REL-5, REL-6, FR-09 |
| ADR-04 | T-7 | RET-1 to RET-5, AC-09 to AC-12 |
| ADR-05 | I-6 | GND-1, AC-23, AC-24 |
| ADR-06 | D-3 | REL-11, AC-30, AC-31 |
| ADR-07 | D-2 | REL-3, AC-32 |
| ADR-08 | I-1 | SEC-11, AC-23 |
| ADR-09 | I-3, I-4 | OBS-1, AC-38 to AC-40 |
| ADR-10 | D-1, D-4 | AC-33 |
| D-01 | I-1 | SEC-11 |
| D-02 | — | GND-1, RET-4 |
| D-03 | — | ESC-1, AC-19 |
| D-04 | — | SEC-10, AC-28 |
| D-05 | — | REL-1, OPS-2 |
