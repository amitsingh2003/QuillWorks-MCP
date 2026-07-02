# GitHub Copilot Instructions – MS Office Automation MCP

This workspace contains an MCP server (`ms-office-automation`) that produces
professional **Word**, **PowerPoint**, and **Excel** documents using real
Microsoft Office COM automation.
**No OpenAI key needed** – you (Copilot/Claude) are the intelligence.

---

## Available MCP Tools

### Shared
| Tool | Phase | Purpose |
|------|-------|---------|
| `scan_workspace` | Utility | List project files and content |
| `approve_document` | Step 2 | User approved → copy temp file to Downloads (works for .docx, .pptx, .xlsx) |

### Word (.docx)
| Tool | Phase | Purpose |
|------|-------|---------|
| `scan_and_preview` | Step 1 | Scan + build DocumentSpec + render to TEMP |
| `preview_document` | Step 1b | Re-render Word doc after user requests changes |
| `create_word_document` | Direct | Render DocumentSpec straight to Downloads (skip approval) |
| `generate_project_report` | Quick | Full Word pipeline with no approval step |

### PowerPoint (.pptx)
| Tool | Phase | Purpose |
|------|-------|---------|
| `scan_and_preview_ppt` | Step 1 | Scan + build PresentationSpec + render to TEMP |
| `preview_ppt_document` | Step 1b | Re-render PPT after user requests changes |
| `create_ppt_document` | Direct | Render PresentationSpec straight to Downloads |

### Excel (.xlsx)
| Tool | Phase | Purpose |
|------|-------|---------|
| `scan_and_preview_excel` | Step 1 | Scan + build SpreadsheetSpec + render to TEMP |
| `preview_excel_document` | Step 1b | Re-render Excel after user requests changes |
| `create_excel_document` | Direct | Render SpreadsheetSpec straight to Downloads |

### Direct-create tool signatures (exact parameter names — do NOT improvise)

The `create_*` tools all take the **spec as a JSON string** in a single parameter.
Getting these names wrong is the most common source of MCP call failures.

| Tool | Parameters |
|------|------------|
| `create_word_document` | `content_json: str`, `output_filename: str = "document.docx"`, `template_path: str = ""` |
| `create_ppt_document` | `content_json: str`, `output_filename: str = "presentation.pptx"`, `template_path: str = ""` |
| `create_excel_document` | `content_json: str`, `output_filename: str = "spreadsheet.xlsx"`, `template_path: str = ""` |
| `preview_document` / `preview_ppt_document` / `preview_excel_document` | `content_json: str` |
| `approve_document` | `temp_path: str`, `output_filename: str` |

`content_json` must be a **string** containing the JSON-serialized `DocumentSpec` / `PresentationSpec` / `SpreadsheetSpec` (use `json.dumps(spec_dict)`). Do **not** pass `workbook_spec`, `spec`, `title`, `filename`, or any other alias — the MCP schema only accepts the names above.

### Mermaid Diagrams (NEW — local, no Node/mmdc/Chromium required)
| Tool | Phase | Purpose |
|------|-------|---------|
| `render_mermaid_preview` | Utility | Render arbitrary Mermaid code → standalone PNG |
| `embed_mermaid_in_document` | Utility | Inject a Mermaid diagram into an existing .docx or .pptx |

**Inline (preferred):** add diagrams directly to a spec — the renderer embeds
them during normal generation. Two extension points:

- **Word** — `DocumentSection.mermaid_diagrams: list[MermaidDiagram]`
  - Each `MermaidDiagram` = `{ code: str, caption: str = "", width_inches: float = 6.5 }`
  - Rendered as a centered, captioned figure beneath the section text
- **PowerPoint** — `SlideContent.mermaid_diagrams: list[MermaidDiagram]`
  - Each `MermaidDiagram` = `{ code: str, caption: str = "" }`
  - Use `layout="diagram"` for a slide whose body is a single Mermaid figure
  - If `layout` is anything else but `mermaid_diagrams` is non-empty, the renderer
    inserts an extra "diagram" slide per diagram immediately after that slide
  - Native python-pptx editable shapes are emitted for flowchart, sequence,
    class, and ER kinds; pie/journey/mindmap fall back to embedded PNG

**Supported Mermaid diagram kinds:**
flowchart (TD/LR/BT/RL with all node shapes — rect, round, stadium, subroutine,
cylinder, circle, diamond, hex, parallelogram, trapezoid, double-circle, note),
sequenceDiagram, classDiagram (with members and relations: inheritance,
composition, aggregation, association, dependency, realization), stateDiagram,
erDiagram (entities + attributes + cardinalities), pie, journey, mindmap.

