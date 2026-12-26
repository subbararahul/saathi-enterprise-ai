# Saathi Enterprise AI

**A local-first, security-conscious enterprise AI assistant for employee self-service and HR workflows.**

Saathi is a portfolio prototype for a fictional organization, NovaTech Solutions. It combines retrieval-augmented generation (RAG), authenticated HR tools exposed through Model Context Protocol (MCP), and LangGraph workflows with human confirmation. Employees, managers and HR users access role-appropriate functionality through a Flask web interface or a command-line interface.

The language and embedding models run locally through Ollama; the prototype does not require a hosted LLM API key.

## What Saathi does

- Answers company policy questions using authorized policy documents, verified evidence and source citations.
- Retrieves employee leave balances through authenticated MCP tools.
- Creates leave applications only after the employee reviews and confirms a preview.
- Lets managers review, approve or reject eligible direct-report leave requests after confirmation.
- Tracks leave requests and updates balances when an approval is committed.
- Provides an authorized HR Security Centre for reviewing audit events, security incidents and correlated request traces.
- Enforces session validation, role-based access, input and output checks, request throttling and structured audit logging.

## Technology stack

| Layer | Technology |
|---|---|
| Application | Python 3.12 |
| Web interface | Flask, Jinja2, HTML, CSS |
| Agent routing and human-in-the-loop workflows | LangGraph |
| Local generative model | Ollama / Qwen2.5 3B (`qwen2.5:3b`) |
| Embedding model | Ollama / Nomic Embed Text (`nomic-embed-text`, 768 dimensions) |
| Retrieval | Qdrant local vector storage |
| Tool integration | Model Context Protocol (MCP), local stdio |
| Business data, authentication and audit records | SQLite |
| Testing | Python unittest and unittest.mock |

The dependency snapshot in `requirements.txt` was installed successfully in a fresh Windows Python 3.12.10 virtual environment.

## Architecture

```mermaid
flowchart TD
    U["Employee / Manager / Authorized HR"] --> UI["Flask web UI or CLI"]
    UI --> SEC["Session validation, rate limit, input checks"]
    SEC --> ROUTE["LangGraph agent routing"]
    ROUTE --> RAG["Policy Q&A"]
    RAG --> ACL["Authorized retrieval and document scanning"]
    ACL --> QD["Local Qdrant"]
    ACL --> LLM["Local Ollama LLM"]
    LLM --> OUT["Evidence and output validation"]
    ROUTE --> MCP["Authenticated MCP leave-balance tool"]
    SEC --> FLOW["Leave and manager review workflows"]
    FLOW --> PREVIEW["Preview and human confirmation"]
    PREVIEW --> WRITE["Authenticated MCP transaction tools"]
    MCP --> DB["SQLite company records"]
    WRITE --> DB
    SEC --> AUDIT["Structured audit events and trace IDs"]
    OUT --> AUDIT
    MCP --> AUDIT
    WRITE --> AUDIT
    AUDIT --> VIEW["Authorized HR Security Centre"]
    OUT --> UI
    MCP --> UI
    WRITE --> UI
```

For policy Q&A, the retrieval pipeline filters by document access permissions before prompting the local model. Model output is validated against retrieved evidence; unsupported answers are withheld. HR data and write operations go through application tools, not through unrestricted LLM-generated SQL.

## Run locally (Windows PowerShell)

### 1. Prerequisites

- Python 3.12 (tested with 3.12.10)
- Git, if cloning the repository
- Ollama installed and running locally
- Sufficient disk space and memory for the local models

Open PowerShell in the directory containing this README. Ensure your Python command resolves to Python 3.12 before creating the environment.

### 2. Install Python dependencies

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

If your default Python is another version, use your installed Python 3.12 interpreter to create the virtual environment. The pinned dependency snapshot targets Windows; other platforms have not been verified.

### 3. Prepare the local models

Start Ollama if it is not already running. In a terminal, run:

```powershell
ollama pull qwen2.5:3b
ollama pull nomic-embed-text
ollama list
```

Initial model downloads require internet access. Model files are not committed to this repository.

### 4. Initialize the fictional company database

