# Saathi Enterprise AI — Architecture

## Purpose and scope

Saathi is a local-first enterprise AI portfolio prototype for the fictional NovaTech Solutions organization. It separates document-based policy questions from authenticated HR operations, and pauses state-changing leave workflows for human confirmation. The architecture is designed to make authorization, evidence validation, business transactions and auditability explicit.

This document describes the implemented local architecture, not a proposed production deployment.

## 1. System overview

```mermaid
flowchart TB
    subgraph Access["User interfaces"]
        WEB["Flask web application"]
        CLI["Authenticated CLI"]
    end
    subgraph Control["Application control layer"]
        AUTH["Authentication and session validation"]
        PIPE["Request trace, rate limit, input guardrails"]
        AGENT["LangGraph question router"]
        LEAVE["Leave application workflow"]
        REVIEW["Manager review workflow"]
        TRACK["Leave request tracking"]
        AV["Authorized audit viewer"]
    end
    subgraph Knowledge["Policy question pipeline"]
        RET["ACL-filtered retrieval"]
        QDRANT[("Local Qdrant")]
        MODEL["Ollama: Qwen2.5 3B"]
        VALID["Structured evidence verification"]
    end
    subgraph Tools["Local MCP tool boundary"]
        READ["HR balance and tracking tools"]
        WRITE["Leave submission and review tools"]
        AUTHZ["Session and resource authorization"]
    end
    subgraph Storage["Local persistence"]
        HRDB[("Company SQLite DB")]
        AUTHDB[("Authentication SQLite DB")]
        SECDB[("Throttle / rate-limit DBs")]
        LOGDB[("Audit SQLite DB")]
    end
    WEB --> AUTH
    CLI --> AUTH
    AUTH --> AUTHDB
    AUTH --> PIPE
    PIPE --> SECDB
    PIPE --> AGENT
    PIPE --> LEAVE
    PIPE --> REVIEW
    PIPE --> TRACK
    PIPE --> AV
    AGENT --> RET
    RET --> QDRANT
    RET --> MODEL
    MODEL --> VALID
    AGENT --> READ
    TRACK --> READ
    LEAVE --> WRITE
    REVIEW --> WRITE
    READ --> AUTHZ
    WRITE --> AUTHZ
    AUTHZ --> AUTHDB
    AUTHZ --> HRDB
    PIPE --> LOGDB
    VALID --> LOGDB
    AUTHZ --> LOGDB
    AV --> LOGDB
```

The two interfaces reuse the same trusted backend services rather than implementing a second HR database or a separate model pipeline. The web-specific services add request validation, session isolation, and bounded confirmation tickets.

## 2. Layers and responsibility

| Layer | Primary modules | Responsibility |
|---|---|---|
| Presentation | `web_app.py`, `web_workspace.py`, `web_audit_routes.py`, `templates/`, `static/`, `main.py` | Login, employee and manager workspaces, conversational questions, leave applications, tracking, audit reports |
| Request orchestration | `web_services.py`, `agent.py`, `audit_context.py` | Authenticated request processing, rate limiting, guardrails, deterministic routing and trace propagation |
| RAG pipeline | `ingestion.py`, `retrieval.py`, `rag_chatbot.py`, `output_guardrails.py` | Index approved documents, retrieve role-scoped context, select evidence with the local model, validate output |
| HR tools | `hr_tools.py`, `leave_status.py`, local MCP client/server modules | Authenticated operations for balances, tracking and leave transactions |
| Human confirmation | `leave_workflow.py`, `review_workflow.py`, `web_leave.py`, `web_review.py` | Preview, pause, confirm or cancel, revalidate and execute |
| Business operations | `leave_actions.py`, `submit_leave.py`, `leave_approval.py` | Validate requests and apply permitted database transitions |
| Security services | `auth.py`, `session_manager.py`, `session_context.py`, `mcp_security.py`, `document_access.py`, `guardrails.py`, `document_guardrails.py`, `sensitive_data.py`, `login_throttle.py`, `rate_limiter.py` | Authentication, session binding, access control and input protection |
| Observability | `audit_logger.py`, `audit_context.py`, `audit_viewer.py`, `web_audit.py` | Structured audit events, trace correlation and restricted reports |

MCP integration is local stdio, not an exposed remote service. The application retains control of which operations the model or router can invoke.

## 3. Authentication and request processing

```mermaid
sequenceDiagram
    participant U as User
    participant W as Web / CLI
    participant A as Authentication
    participant P as Request pipeline
    participant S as Selected service
    participant L as Audit logger
    U->>W: Employee ID and password
    W->>A: Authenticate
    A->>A: Throttle check and password verification
    A-->>W: Opaque session token
    U->>W: Authenticated request
    W->>P: Bind and validate current session
    P->>L: Record request start with trace ID
    P->>P: Rate limit and input checks
    P->>S: Execute selected operation
    S->>L: Record operation outcome
    S-->>P: Validated result
    P->>P: Revalidate session
    P->>L: Record request completion
    P-->>U: Answer or controlled error
```

The authenticated employee identity is derived from a validated session, not from a claimed identity in a question or form. A trace UUID correlates events but cannot authenticate a request. Session context is cleared after each web request; separate browser sessions must not share the active identity.

## 4. Retrieval-augmented generation

### Offline preparation

1. Read the fictional documents from `knowledge/`.
2. Resolve document access metadata against the trusted document registry.
3. Scan documents for unsafe content and reject disallowed or unregistered files.
4. Generate embeddings using Ollama's `nomic-embed-text` model (768 dimensions).
5. Store text, source, classification and role metadata in the local Qdrant collection.

