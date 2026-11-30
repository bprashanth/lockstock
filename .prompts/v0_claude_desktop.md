# POC: IO as a Privacy-Preserving Backend for Stock Claude Desktop

## 1. Objective

We want to give NGO users access to frontier AI capabilities through stock Claude Desktop, without requiring them to maintain a Claude subscription, expose sensitive data to external model providers, or learn a separate chat application.

We want to use Claude Desktop as the frontend and IO as the backend for:

- Model access and usage management.
- Sensitive data detection, tokenization and detokenization.
- User consent and privacy controls.
- Private data analysis and execution.
- Creation, publication and installation of small applications (minis).

The central hypothesis is that we can achieve this using three components:

1. **IO Gateway:** An Anthropic-compatible inference proxy.
2. **IO MCP:** Tools for private file handling, computation and application publishing.
3. **IO Minis Runtime:** A mechanism for running and distributing generated applications with real data.

We do not want to fork Claude Desktop, maintain our own chat interface or modify the Claude binary. Avoid hooks and Claude Code-specific integrations initially.

Focus on Desktop Chat mode first.

## 2. Principles

- Use stock Claude Desktop and officially supported configuration mechanisms wherever possible.
- Users should not need a paid Claude subscription or ideally an Anthropic account.
- Users authenticate using an IO-issued API key.
- IO manages upstream API credentials and model consumption.
- Original data may reside on trusted IO infrastructure, but sensitive information must not reach external model providers without explicit approval.
- Tokenization and detokenization should be deterministic. Small models may assist with detection and classification.
- Preserve Claude's native interaction, streaming, artifact and iterative refinement capabilities wherever possible.
- Minimize installation steps and infrastructure complexity.
- Do not assume that controlling inference traffic gives us control over all application traffic.
- Reuse existing IO and Idli components where appropriate. Inspect the existing codebase before duplicating functionality.

## 3. Phase 0 — Establish what stock Claude Desktop actually supports

Read the latest official Anthropic documentation and establish the actual capabilities of third-party inference mode.

Starting references:

- https://claude.com/docs/third-party/claude-desktop/installation
- https://claude.com/docs/third-party/claude-desktop/gateway
- https://claude.com/docs/third-party/claude-desktop/configuration
- https://claude.com/docs/third-party/claude-desktop/chat
- https://claude.com/resources/articles/install-as-app

Build a minimal Anthropic-compatible pass-through gateway and configure an unmodified Claude Desktop installation against it.

Investigate:

1. Can a completely fresh Claude Desktop installation operate without signing into an Anthropic account?
2. Can an IO-issued API key authenticate the user against our gateway?
3. Can we centrally provision the gateway URL, available models, MCP servers and other configuration?
4. Can we restrict users to Chat mode and disable unwanted tools or external integrations?
5. Does native streaming work correctly?
6. Can we generate, preview, download and iteratively modify HTML artifacts?
7. Does the new native "Install as app" artifact functionality work without an Anthropic account?
8. If installed artifacts support AI calls, can those calls route through our gateway?
9. What network traffic bypasses our gateway?
10. Are there licensing, commercial or deployment restrictions relevant to offering this configuration to NGO users?

Distinguish documented capabilities from experimentally verified capabilities.

Do not spend significant time building around a feature until its availability has been established.

## 4. Phase 1 — Trace Excel and artifact lifecycles

Use a synthetic NGO spreadsheet containing:

- Names.
- Phone numbers.
- Household IDs.
- Locations.
- Household incomes.
- Vulnerability indicators.
- Free-text notes containing personal information.
- Multiple sheets, formulas and inconsistent formatting.

Attach this file directly in stock Claude Desktop.

Instrument the gateway and determine:

- Whether the original XLSX reaches the gateway.
- Whether Claude sends extracted text, file references, binary data or tool results.
- Whether file processing occurs locally or remotely.
- Whether attachment processing uses endpoints other than the configured gateway.
- What happens when Claude performs calculations on the spreadsheet.
- How generated HTML artifacts travel through the inference stream.
- Whether artifacts are assembled locally or through separate services.
- How generated artifacts and prior assistant responses are represented in subsequent requests.
- Whether screenshots, visualizations or other binary content can bypass text-based privacy controls.

Repeat the exercise across multiple conversational turns.

The most important result is a precise understanding of where we can intercept data reliably and where we cannot.

If necessary, test alternative file ingestion through an IO webpage or MCP tool rather than ordinary Claude attachments.

Do not assume direct attachments are private until verified.

## 5. Phase 2 — Implement the IO Gateway

Implement a minimal production-shaped gateway supporting:

- Individual IO-issued API keys.
- Upstream Anthropic API access.
- Model selection.
- Streaming responses.
- Tool calls and tool results.
- Usage accounting.
- Per-user or per-organisation spending limits.
- Per-session privacy state.

The gateway should support a pass-through mode and a protected mode.

### Protected mode

Before sending information to the upstream model:

1. Identify sensitive information.
2. Check whether consent exists.
3. Tokenize protected values.
4. Maintain a reversible mapping in a private token vault.
5. Forward the approved representation to the model.

On receiving responses:

1. Restore tokens in user-facing text.
2. Correctly handle streaming boundaries.
3. Retokenize restored information when it appears in subsequent conversation history.
4. Preserve protocol fields, signed blocks and other content that must remain unchanged.
5. Avoid blindly restoring tokens inside executable code or tool arguments.

Investigate how to distinguish user-facing content from agent-facing content.

For example, if Claude generates Python code that operates on PERSON_001 in a tokenized dataset, changing that reference to the original person's name could break the code.

We need a consistent representation for model computation and a separate representation for human consumption.

## 6. Phase 3 — Consent UX

We want users to understand exactly what is being shared without interrupting every conversation.

When a new sensitive spreadsheet is encountered, test whether the gateway can return a synthetic assistant response containing a secure IO consent link without invoking the frontier model.

The user opens the link and sees:

- The selected spreadsheet.
- Its sheets and columns.
- Detected sensitive information.
- Recommended tokenization settings.
- Original versus protected data previews.
- Options to approve, modify or cancel.
- A clear indication of what reaches IO and what reaches external models.

After approval, the user returns to Claude and continues the conversation.

Investigate whether this can be done without holding an inference request open indefinitely.

Persist consent against an appropriate file fingerprint and policy version. Ask again when the file or sharing scope changes.

If the gateway cannot reliably identify or intercept complete attachments, implement an IO upload page or MCP-based file picker as an alternative.

Compare these approaches empirically.

## 7. Phase 4 — Private execution environment

Implement isolated user or session workspaces on IO infrastructure.

Each workspace should support:

- Original files.
- Protected or synthetic copies.
- A private token vault.
- Python and DuckDB execution.
- Generated code.
- Generated artifacts.
- Output restoration.

Reuse the existing Idli 9B infrastructure where useful.

Do not introduce another agent loop unless there is a demonstrated need for one.

Maintain two distinct execution environments:

**Development environment**

- Accessible to Claude through approved tools.
- Contains tokenized or synthetic datasets.
- Supports iterative development and testing.

**Private execution environment**

- Contains original data.
- Executes approved generated code.
- Produces restored outputs.
- Is inaccessible to external models except through explicitly approved, inspected results.

Restrict filesystem access, network egress, subprocess capabilities and resource consumption.

Generated code must not inherit upstream API credentials or have unrestricted access to token vaults.

Do not rely on prompting alone to enforce this boundary.

## 8. Phase 5 — IO MCP

Implement a small MCP server that stock Claude Desktop can connect to.

Start with the minimum useful tools:

### io_open

Select or upload a spreadsheet, initiate privacy review and return an approved dataset reference.

### io_read

Retrieve an approved representation of a dataset, including schema and protected sample records.

### io_execute

Execute an approved query or analysis against a protected workspace.

### io_publish

Submit a generated dashboard or application to IO for private execution and publication.

### io_export

Restore and export approved outputs such as Excel, HTML and other supported documents.

The MCP server and inference gateway should share authentication, session state, consent policies and dataset identifiers.

The MCP should not return original sensitive information simply because the model requests it.

Investigate whether the MCP configuration can be provisioned automatically through Claude Desktop's third-party deployment mechanisms.

Do not require users to manually configure multiple servers if this can be avoided.

## 9. Phase 6 — Dashboard generation and restoration

This is a critical end-to-end use case.

Give Claude a protected household survey dataset and ask it to create an interactive dashboard showing:

- Household incomes.
- Vulnerability scores.
- Geographic breakdowns.
- Filters.
- Individual household records.
- Summary statistics.

Claude should be able to develop and refine the dashboard without accessing the original sensitive information.

Test three restoration strategies:

### A. Output substitution

Restore known tokens in generated HTML, JSON, Excel and other structured outputs.

### B. Data source substitution

Ask Claude to build an application against a protected data source with a defined schema.

At private runtime, substitute the original data source without rewriting the application.

### C. Private execution

Allow Claude to develop analysis code using structurally equivalent synthetic data, then execute the validated code against original data inside the private environment.

This should support cases where numerical values themselves are sensitive.

Compare:

- Correctness.
- Privacy.
- Compatibility with generated applications.
- Engineering complexity.
- Ease of iterative refinement.
- Ability to preserve calculations and relationships.
- Failure modes.

Do not hardcode one dashboard or one dataset. Establish a reusable pattern.

Where possible, separate application logic, presentation and data rather than embedding sensitive data directly inside generated HTML.

## 10. Phase 7 — Minis publishing and installation

First determine whether Claude Desktop's native "Install as app" functionality works in third-party inference mode.

If it works, investigate whether we can safely reuse it.

If it does not, implement a minimal IO publishing mechanism.

The intended journey is:

1. User creates an application in stock Claude Desktop.
2. User iteratively refines it through conversation.
3. User asks Claude to publish it as an IO mini.
4. Claude invokes io_publish.
5. IO validates and publishes the application.
6. User receives a private application URL.
7. User can install it as a PWA where supported, open it on mobile or share it with approved colleagues.
8. User can return to Claude and request further changes.
9. IO publishes a new version without requiring the user to reinstall the application.

Initially prioritize HTML/JavaScript applications and dashboards.

Investigate persistent storage, authentication, versioning, organisation-level sharing and data updates only as needed for the POC.

Do not build a general-purpose app store or native desktop runtime yet.

Ensure published applications cannot exfiltrate restored sensitive information through scripts, external requests, embedded resources or other network channels.

An installed mini should ideally work independently of the Claude conversation that created it.

## 11. End-to-end test scenarios

Create a small representative test suite using synthetic NGO data.

### Scenario 1 — Basic private Q&A

Upload a beneficiary spreadsheet, approve tokenization and ask questions involving individual beneficiaries.

Verify that Claude receives tokens and the user sees original names.

### Scenario 2 — Multi-turn conversation

Ask several follow-up questions referring to previously restored names.

Verify that original values are not accidentally forwarded in conversation history.

### Scenario 3 — Dashboard creation

Generate an interactive dashboard and display it using original data in the private runtime.

### Scenario 4 — Iterative application refinement

Modify the dashboard at least five times through stock Claude Desktop.

Verify that the private data boundary remains intact and changes propagate to the published application.

### Scenario 5 — Numerical privacy

Use a dataset where household income values themselves must not reach the external model.

Develop against synthetic data and execute the analysis against real data.

Verify correctness independently.

### Scenario 6 — File generation

Generate a downloadable Excel report containing restored values.

### Scenario 7 — Mini installation

Publish the dashboard, install it where supported, close Claude Desktop and verify the application remains usable.

### Scenario 8 — Privacy escape testing

Test attempts to expose original values through:

- Conversation history.
- Tool results.
- File reads.
- Generated code.
- HTML and JavaScript.
- Screenshots.
- External network requests.
- Application previews.
- Error messages.
- Logs and telemetry.
- Other enabled connectors.

Fail closed when an operation cannot be inspected or authorized.

### Scenario 9 — Installation UX

Start with a fresh user who has no Claude account and no IO software installed.

Document every action needed to reach a working protected conversation.

Measure the actual setup friction and identify opportunities for centralized provisioning.

## 12. Installation and deployment alternatives

Compare these three approaches rather than committing prematurely.

**A. Hosted IO**

Stock Claude Desktop connects directly to IO's hosted gateway and MCP. Consent occurs through a browser. Private processing happens inside IO infrastructure.

**B. Thin local IO companion**

Stock Claude Desktop connects to a local privacy gateway. A lightweight companion handles consent, tokenization and local output restoration.

**C. Hybrid IO**

Tokenization and consent occur locally, while protected inference, application building and approved computation use IO infrastructure.

Prioritize hosted IO for the initial POC, but identify design decisions that would prevent us from supporting local or hybrid deployment later.

## 13. Working method

Work experimentally and incrementally.

- Inspect existing repositories and infrastructure.
- Verify current documentation.
- Implement the smallest testable component.
- Run experiments against realistic synthetic datasets.
- Capture observations and failures.
- Compare alternatives.
- Improve the implementation based on observed behaviour.

Do not overfit to the examples in this prompt.

Do not build custom UI to compensate for stock Claude limitations until simpler alternatives have been evaluated.

Do not claim a privacy guarantee merely because a particular request was successfully tokenized.

If actual Desktop testing requires access to a Windows or macOS machine that is unavailable, implement automated gateway tests, prepare a reproducible Desktop test harness and explicitly document what requires human verification. Do not report simulated tests as actual Desktop tests.

## 14. Expected deliverables

Produce:

1. A working minimal IO inference gateway.
2. A reproducible stock Claude Desktop configuration.
3. A documented Excel and artifact lifecycle trace.
4. A tokenization and consent POC.
5. A minimal IO MCP server.
6. An isolated private execution POC.
7. At least one interactive dashboard generated by Claude and rendered with original data.
8. A mini publishing and installation demonstration.
9. An automated regression and privacy test suite.
10. An architecture and feasibility report.

The report should include:

- What works out of the box.
- What required custom implementation.
- What does not work.
- What remains unverified.
- Installation steps for a new user.
- Estimated operational costs.
- Security and privacy limitations.
- Recommended next steps.
- Features we should deliberately avoid building.

## Success criteria

The ideal demonstration is:

A new NGO user installs stock Claude Desktop without purchasing a Claude subscription, authenticates with an IO key, opens a sensitive spreadsheet, reviews what will be shared, asks Claude to create a dashboard, sees the dashboard populated with original data, iteratively improves it, and installs or publishes it as an independent IO mini.

Throughout this process, external models receive only explicitly approved information.

We achieve this without forking Claude, maintaining a custom chat frontend or introducing unnecessary agent orchestration.

If this exact experience is not possible, identify the closest reliable alternative and demonstrate it.
