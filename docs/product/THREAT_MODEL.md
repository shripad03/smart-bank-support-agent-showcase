# Smart Bank Customer Support Agent: Threat Model

| | |
|---|---|
| Version | 1.0 (step 2.2) |
| Status | Approved. Tests the Part B proposal in `ARCHITECTURE.md` against STRIDE. Owner decisions are in section 6. |
| Date | 2026-11-09 |
| Inputs | `ARCHITECTURE.md` Part A and B, `product/KNOWN_ISSUES.md` v3, `product/PRD.md` (D-01 to D-05), `product/ASSUMPTIONS.md` (A-01 to A-23) |
| Next | Step 2.3 decision records (ADR-01 to ADR-10) after this model is approved |

## 1. Scope and assumptions

In scope: the target system in `ARCHITECTURE.md` section 10 (browser clients, API, agent core, retrieval, PostgreSQL with pgvector, model provider, observability). Out of scope for now: the bank platform itself (A-01: it authenticates customers), staff console internals (Phase 8), and deployment hardening (Phase 7, reviewed again then).

Assumptions the threats depend on:
- A-01: the bank platform authenticates customers and issues a signed token. The agent never authenticates.
- A-06: synthetic data only is sent to the model provider. If real data is ever sent, this model must be redone.
- A-16: single-digit concurrent conversations at the start.

## 2. Assets

| Ref | Asset | Why it matters |
|---|---|---|
| AS-1 | Customer account data (balances, transactions, tickets) | Confidentiality; a leak is a privacy incident |
| AS-2 | Conversation text and checkpoints | Contains customer text; retention applies |
| AS-3 | Handoffs and staff queues | Wrong routing or wrong identity misleads staff and customers |
| AS-4 | Trust in customer-visible statements | A false claim ("your money is protected", "a person has been added") is a compliance problem |
| AS-5 | Availability of the support channel | Outages must not flood human queues (REL-3) |
| AS-6 | Credentials (platform signing keys, provider API keys, database credentials) | Compromise gives access to everything above |

## 3. Trust boundaries and entry points

| Ref | Boundary | Untrusted side |
|---|---|---|
| TB-1 | Browser to API | Everything from the client, including any claimed customer id |
| TB-2 | API to agent core | Principal is trusted only after token validation in the API |
| TB-3 | Agent core to model provider | Provider output is untrusted until validated; provider receives customer text |
| TB-4 | Inside prompts | Customer message, history, transaction descriptions, KB text and the pending clarifying question are untrusted data |
| TB-5 | Staff API | Separate role; customers must never reach it |
| TB-6 | Agent core to database | Database is trusted, but rows written from customer text are untrusted when read back into prompts |

## 4. STRIDE analysis

Severity uses the register scale: High (fix before any real use), Medium (before general availability), Low.

### 4.1 Spoofing

| ID | Threat | Boundary | Existing control in the proposal | Gap / required mitigation | Phase | Severity |
|---|---|---|---|---|---|---|
| S-1 | Caller sends another customer's id in the request body | TB-1 | ADR-02: identity from the token, not the body | Reject any body field named `customer_id`. Add a test. | 4 | High (SEC-2) |
| S-2 | Forged or replayed token | TB-1 | Signed token validated in the API | Require `exp`, `aud`, `iss`; reject `alg: none`; short lifetime; key rotation procedure. | 4 | High |
| S-3 | Expired or invalid token downgraded to anonymous | TB-1 | Section 12: rejected with 401, never downgraded | Test that an invalid token returns 401 and reaches no graph code. | 4 | High |
| S-4 | Customer impersonates a staff member | TB-5 | Separate role and endpoints | Staff tokens carry a different audience; customer tokens cannot call staff routes. Test both directions. | 4, 8 | High |
| S-5 | Model claims a verification level it does not have ("identity_verified: true") | TB-3 | Proposal: level copied from the token | Level comes only from the Principal; it is never read from model output. Test with a model that claims otherwise. | 3, 4 | High (SEC-2) |

### 4.2 Tampering

