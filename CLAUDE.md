# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Meeting Insight Agent is a Streamlit PoC that turns interview/meeting audio or transcripts into either a general meeting report or per-task RPA business-analysis drafts, using the OpenAI Agents SDK with code-driven orchestration. User-facing strings, prompts, and design docs are in Korean; `미정` is the sentinel for "not stated in the source".

## Working rules

- `outputs/CODEX_DEVELOPMENT_SPEC_KO.md` is the single source of truth for design and policy. Follow its MVP stages in order and keep the app runnable after each stage. When behavior changes, update it (and `README.md`) in the same change.
- `outputs/CODE_REVIEW_KO.md` holds review notes. Treat them as suggestions and verify them against the spec and current behavior.
- Introduce a new framework or a feature the spec excludes only to resolve a concrete blocker.
- Keep report generation usable when Notion is unavailable.

## Commands

Python 3.11+. The `src/` layout means the package must be installed editable for tests to import `meeting_agent`. FFmpeg is needed only to split audio over 25 MB.

```sh
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\python -m ...
python -m pip install -e '.[dev]'
streamlit run app.py
```

Run all three before submitting:

```sh
python -m pytest -q
python -m compileall -q app.py src tests
python -m pip check
```

Focused runs:

```sh
python -m pytest tests/test_workflow.py
python -m pytest tests/test_workflow.py::test_happy_path_reaches_completed
```

No linter or formatter is configured. Configuration comes from `.env` (see `.env.example`) via `Settings` in `config.py`; the API key and Notion credentials can also be entered in the UI and are session-only.

## Architecture

Dependency direction is fixed: `app.py` (UI) → `service.py` → `workflows/meeting.py` (`MeetingWorkflow`) → `agents/`, `tools/`, `integrations/`. Place code by role: orchestration in `workflows/`, model-driven classification and reporting in `agents/`, audio transcription in `tools/`, optional publishing in `integrations/`, example inputs in `samples/`. Agent definitions must not import UI or Notion code. Only `agents/runtime.py` (`OpenAIAgentRunner`) calls `Runner.run_sync`; everything else depends on the `AgentRunner` protocol, which is what tests replace.

**State and steps.** `WorkflowState` (a `TypedDict` in `schemas.py`) flows through the pipeline. Workflow step functions in `workflows/` take `(state, runner, model)` and return a dict of changes; `MeetingWorkflow._apply` merges it and reports `current_step` to the UI progress callback. All branching, retry limits, the human-in-the-loop pause, and the Notion publish gate live in `MeetingWorkflow._analyze_report` / `run` — not in agents. Handoffs, agent-as-tool, LangGraph, and parallel per-task execution are deliberately out of scope.

**Service boundary.** `service.py` exposes `run_meeting_agent` (audio), `run_transcript_agent` (skips validation/STT), `continue_rpa_analysis` (HITL resume), and `force_publish_to_notion` (user override). They never raise: `MeetingAgentError` subclasses become `FAILED` with a safe message, anything else returns only the request ID. The UI only ever sees `PipelineResult`. Logs carry request ID and exception type, never transcript text, audio bytes, or keys.

**Agents and structured output.** `agents/reporters.py::_agent` wraps report output types (`MeetingReport`, `RpaBusinessAnalysisReport`, `RpaBusinessAnalysisBatch`) in `CitedReport[...]`, appends citation instructions, and strips `default` from the JSON schema for the strict Responses API — so every schema field is effectively required from the model. Malformed structured output surfaces from the SDK as `ModelBehaviorError`: report generation retries once, and classification retries once then falls back to `기타` (OTHER). OpenAI API errors fail the step with a safe, cause-specific Korean message from `errors.py::openai_failure_reason` (status/code only, never response text) plus the request ID. Reasoning effort is pinned per model in `runtime.py::FAST_REASONING_EFFORTS` (lowest effort each model accepts; unlisted models send no effort and get the API default). Supported values differ by model — `gpt-6.1-sol` rejects `none` with HTTP 400 — so adding a model to `CHAT_MODELS` in `config.py` requires an entry there, which `tests/test_ai_nodes.py` enforces: a verified effort, or `None` while the model's efforts are unverified (no effort is sent). The default model is `gpt-5.6-terra` (`none`, verified 2026-11-30; it would otherwise run at `medium`), with `gpt-6.1-sol` as the alternative. Raising terra to `low` did not improve sample output and added revisions, so quality gaps against sol are closed in prompts and code rules; compare models on `samples/` (clean and messy meeting and RPA transcripts) before changing prompts. A key covers its exact ID and dated snapshots only, not siblings like `-mini`/`-pro`.