**Usage example (Word HLD/LLD section):**
```python
DocumentSection(
    heading="Architecture",
    content="The system splits into ingestion, processing, and serving tiers.",
    mermaid_diagrams=[
        MermaidDiagram(
            code="flowchart LR\n    A[Client] --> B(API)\n    B --> C[(DB)]",
            caption="Request flow",
            width_inches=6.0,
        ),
    ],
)
```

**Usage example (PPT diagram slide):**
```python
SlideContent(
    title="Domain Model",
    layout="diagram",
    mermaid_diagrams=[MermaidDiagram(
        code="classDiagram\n    Animal <|-- Dog\n    class Animal { +name }",
        caption="Core classes",
    )],
)
```

**When to use which:**
- HLD / Architecture docs → flowchart + classDiagram + erDiagram
- LLD / sequence detail → sequenceDiagram + stateDiagram
- Process / pipeline → flowchart
- Executive summary deck → pie + journey + flowchart
- Mindmap for brainstorm or topic decomposition slides

---

## REQUIRED: Step-by-Step Approval Workflow

**ALWAYS follow this flow** when the user asks to generate any document.
Never call `approve_document` or any `create_*` tool without user confirmation.

### Step 0 – Present SELECTABLE OPTIONS (before calling any tool)

**Use `vscode_askQuestions`** to present all questions as clickable options in a
single call. The user should NOT have to type — just pick from choices.
Every question MUST include an **"Other (specify)"** option at the end that
enables freeform text input.

Questions 1 and 2 are the most important — they determine the entire document
structure and tone.

```json
[
  {
    "header": "Output Format",
    "question": "What type of document do you need?",
    "options": [
      { "label": "Word (.docx)", "description": "Reports, specs, documentation" },
      { "label": "PowerPoint (.pptx)", "description": "Presentations, slide decks" },
      { "label": "Excel (.xlsx)", "description": "Data tables, summaries, analysis" },
      { "label": "Other (specify)" }
    ]
  },
  {
    "header": "Document Type",
    "question": "What kind of document is this?",
    "options": [
      { "label": "Project Status Report" },
      { "label": "Technical Specification" },
      { "label": "Executive Summary" },
      { "label": "Architecture Overview" },
      { "label": "Client / Stakeholder Handover" },
      { "label": "Onboarding Guide" },
      { "label": "Compliance / Audit Report" },
      { "label": "Product Requirements Document (PRD)" },
      { "label": "Meeting Notes / Decision Log" },
      { "label": "Project Overview Deck", "description": "PPT" },
      { "label": "Technical Architecture Presentation", "description": "PPT" },
      { "label": "Executive Briefing", "description": "PPT" },
      { "label": "Sprint / Release Review", "description": "PPT" },
      { "label": "Client Demo Deck", "description": "PPT" },
      { "label": "Training Material", "description": "PPT" },
      { "label": "File / Code Inventory", "description": "Excel" },
      { "label": "Test Case Summary", "description": "Excel" },
      { "label": "API Endpoint Catalog", "description": "Excel" },
      { "label": "Dependency Matrix", "description": "Excel" },
      { "label": "Sprint Metrics / Burndown Data", "description": "Excel" },
      { "label": "Configuration Audit", "description": "Excel" },
      { "label": "Other (specify)" }
    ]
  },
  {
    "header": "Audience",
    "question": "Who is the primary audience?",
    "options": [
      { "label": "C-Suite / Leadership", "description": "Executive language, minimal technical detail" },
      { "label": "Development Team", "description": "Full technical depth, code references welcome" },
      { "label": "Clients / External Partners", "description": "Professional, outcome-focused" },
      { "label": "Cross-functional / Mixed Team" },
      { "label": "Auditors / Compliance" },
      { "label": "New Team Members / Onboarding" },
      { "label": "Other (specify)" }
    ]
  },
  {
    "header": "Status",
    "question": "Document status?",
    "options": [
      { "label": "Draft", "recommended": true, "description": "A visible draft badge is added" },
      { "label": "Final" }
    ],
    "allowFreeformInput": false
  },
  {
    "header": "Confidentiality",
    "question": "What is the sensitivity level?",
    "options": [
      { "label": "Internal Use Only", "recommended": true },
      { "label": "Confidential" },
      { "label": "Restricted" },
      { "label": "Public" }
    ],
    "allowFreeformInput": false
  },
  {
    "header": "File Name",
    "question": "What should the file be called? (pick a suggestion or type your own)",
    "message": "I'll generate smart suggestions based on your choices above.",
    "options": [
      { "label": "Auto-generate from document type", "recommended": true },
      { "label": "Other (specify)" }
    ]
  },
  {
    "header": "Styling",
    "question": "Any brand color or font preference? (optional)",
    "options": [
      { "label": "Default Blue", "recommended": true },
      { "label": "Green" },
      { "label": "Red" },
      { "label": "Purple" },
      { "label": "Orange" },
      { "label": "Other (specify)", "description": "Type a custom #hex or font name" }
    ]
  },
  {
    "header": "Diagrams",
    "question": "Include visual diagrams? (optional)",
    "options": [
      { "label": "Auto", "recommended": true, "description": "Diagrams added for architecture/technical docs" },
      { "label": "System Architecture", "description": "Layered module diagram" },
      { "label": "Pipeline Flow", "description": "Step-by-step data/process flow" },
      { "label": "Component Relationships", "description": "Boxes with connections" },
      { "label": "All of the above" },
      { "label": "None", "description": "Text only, no diagrams" },
      { "label": "Other (specify)", "description": "Describe what you want visualized" }
    ]
  }
]
```