| ID | Threat | Boundary | Existing control | Gap / required mitigation | Phase | Severity |
|---|---|---|---|---|---|---|
| T-1 | Prompt injection through the customer message | TB-4 | Regex screen, router scope, fenced input | The regex has false positives and false negatives (SEC-3). Replace with layered defence (AR-4); measure on a red-team corpus of at least 50 attacks and 50 benign near-misses. | 2 (design), 3 | High |
| T-2 | Indirect injection through transaction descriptions | TB-4 | `json.dumps` in the prompt | `json.dumps` does not escape `<` or `>` (SEC-5). Escape or strip tags before fencing; add a test with a closing tag inside a description. | 3 | Medium |
| T-3 | Injection through the stored clarifying question | TB-4, TB-6 | None | The question is LLM-written and is placed unfenced in the next router prompt (SEC-5). Fence it like other untrusted text, or store only a structured question id. | 3 | Medium |
| T-4 | Injection through rows read back from the database | TB-6 | None | Rows written from customer text are fenced when read into prompts. | 3, 5 | Medium |
| T-5 | Tampering with a handoff record after creation | TB-6 | Proposal: append-only `handoff_events` | Only staff tokens may change status; events are never updated in place. Test that a customer token cannot write to `handoffs`. | 5, 8 | Medium |
| T-6 | Tampering with checkpoints (state restored with forged fields) | TB-6 | Checkpoints written by the library | Restrict database write access to the agent role; validate restored state against the schema. | 5 | Medium |
| T-7 | Tampering with the knowledge base to plant false facts | Supply chain | KB in version control (CR-01) | Require review of KB changes; record the KB hash in every turn record (already in the data model). | 3, 7 | Medium |

### 4.3 Repudiation

| ID | Threat | Boundary | Existing control | Gap / required mitigation | Phase | Severity |
|---|---|---|---|---|---|---|
| R-1 | No record that a security event (injection, third-party request) happened | All | `security_events` table (proposal) | Write the event in the same transaction as the refusal. Test that every refusal has a matching event. | 2 (design), 3, 5 | Medium |
| R-2 | No record of who changed a handoff | TB-5 | Handoff events with actor (proposal) | Store actor id and token subject on every event. | 5, 8 | Medium |
| R-3 | The reply says a handoff exists when the write failed | TB-6 | Proposal: reply only after the write succeeds (AC-21, AC-22) | Test with a failing database write: the customer is told to call the hotline, not that a handoff exists. | 5 | High (REL-2) |

### 4.4 Information disclosure

| ID | Threat | Boundary | Existing control | Gap / required mitigation | Phase | Severity |
|---|---|---|---|---|---|---|
| I-1 | Customer asks for another person's account (SEC-11, D-01) | TB-4 | Tools bound to the session customer | Deterministic check before the model: fixed refusal, security event, no handoff (ADR-08). Test with the brother-account wording. | 2 (design), 3 | Medium |
| I-2 | Output names or quotes another customer | TB-3 | Output guard: ids and full names | First names are not blocked (SEC-6b). Extend the guard, or limit what context a turn can see. | 3 | Medium |
| I-3 | PII in logs, traces and handoffs | Observability | `redact` masks card-like digits and emails | Names, phones, SSNs and addresses are not masked (SEC-7). Redact before writing; apply the same rule to traces (ADR-09). | 2 (design), 6 | High |
| I-4 | Customer text sent to a third-party tracing service | TB-3 | AD-3: default is no | Keep OpenTelemetry only until A-06 is decided. Test that the tracing exporter is not configured to a third party. | 6 | High |
| I-5 | Secrets in code, logs or images (provider key, database password) | Operations | `.env` for development; secrets manager planned | No secret in logs or images; secret scan in CI; the key was pasted in chat and must be rotated (AS-6). | 7 | High |
| I-6 | Model reveals its system prompt or internal labels | TB-4 | Canary string in output guard | Keep the canary check; add prompt-disclosure cases to the red-team corpus. | 3 | Low |
| I-7 | Cross-customer data in shared state (checkpoint or cache keyed only by thread id) | TB-6 | Proposal: threads owned by one principal | Key every lookup by thread and principal; test a second customer resuming another thread. | 5 | High |

### 4.5 Denial of service