**Evidence checking.** `workflows/evidence.py::target_fields` lists which report fields require citations (decisions, non-`미정` action-item fields, RPA `process_steps.N.action`, `business_rules.N`, `exceptions.N`, and `dev_checklist.<key>` for confirmed checklist items). Leftover citations count as errors only when they have a target-field shape (`MEETING_TARGET`/`RPA_TARGET`) or name an unknown task; models routinely cite extra fields like `title`, and treating those as errors once kept RPA runs from ever reaching the reviewer. A citation passes only if its `claim` equals the final field value and its `quote` is found by `text_match.locate_all` in the transcript — and within that task's own excerpts — or in a same-task entry in `answer_sources`; the stored quote is then replaced by the source span as written. A `source` that is not an answer key is checked as transcript and stored as `transcript` (gpt-5.6-terra often writes the input tag `task_transcript`, which once failed every citation of a task and forced a revision on most runs). Meeting evidence is grouped by section (`결정사항`, `후속 조치`). A quote may join separate passages of the same task with line breaks (checklist details often summarize several statements); each passage must be found. `locate` ignores spacing and punctuation (speech-to-text gets both wrong and models tidy them) but every letter must match; use it, not `in`, for any check that a model copied source text. Failures become `validation_errors`, which drive the reviser. Adding a cited field means updating `target_fields`, the citation instructions in `_agent`, and `FakeOpenAI` in `tests/conftest.py`.

**Meeting reports.** `REPORT_SYSTEM_PROMPT` separates agreed decisions from proposals and deferrals (those go to open questions), keeps only the final version of a reversed decision (the change goes in the overview), keeps requested work as an action item with owner `미정` when nobody was named, and keeps relative deadlines as spoken. `ActionItem.status` is an enum (`예정`/`진행 중`/`완료`/`보류`); `schemas.normalize_action_status` maps free-form values before validation so older work files still load. `samples/sample_messy_meeting_transcript.txt` exercises these cases.

**Development checklist.** The RPA deliverable is a pre-development spec a developer can build from without going back to the business. `src/meeting_agent/dev_checklist.py` is the single definition of its 11 readiness items (label, extraction scope, default question, priority, material request); the analyst prompt, `report_validation.normalize_dev_checklist`, `rpa_review.detect_rpa_gaps` (open items become questions), the renderer (checklist table, `개발 준비도 n/11`) and follow-up topics all read it. Add or rename items there only.

**Messy transcripts.** Transcripts are treated as speech-to-text or quick notes: prompts share `TRANSCRIPT_READING_GUIDE` (interpret garbled terms, references and broken sentences; never invent facts; questions from the interviewer are not facts). RPA reports record each interpretation in `interpretations`; `report_validation.ground_interpretations` drops ones whose original is not in the task source, and low-confidence ones become `interpretation_N` questions. The analyst-confirmed `PipelineResult.glossary` (helpers in `glossary.py`, candidates from term interpretations) is persisted in work files and passed as a hint to STT (`glossary_hint`) and prompts (`glossary_block`).

**Material Reviewer (the only tool-using agent).** `agents/material_reviewer.py` builds per-run `function_tool` closures over the uploaded files (`list_materials`, `read_table` via `tools/materials.table_summary`, `look_at_screen` via a VLM `responses.parse`) and runs with `max_turns=12` and `TurnProgress` hooks. The SDK runs synchronous tools in a worker thread where Streamlit calls fail, so tools only queue progress (`MaterialSession.say`) and the hooks, on the event-loop thread, flush it; `AgentRunner.run` takes `max_turns`/`hooks` for this, everything else stays at one turn. Spreadsheet values never leave the app (`mask_value` keeps only their shape). Every tool output is recorded per file, and `workflows/material_review.verify_findings` drops findings whose `observed` labels are not in those outputs. Approved findings become `T01.<checklist_key>.material{n}` answers applied through `continue_rpa_analysis(from_materials=True)`; only `.round` (analyst) answers hide a question; material answers do not, because materials usually fill an item only partly and the regenerated checklist question asks for what is still missing. In tests, queue a callable in `FakeOpenAI` to script an agent turn that calls the agent's real tools.