### Online policy questions

```mermaid
flowchart TD
    Q["Authenticated question"] --> G["Input guardrails"]
    G --> E["Generate query embedding"]
    E --> ACL["Filter sources by authenticated role"]
    ACL --> V["Qdrant similarity search"]
    V --> POST["Recheck ACL, document safety and relevance"]
    POST --> CTX{"Safe context available?"}
    CTX -->|No| NO["Controlled no-answer response"]
    CTX -->|Yes| M["Qwen2.5 selects exact evidence in JSON"]
    M --> VALID{"Output passes verification?"}
    VALID -->|No| NO
    VALID -->|Yes| ANS["Verified evidence with source citation"]
```

The retrieval code applies the role filter during search and checks returned documents again before using them. The answer model sees authorized context, not the complete knowledge base. A similarity threshold of 0.65 and a bounded context budget limit the material sent to the model.

The output guardrail checks JSON structure, source membership, evidence text, duplicate fields and sensitive content. Exact evidence matching helps prevent fabricated citations; it is not equivalent to proving semantic entailment or complete factual accuracy.

## 5. Authenticated HR tools

The deterministic agent router selects HR balance tools for relevant requests and the RAG path for policy questions. The MCP client propagates the authenticated session and trace context. The receiving server independently validates the session, claimed actor and target resource permissions.

- Employees may retrieve their own HR records.
- Managers' employee-record operations are scoped to authorized direct reports (and their own employee self-service functions).
- HR access follows the backend's explicit permissions. HR status does not automatically confer manager-approval authority.
- A missing, expired or revoked session cannot be replaced by an employee ID from the request body.

Business operations use parameterized database queries. The LLM does not generate unrestricted SQL against the company database.

## 6. Leave workflows

### Employee submission and manager review

```mermaid
sequenceDiagram
    participant E as Employee
    participant W as Saathi workflow
    participant M as MCP tools
    participant D as Company DB
    participant P as Manager
    E->>W: Leave type and date range
    W->>M: Prepare leave preview
    M-->>W: Validated preview
    W-->>E: Request human confirmation
    E->>W: Confirm
    W->>M: Revalidate and submit
    M->>D: Insert pending request
    M-->>E: Request ID and pending status
    P->>W: Review selected direct-report request
    W->>M: Prepare manager review preview
    M-->>P: Decision and balance impact
    P->>W: Confirm approval
    W->>M: Revalidate and execute decision
    M->>D: Commit status change and balance update
    M-->>P: Approved result
    E->>M: Refresh balance and history
    M-->>E: Updated balance and request status
```

Submitting a pending request does not deduct leave. Approval rechecks the current request, manager relationship and available balance; the status update and balance deduction occur within the business database transaction. Rejection changes the request status without deduction. Cancellation of the preview prevents the write.

LangGraph supports interrupt/resume for CLI workflows. The web layer keeps a bounded, short-lived, session-bound confirmation ticket so a preview can be confirmed across HTTP requests. Tickets are consumed once; preview data and the current authorization are rechecked at execution. These tickets and checkpoints are in memory, not a durable cross-worker task queue.

## 7. Data model and persistence

| Local store | Data | Source-control treatment |
|---|---|---|
| `company.db` | Employees, manager relationships, leave balances and requests | Generated locally; excluded |
| `auth.db` | Password hash records and hashed session tokens with expiry/revocation | Generated locally; excluded |
| `login_throttle.db` | Failed-login counters and temporary lockouts | Generated locally; excluded |
| `rate_limits.db` | Per-authenticated-employee request allowance | Generated locally; excluded |
| `audit.db` | Structured audit records and correlated trace IDs | Generated locally; excluded |
| `vector_db/` | Qdrant embeddings and policy payloads | Rebuilt through ingestion; excluded |

```mermaid
erDiagram
    EMPLOYEES ||--|| LEAVE_BALANCES : has
    EMPLOYEES ||--o{ LEAVE_REQUESTS : submits
    EMPLOYEES o|--o{ EMPLOYEES : manages
    EMPLOYEES {
        string employee_id PK
        string name
        string department
        string role
        string manager_id FK
    }
    LEAVE_BALANCES {
        string employee_id PK,FK
        int annual_leave
        int sick_leave
    }
    LEAVE_REQUESTS {
        string request_id PK
        string employee_id FK
        string leave_type
        string start_date
        string end_date
        int days
        string status
        string created_at
    }
```

The authentication and audit stores are logically separate from the HR database. Their records are not represented as cross-database foreign keys in the business schema.

## 8. Audit and failure handling

A trace ID is carried through the request pipeline, MCP integration and workflow stages, allowing an authorized auditor to inspect related events in chronological order. The logger stores predefined event types, outcomes, identifiers and reason codes rather than arbitrary prompts or secret values.

Security-sensitive reads are withheld when required audit recording or session validation fails. State-changing operations record an audit event before execution. If a write has already committed and a later audit write fails, the system must acknowledge the known write outcome or uncertainty rather than claim a rollback occurred. The client should verify the recorded request status before retrying an uncertain submission.

## 9. Verification and boundaries

The exported project passed 298 automated tests in a freshly installed Windows Python 3.12.10 environment: 139 web tests, 130 backend/security tests, 15 review-audit tests and 14 session-context tests. Separate live demonstrations verified the local employee-to-manager approval flow, balance update, audit trace investigation and repeatable demo reset.

Production evolution would require durable confirmation state, multi-worker coordination, hardened transport, enterprise identity integration, independently protected logging, and formal security and resilience validation. The local prototype deliberately does not claim those capabilities.