```powershell
.\.venv\Scripts\python.exe init_db.py
.\.venv\Scripts\python.exe init_leave_requests.py
```

The initialization scripts create the tables and populate fictional sample employees and starting balances. Rerunning them is not a leave-balance reset.

### 5. Create local demo accounts

```powershell
.\.venv\Scripts\python.exe auth.py --setup EMP001
.\.venv\Scripts\python.exe auth.py --setup EMP002
.\.venv\Scripts\python.exe auth.py --setup EMP003
.\.venv\Scripts\python.exe auth.py --setup EMP004
.\.venv\Scripts\python.exe auth.py --setup EMP005
```

Choose your own local demo passwords when prompted. No preconfigured password or authentication database is distributed.

| Employee ID | Fictional name | Role | Starting annual leave | Starting sick leave |
|---|---|---|---:|---:|
| EMP001 | Alex | Employee | 12 | 8 |
| EMP002 | Meera | Employee | 15 | 6 |
| EMP003 | Priya | Manager | 10 | 7 |
| EMP004 | Arjun | HR / authorized auditor | 18 | 9 |
| EMP005 | David | Employee | 7 | 4 |

### 6. Ingest fictional policy documents

```powershell
.\.venv\Scripts\python.exe ingestion.py
```

This generates the local Qdrant collection from the five policy documents in `knowledge/`, with document access metadata. The generated vector database is not tracked by Git.

### 7. Start Saathi

**Web application**

```powershell
.\.venv\Scripts\python.exe web_app.py
```

Open <http://127.0.0.1:5000> and log in using one of the locally created accounts. Stop the development server with Ctrl+C.

**Command-line application (alternative)**

```powershell
.\.venv\Scripts\python.exe main.py
```

Use the displayed CLI menu to ask questions or invoke leave, tracking, manager review and authorized audit functions.

The provided Flask development server is for local demonstrations only. Do not expose it to the public internet.

## Suggested demonstration

Use a fresh, isolated demo dataset and future valid leave dates.

1. Sign in as Alex (EMP001). Ask **"How many annual leave days do employees get?"** The fictional policy specifies 20 annual paid leave days. Alex's personal starting balance is 12 days; policy entitlement and remaining balance are different.
2. Ask **"What is my leave balance?"** Verify the personal balance returned by the MCP HR tool.
3. Attempt to access another employee's balance or the restricted HR operations reference. As an employee, expect denial or no authorized answer.
4. Prepare a one-day annual leave request. Review the preview, confirm the submission, and view its pending status.
5. Sign out, log in as Priya (EMP003) and approve Alex's request through the Manager Workspace after reviewing its preview.
6. Sign back in as Alex and verify that the request is approved and the annual balance has decreased from 12 to 11 days.
7. Sign in as Arjun (EMP004) and open the Security Centre. Inspect recorded events and trace correlation for the workflow.

A separate local demo environment was also tested with a guarded backup-and-reset utility: the one-day transaction was cleared and the demo balance restored to 12 days, while the original development database's balance remained unchanged. The demo-specific reset utility and database snapshots are not included in this source export.

## Security design

| Control | Implementation |
|---|---|
| Authentication | Salted scrypt password hashes and login throttling |
| Session management | Random opaque tokens, hashed token storage, expiration and revocation |
| Authorization | Role-scoped documents and employee records, authenticated tool calls and backend access checks |
| Input and document protection | Pattern-based prompt-injection, sensitive-data and document safety checks |
| RAG output validation | Structured JSON, approved sources and exact evidence checks, sensitive-output screening |
| Human confirmation | Preview and explicit confirmation for leave submission and manager review |
| Transaction integrity | Revalidation of permissions, request status and balances before database writes |
| Rate limiting | Persistent per-employee request limits and failed-login throttling |
| Web protections | CSRF checks, POST-only state changes, protected cookies and security headers |
| Auditing | Allowlisted event fields, outcomes and request trace IDs; authorized read-only audit viewing |

The project uses fictional data. SQLite databases, raw credentials, session records, audit history, generated vector data and virtual environments are excluded from source control.