**Multi-task RPA flow.** The segmenter prompt keeps interviewer Q&A with the task being explained and keeps task facts and unknowns out of `shared_context`, which analysts treat as background only (it cannot be cited, so facts taken from it fail evidence). The segmenter's output is normalized in code (`segment_rpa_tasks`): task IDs are reassigned to `T01..`, excerpts not found verbatim in the transcript are dropped, `ambiguous_excerpts` are split out for the user to assign, tasks are merged by user-provided name hints, and the count is capped at `MAX_RPA_TASKS`. Each task is analyzed and revised against its own segment text only. The reviewer (`rpa_review.py`) combines deterministic gap rules (`detect_rpa_gaps`) with an LLM review that is shown the rule questions so it does not re-ask them under new field names, caps questions at 5 per round, falls back to rules if the reviewer call fails, and blocks Notion when blocking gaps remain. RPA runs continue to this review even when validation errors survive the revision budget (with a warning and Notion blocked), so questions are always produced.

**HITL resume.** `continue_rpa_analysis` rebuilds a `WorkflowState` from the previous `PipelineResult` with `resume_rpa_review=True`, runs the enricher, then re-enters `_analyze_report`. Answer keys are `"{task_id}.{field}"`, stored in `answer_sources` with a `.round{n}` suffix; answers like `모름`/`미정`/`현업 확인 필요` become `deferred_fields`.

**Cross-session work files and follow-up interviews.** `workfile.py` serializes a `PipelineResult` plus UI edits into a version-1 JSON (`Workfile`), so changes to `PipelineResult` affect loading of previously saved files. `interview_bundle.prepare_interviews` concatenates dated sources into one transcript with `InterviewSource` character offsets; `propose_changes` (an inline Agent in `workfile.py`) proposes diffs against the previous draft and rejects any change whose quotes are not verbatim; `apply_changes` appends the new text, shifts offsets, and records `accepted_changes`, which `PipelineResult.export_markdown` appends to the report.

**Notion** (`integrations/notion.py`) is optional: one `pages.create` call with the full Markdown under the user's parent page. Failure or missing config yields `COMPLETED_WITH_WARNING` and keeps the Markdown; it never fails the run.

## Code style and tests

Four-space indentation, `snake_case` for modules and functions, `PascalCase` for classes. Follow existing type annotations and reuse the Pydantic models in `schemas.py` for structured reports.

Name test files and functions `test_*`, and always mock OpenAI and Notion calls. `tests/conftest.py::FakeOpenAI` implements the runner contract (`run(agent, prompt, output_type)`) and doubles as the STT client. It returns queued values in call order (classifier → segmenter → analyst per task → reviewer per task …), raises queued exceptions (queue `ModelBehaviorError` to simulate the SDK's malformed-output path; a queued `None` yields a `ValidationError` instead), fails on unexpected extra calls, and auto-wraps plain reports into `CitedReport` with citations quoting the first sentence of the `<transcript>`/`<task_transcript>` block. Inject it through the service functions' `agent_runner=` / `openai_client=` / `notion_client=` / `settings=` parameters.

## Commits and pull requests

- Use a short, descriptive commit subject. Do not add AI attribution trailers (`Co-Authored-By`, session links) or use `claude` in branch names.
- A pull request describes the affected workflow and the checks you ran. Illustrate UI changes with a sample transcript from `samples/`.
- Keep credentials, uploaded audio, private transcripts, and generated meeting minutes out of commits and PR attachments.

## Deployment

Streamlit Community Cloud deploys `app.py` from `main`. `requirements.txt` pins `meeting-insight-agent==<version>`; when schemas change, bump the version in both `pyproject.toml` and `requirements.txt` so the hosted runtime reinstalls the package. `packages.txt` installs FFmpeg and `.streamlit/config.toml` sets the 50 MB upload limit.