| ID | Threat | Boundary | Existing control | Gap / required mitigation | Phase | Severity |
|---|---|---|---|---|---|---|
| D-1 | One customer floods the API and drives up model cost | TB-1 | Proposal: per-customer rate limit before any model call (AC-33) | In-process limiter first; move to PostgreSQL before a second replica. | 4, 8 | Medium (SEC-8) |
| D-2 | Provider outage or rate limit (HTTP 429) floods human queues | TB-3 | Degraded mode (ADR-07) | Cap `SYSTEM_FAILURE` handoffs per thread and per minute; never escalate ordinary customers on an outage (REL-3). | 3 | Medium |
| D-3 | Retry amplification: one message sends up to six requests | TB-3 | Proposal: shared deadline and budget of 3 requests per call | Enforce the budget across the router and the client, not per layer (REL-11). | 3 | Medium |
| D-4 | Very long or repeated input exhausts memory or tokens | TB-1 | 2,000-character cap | Keep the cap; cap history length per prompt (REL-5, OP-4). | 3, 5 | Low |
| D-5 | Database unavailable | TB-6 | Readiness check; "try again" reply | Test that no answer is produced without a checkpoint (AC-34, AC-35). | 5 | Medium |

### 4.6 Elevation of privilege

| ID | Threat | Boundary | Existing control | Gap / required mitigation | Phase | Severity |
|---|---|---|---|---|---|---|
| E-1 | The model is persuaded to call a tool for another customer | TB-4 | Tool has no customer id parameter (closure) | Keep this design. Add a test that no tool schema has an id field. | 3 | High |
| E-2 | Model output triggers a state-changing action | TB-3 | Agent is read-only (PRD, SC-5 deferred) | No write tools until SC-5 is designed with confirmation and audit. Test that the tool list is read-only. | 3 | High |
| E-3 | Staff token used on customer routes, or the reverse | TB-5 | Separate endpoints | Route-level role checks; test both directions. | 4, 8 | High |
| E-4 | A customer reads a closed or another customer's handoff through the status endpoint | TB-1 | Handoff status readable by the owner | Authorise by principal on every read. | 4, 5 | High |

## 5. Summary of required changes to Part B

| Ref | Change proposed to `ARCHITECTURE.md` Part B | Threats addressed |
|---|---|---|
| CH-1 | Principal and tokens: reject body ids; validate `exp`, `aud`, `iss`; separate customer and staff audiences | S-1 to S-4, E-3 |
| CH-2 | Verification level comes only from the Principal; never from model output | S-5 |
| CH-3 | Thread and handoff lookups keyed by thread and principal | I-7, E-4 |
| CH-4 | Reply states a handoff only after its write succeeds | R-3 |
| CH-5 | Redaction applied before logs, traces and handoffs (names, phones, SSNs, addresses) | I-3 |
| CH-6 | Read-only tool list; write tools only after SC-5 design | E-2 |
| CH-7 | Retry budget enforced across router and client | D-3 |
| CH-8 | Cap `SYSTEM_FAILURE` handoffs per thread and per minute | D-2 |

## 6. Owner decisions and open points

| # | Decision | Effect on this model |
|---|---|---|
| 1 | **Access tokens last 15 minutes.** They are renewed silently with a refresh token that lasts one session and is revoked at logout. Signing keys rotate on a fixed schedule, with a documented emergency rotation. | Limits the damage of a stolen access token (S-2, S-3). The customer does not re-authenticate every 15 minutes. |
| 2 | **Staff use a separate identity-provider tenant or realm** with its own issuer and audience, multi-factor sign-in and no self-registration. Customer tokens are rejected by staff routes and staff tokens by customer routes. The customer platform's sign-in is assumption A-01. | Limits the effect of one compromised login (S-4, E-3). |
| 3 | **Conversation text and redacted turn records are kept 90 days.** Handoffs are kept for the period set by the bank's record rules. Any change to a period is recorded with its date. | Gives I-3 and T-6 data a fixed lifetime. CH-5 (redaction before storage) limits how long raw text is held. |
| 4 | **The model provider receives synthetic data only** (A-06). | I-4 and the provider rows stay as rated. Any move to real customer data reopens this model. |

## 7. What this model does not cover

- No penetration test has been run; every mitigation above is a design statement until it has a test.
- The red-team corpus (T-1) and its acceptance numbers are not yet written.
- Denial of service at network level (DDoS) is left to the hosting provider (Phase 7).
- The model does not rate the likelihood of each threat; severity follows the register scale.
