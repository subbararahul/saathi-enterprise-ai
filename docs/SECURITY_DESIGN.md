# Saathi Enterprise AI — Security Design

## 1. Security objectives and scope

Saathi is a local enterprise AI portfolio prototype using fictional employee and policy data. It demonstrates defense in depth across user authentication, role-scoped retrieval, authenticated MCP tools, human-confirmed state changes and auditability.

This document describes the implemented controls and residual risks. It is not a security audit, a compliance statement, or an assurance that the application is safe for public production deployment.

## 2. Trust boundaries

```mermaid
flowchart TD
    U["Untrusted user input / browser request"] --> WEB["Web or CLI security boundary"]
    WEB --> SESSION["Authenticated session and authorization"]
    SESSION --> RAG["Authorized document retrieval"]
    DOC["Untrusted document content and payloads"] --> RAG
    RAG --> LLM["Untrusted generated model output"]
    LLM --> VERIFY["Evidence and sensitive-data checks"]
    SESSION --> TOOLS["Local MCP server validation boundary"]
    TOOLS --> DB[("Trusted local business data")]
    SESSION --> AUDIT[("Structured audit records")]
    TOOLS --> AUDIT
    VERIFY --> AUDIT
    AUDIT --> VIEW["Explicitly authorized audit viewer"]
```

User input, uploaded/indexed text, returned document payloads and model output are not treated as authority. The application derives authorization from sessions, trusted document metadata and backend resource relationships.

The local operating system, process boundaries and database files are assumed to be controlled by the operator. Access to the underlying files can bypass application-layer controls.

## 3. Identity and session controls

- `auth.py` verifies passwords against salted scrypt hashes. Password entry is interactive; passwords are not intended to be stored in source or audit records.
- `login_throttle.py` maintains persistent failed-login counters and temporary lockouts.
- `session_manager.py` generates random opaque session tokens, hashes stored tokens, checks expiry and supports revocation. The normal session lifetime is 30 minutes.
- `session_context.py` binds authenticated identity to the current execution context, supports isolated temporary scopes, and clears invalid or ended sessions.
- MCP requests validate the session independently of the frontend and check that the claimed actor matches the authenticated employee.
- A UUID used for audit tracing cannot authenticate a request.

A successful login does not grant unrestricted access to documents, employee records, manager actions or audit data. Each service is responsible for checking the relevant permissions.

## 4. Authorization model

| Capability | Employee | Manager | HR |
|---|---|---|---|
| Own leave balance and employee self-service | Yes | Yes | Yes |
| Retrieve other employee HR records | No | Authorized direct reports | Within explicit HR backend permissions |
| Shared internal policy documents | Yes | Yes | Yes |
| Manager-restricted policy documents | No | Yes | No |
| HR-restricted policy documents | No | No | Yes |
| Approve/reject eligible employee leave | No | Authorized direct reports, after confirmation | Not granted by HR role alone |
| Security Centre | No | No | Explicitly authorized HR account only |

This matrix describes the intended prototype roles. The canonical checks are in the backend ACL, session, HR tool and audit-viewer modules, not the visibility of navigation items.

Document ACL decisions are based on the trusted registry as well as stored metadata. A forged role list in a retrieved payload is not sufficient to authorize disclosure. Filtering is applied during retrieval and checked again before context is passed to the model.

## 5. Threat-to-control mapping

| Threat / failure scenario | Implemented mitigation | Remaining risk |
|---|---|---|
| Password guessing | Salted password hashes, login throttling, generic login failures | No MFA or enterprise identity provider; local account lockouts can affect availability |
| Session impersonation or reuse after logout | Random opaque token, hashed storage, expiry, revocation and actor matching | Tokens remain bearer credentials; stolen valid tokens can be used until expiry or revocation |
| Cross-user session leakage | Context-local session binding and cleanup, identity revalidation | Must be revisited for distributed workers and external session stores |
| Unauthorized policy retrieval | Trusted source registry, query-time role filter, post-retrieval ACL checks | Incorrectly classified or compromised source documents can still expose data |
| Direct or indirect prompt injection | Input rules, document scanning, instructions separating documents from authority, output validation | Pattern-based detection is bypassable; not a comprehensive injection defense |
| Fabricated evidence | Strict schema, approved source membership and exact quote validation | A valid quote can be irrelevant, incomplete or misleading outside its context |
| Sensitive-data disclosure | Input, document and output screening; predefined audit fields | Pattern matching does not provide comprehensive data loss prevention |
| Cross-employee HR access | Authenticated actor and target checks in MCP/backend tools, direct-report relationships | Correctness depends on the trusted employee directory and backend authorization |
| Unconfirmed leave submission or approval | Preview, explicit human confirmation, short-lived web tickets, revalidation before writing | Confirmation currently lives within the trusted client/workflow architecture; not a cryptographically independent approval protocol |
| Duplicate or stale decisions | Single-use confirmation tickets, fresh preview checks, transactional state and balance checks | In-memory ticket state is not a durable multi-process idempotency system |
| Excessive request volume | Persistent per-employee rate limiter (10 requests per minute in the prototype) | Not an infrastructure-level denial-of-service defense |
| Browser cross-site request forgery | CSRF validation on POST operations, POST-only state changes, SameSite cookies | Local HTTP configuration is unsuitable for an exposed production service |
| Audit service failure | Explicit initial/pre-write audit checks, controlled errors, honest handling of known or uncertain write outcomes | Separate audit/business databases are not one crash-atomic transaction |
| Unauthorized audit access | Restricted audit-view permission, read-only report queries, auditing of viewer activity | Local filesystem operators can potentially read or modify the database |
| Accidental secret publication | Explicit source export, excluded database/credential/generated files, preliminary source pattern review | Repository contents, test fixtures and screenshots still require human review |