WAIT for user selections before proceeding. Do NOT guess or skip any answer.

Use the answers to:
- Route to the correct tool set (Word / PPT / Excel)
- Set `spec.doc_type` from Q2
- Set `spec.subtitle` to the audience type (e.g., "For Leadership Review")
- Set `spec.status` (Draft / Final)
- Set `spec.confidentiality` from Q5
- Choose sections/slides/sheets appropriate to the document type (see mappings below)
- Set style accent_color only if Q-styling was answered
- Set `spec.diagrams` from Q-diagrams (list of diagram types to include)
  - Auto mode: include architecture + pipeline diagrams for technical docs, skip for meeting notes/simple docs
  - Pass diagram choices to the renderer which embeds them as a dedicated appendix section

**Section templates by document type (Word):**

| Type | Suggested sections |
|---|---|
| Status Report | Project Health, Milestone Progress, Risks & Issues, Next Steps |
| Technical Spec | Overview, Requirements, Architecture, API / Interfaces, Dependencies, Testing |
| Executive Summary | Background, Key Findings, Recommendations, Next Steps |
| Client Handover | Project Summary, Deliverables, Known Issues, Support Contacts |
| Architecture Overview | System Overview, Component Diagram, Data Flow, Deployment, Decision Log |
| Onboarding Guide | Welcome, Team Structure, Tech Stack, Getting Started, Key Contacts |
| Compliance Report | Scope, Controls Assessed, Findings, Recommendations, Sign-off |
| PRD | Goals & Success Metrics, User Stories, Requirements, Out of Scope, Timeline |
| Meeting Notes | Attendees, Agenda, Discussion Points, Decisions Made, Action Items |

**Slide templates by document type (PowerPoint):**

| Type | Suggested slides |
|---|---|
| Project Overview | Title, Agenda, Project Summary, Tech Stack, Architecture, Key Metrics, Timeline, Next Steps |
| Technical Architecture | Title, System Overview, Component Breakdown, Data Flow, API Surface, Deployment, Q&A |
| Executive Briefing | Title, Executive Summary, Key Metrics, Highlights, Risks, Recommendations, Next Steps |
| Sprint Review | Title, Sprint Goals, Completed Items, Demo Highlights, Metrics, Blockers, Next Sprint |
| Client Demo | Title, Agenda, Product Overview, Feature Walkthrough, Architecture, Roadmap, Q&A |
| Onboarding | Title, Welcome, Team, Tech Stack, Getting Started, Key Resources, Contacts |
| Training Material | Title, Learning Objectives, Topic 1-N, Hands-on Exercise, Summary, Resources |

**Sheet templates by document type (Excel):**

| Type | Suggested sheets |
|---|---|
| File Inventory | All Files, File Statistics, Source Files, Config Files |
| Test Case Summary | Test Cases, Coverage Summary, Results by Module |
| API Catalog | Endpoints, Parameters, Response Codes, Authentication |
| Dependency Matrix | Dependencies, Version Matrix, License Audit |
| Sprint Metrics | Sprint Data, Velocity, Burndown, Team Capacity |
| Config Audit | Settings, Environment Comparison, Compliance Status |

Wait for answers before proceeding.

---

### Step 1 – Generate preview (no save yet)