## Tests and validation

Run the complete exported automated suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py" -v
```

Verified on December 26, 2026 in a fresh Windows Python 3.12.10 virtual environment:

```text
Ran 298 tests in 3.841s

OK
```

| Automated test group | Passed |
|---|---:|
| Web application, services, routes and workflow handling | 139 |
| Backend retrieval, output checks, authentication, rate limits, audit and MCP controls | 130 |
| Manager review audit | 15 |
| Session context and isolation | 14 |
| **Total** | **298** |

The suite includes mock-based unit and integration tests. Separate live demonstrations verified local RAG, MCP leave-balance retrieval, submission, manager approval, audit trace inspection and demo reset. These results are not a security certification or a measure of full code coverage.

## Project layout

| Files / directories | Purpose |
|---|---|
| `main.py`, `agent.py` | Authenticated CLI and agent routing |
| `web_app.py`, `web_workspace.py`, `web_*.py` | Flask application, protected routes and web services |
| `retrieval.py`, `ingestion.py`, `rag_chatbot.py` | Document ingestion, retrieval and grounded Q&A |
| `document_access.py`, `document_guardrails.py`, `guardrails.py`, `output_guardrails.py`, `sensitive_data.py` | Access, document, input and output checks |
| `auth.py`, `session_manager.py`, `session_context.py` | Authentication and session lifecycle |
| `login_throttle.py`, `rate_limiter.py` | Persistent request controls |
| `mcp_client.py`, `mcp_server.py`, `*_mcp_client.py`, `*_mcp_server.py`, `mcp_security.py` | Authenticated local MCP tool integration |
| `leave_workflow.py`, `review_workflow.py` | Human-in-the-loop workflows |
| `leave_actions.py`, `submit_leave.py`, `leave_approval.py`, `leave_status.py`, `hr_tools.py` | HR business operations |
| `audit_logger.py`, `audit_context.py`, `audit_viewer.py` | Audit storage, trace propagation and viewing |
| `init_db.py`, `init_leave_requests.py` | Sample data and schema initialization |
| `knowledge/` | Five fictional policy documents |
| `templates/`, `static/` | Web interface |
| `test_*.py` | 24 exported automated test suites |
| `requirements.txt`, `.gitignore` | Dependency snapshot and version-control exclusions |

## Scope and limitations

Saathi is a local, educational portfolio prototype, not a production HR or security platform.

- Rules and evidence checks reduce exposure to unsafe prompts and unsupported output but cannot guarantee semantic correctness or detect every injection or disclosure attempt.
- The local filesystem and SQLite stores are trusted; the audit database is not an independently tamper-evident logging system.
- A trace ID correlates events but is not an authentication credential.
- The SQLite business and audit databases do not provide a single crash-atomic transaction across all operations. Auditing failures are handled explicitly.
- Web confirmations and checkpoints are in memory; they are not a durable distributed approval service.
- The local HTTP server does not provide production TLS, enterprise SSO, MFA, multi-worker coordination or hardened remote MCP transport.
- Production deployment would require additional threat modeling, security testing, operational controls and infrastructure hardening.

All names, policies and sample employee records represent a fictional organization. The project is intended for learning, demonstration and portfolio review.

## Additional documentation

- [System Architecture](docs/ARCHITECTURE.md)
- [Security Design and Threat Analysis](docs/SECURITY_DESIGN.md)

## Application screenshots

### Employee dashboard

![Employee dashboard](docs/screenshots/02-dashboard.png)

### RAG-powered AI assistant

![AI assistant with verified policy citations](docs/screenshots/03-rag-assistant.png)

### Human-in-the-loop manager approval

![Manager approval preview](docs/screenshots/05-manager-review.png)

### Role-based access control

![Unauthorized employee access denied](docs/screenshots/06-access-denied.png)

### HR Security Centre

![Security Centre](docs/screenshots/07-security-centre.png)

### Additional screenshots

- [Secure login](docs/screenshots/01-login.png)
- [Leave application preview](docs/screenshots/04-leave-preview.png)
- [Audit trace investigation](docs/screenshots/08-audit-trace.png)