## 6. Secure state-changing workflow

```mermaid
flowchart TD
    START["Authenticated and authorized request"] --> PRE["Generate validated preview"]
    PRE --> PAUSE["Pause for human confirmation"]
    PAUSE --> DECISION{"Confirmed?"}
    DECISION -->|No| CANCEL["Cancel and audit; no write"]
    DECISION -->|Yes| CHECK{"Session, role, resource and preview still valid?"}
    CHECK -->|No| DENY["Deny; no write"]
    CHECK -->|Yes| AUD{"Required pre-write audit available?"}
    AUD -->|No| DENY
    AUD -->|Yes| TX["Execute checked database transaction"]
    TX --> POST{"Final outcome recorded?"}
    POST -->|Yes| DONE["Return known outcome"]
    POST -->|No| WARN["Return controlled warning or uncertain outcome; verify status before retry"]
```

The leave submission workflow inserts pending requests without immediate deduction. The manager approval workflow performs a fresh authorization and balance check and updates request status and balance within a company database transaction. Rejection does not deduct leave.

The model is not given direct write access to the HR database. A trace ID or a user-supplied employee ID does not authorize an operation.

## 7. Local web protections

The Flask application is configured for loopback development use.

- Opaque authentication cookie: HttpOnly and SameSite=Strict.
- Separate signed session state used for CSRF protection.
- CSRF token comparison on POST requests; logout and write actions require POST.
- Session isolation using request-local context and cleanup.
- Request body size limit and trusted loopback hosts.
- Security headers including no-store caching, clickjacking protection, MIME-sniffing protection and Content Security Policy.

Cookie Secure flags are disabled for the local HTTP development environment, and the Flask secret key is generated per process. These settings must not be reused as a public production deployment configuration.

## 8. Audit design and data minimization

The audit store records predefined event types and outcomes, UTC timestamps, trace IDs, actor and subject identifiers, optional resource IDs, and controlled reason values. It rejects arbitrary event categories and free-form reason values.

Examples include login attempts, session events, input/output guardrail decisions, rate limiting, RAG query outcomes, HR balance access, leave previews, confirmations, submissions, tracking and manager reviews.

The audit viewer restricts access and supports summary, recent activity, incident filtering and trace investigation. A reported incident count represents qualifying audit events, not necessarily distinct threat campaigns. The audit viewer itself records its activity.

The intended logging design excludes plaintext passwords, raw session tokens and arbitrary request/response text. Audit rows can still contain employee identifiers and operational metadata; they should not be published and require protection appropriate to their sensitivity.

Local SQLite logging does not provide independent tamper evidence, immutable retention or cross-database crash atomicity.

## 9. Testing and demonstrated evidence

On December 26, 2026, the exported portfolio passed the complete 298-test unittest suite in an independent Python 3.12.10 virtual environment on Windows.

Representative test coverage includes:

- Invalid credentials, temporary lockouts, session expiry, revocation and context isolation.
- Cross-role document access, forged document metadata, missing sessions and malicious content rejection.
- Fabricated evidence, invalid JSON, unknown sources and sensitive-output handling.
- Authenticated MCP identity, access denial and trace propagation.
- Leave and review preview/confirmation, duplicate confirmations, mismatched identities, authorization changes and audit failures.
- POST and CSRF enforcement, restricted routes and session isolation.
- Restricted audit queries, report validation, audit failure and expiration handling.

Live demonstrations separately verified approved leave transactions and corresponding balance changes, chronological trace investigation, and a reset in an isolated local demo environment. Automated tests include mocked dependencies, and passing the test suite does not establish complete coverage, formal security assurance or production readiness.

## 10. Deployment and publication checklist

### Before publishing source

- [ ] Review all credential-like test fixtures and confirm they are synthetic.
- [ ] Inspect fictional policy files and screenshots for private data.
- [ ] Exclude authentication, business, audit and rate-limit databases and SQLite sidecars.
- [ ] Exclude local vector storage, virtual environments, backup folders, logs and secret-bearing configuration.
- [ ] Review the actual staged Git file list before committing or pushing.
- [ ] Verify a fresh installation using the documented setup and test commands.

### Before a production deployment

- [ ] Create and assess a formal threat model; commission security review and adversarial testing.
- [ ] Integrate an enterprise identity provider, stronger authentication and lifecycle management.
- [ ] Use HTTPS, securely managed stable secrets and appropriate production cookie settings.
- [ ] Replace in-memory approvals and checkpoints with durable, session-bound, atomic workflow state.
- [ ] Harden MCP transport and authorization for a distributed deployment.
- [ ] Adopt protected database access, encryption and backup/restore policies as appropriate.
- [ ] Establish independent, tamper-evident audit retention, monitoring and incident response.
- [ ] Validate availability, concurrency, privacy, recovery, and relevant legal/compliance obligations.

The production checklist describes future work. The current project intentionally remains a local educational prototype.