Based on the output type chosen:

**Word:** Call `scan_and_preview(workspace_path)`.
**PowerPoint:** Call `scan_and_preview_ppt(workspace_path)`.
**Excel:** Call `scan_and_preview_excel(workspace_path)`.

Then present the returned summary to the user in a readable format:

**Word preview:**
```
📄 Word Preview ready (X.X KB)
─────────────────────────────────────────
Type           : <doc_type>
Title          : <title>
Subtitle       : <subtitle>
Status         : <Draft | Final>
Confidentiality: <label>
Sections       : <list each heading>
Style          : <accent_color> | <heading_font> | <body_font> <body_size>pt
─────────────────────────────────────────
⚠️  NOT saved yet. Waiting for your approval.
```

**PowerPoint preview:**
```
📊 PowerPoint Preview ready (X.X KB)
─────────────────────────────────────────
Title          : <title>
Subtitle       : <subtitle>
Status         : <Draft | Final>
Confidentiality: <label>
Total Slides   : <count>
Slides         : <list each title + layout>
Style          : <accent_color> | <title_font> | <body_font>
─────────────────────────────────────────
⚠️  NOT saved yet. Waiting for your approval.
```

**Excel preview:**
```
📈 Excel Preview ready (X.X KB)
─────────────────────────────────────────
Title          : <title>
Status         : <Draft | Final>
Confidentiality: <label>
Total Sheets   : <count>
Sheets         : <name> (R rows × C cols) [filters: ✓/✗] [totals: ✓/✗]
Style          : <accent_color> | <header_font> | <body_font>
─────────────────────────────────────────
⚠️  NOT saved yet. Waiting for your approval.
```

Then ask:
> "Does this look good? I can:
> - **Save it** → just say 'save' or 'looks good'
> - **Mark as Final** → say 'mark as final'
> - **Change confidentiality** → say 'mark as confidential' / 'this is public'
> - **Change the color** → say 'use green' / 'use red' / '#hex'
> - **Change the font** → say 'use Arial' / 'use Georgia'
> - **Add/remove content** → describe what to change
> - **Rename it** → say 'call it X.docx/pptx/xlsx'"

---

### Step 1b – If the user requests changes

Modify the `spec_json` from the previous preview and call the appropriate preview tool:
- Word: `preview_document(modified_spec_json)`
- PPT: `preview_ppt_document(modified_spec_json)`
- Excel: `preview_excel_document(modified_spec_json)`

Present the new summary again. Repeat until the user is satisfied.

Common change patterns:
- Color change → update `spec.style.accent_color`
- Font change → update font fields in `spec.style`
- Add section/slide/sheet → append to the appropriate list
- Rename → update `spec.title`
- Mark as Final → set `spec.status = "Final"`
- Confidentiality → update `spec.confidentiality`

---

### Step 2 – User approves → save

Call `approve_document(temp_path, output_filename)`.

This works for ALL file types (.docx, .pptx, .xlsx) — it copies the temp
file to the user's **Downloads** folder.
If a file with that name already exists, a versioned copy is created
automatically (`report_v2.docx`, etc.) – never overwrites silently.

Confirm to the user:
> "✅ Saved to Downloads: `<filename>` (`<path>`)"

---

## Quick path (skip approval)

Only use direct creation tools when the user **explicitly** says:
- "just generate it", "skip the review", "quick report", "no approval needed"

Tools: `create_word_document`, `create_ppt_document`, `create_excel_document`,
or `generate_project_report` (Word-only full pipeline).

---

## Example prompts → correct behaviour

| User says | Action |
|---|---|
| "Generate a Word doc for this project" | Ask 6 questions → scan_and_preview → show summary → wait |
| "Create a PowerPoint for this project" | Ask 6 questions → scan_and_preview_ppt → show summary → wait |
| "Make me an Excel report of this codebase" | Ask 6 questions → scan_and_preview_excel → show summary → wait |
| "Create a status report, mark it confidential" | Ask remaining questions → scan_and_preview with confidentiality set |
| "Make this a Final document" | preview_* with `spec.status = "Final"` → show new summary |
| "Looks good, save it" | approve_document |
| "Change to red and add a Glossary section" | preview_* with updated spec → show new summary |
| "Quick report, no review" | generate_project_report directly |
| "Make it client-friendly" | Adjust audience-oriented language, simplify technical depth |
| "Summarize test cases only" | Build Excel/Word with only test-related content from scan |
| "Add architecture diagram" | Add an Architecture section/slide with component descriptions |


