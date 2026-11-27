# Repository Guidelines

## Project Structure

`app.py` is the Streamlit entry point. Under `src/meeting_agent/`, `service.py` connects the UI to the meeting workflow. Put orchestration in `workflows/`, model-driven classification and reporting in `agents/`, audio transcription in `tools/`, and optional Notion publishing in `integrations/`. Use `samples/` for example inputs and `tests/` for automated checks.

Follow the MVP stages in `outputs/CODEX_DEVELOPMENT_SPEC_KO.md` in order and keep the app runnable after each stage. Treat review notes as suggestions and verify them against the specification and current behavior. Introduce a new framework or an excluded feature only to resolve a concrete blocker. Keep report generation usable when Notion is unavailable.

## Local Development

Use Python 3.11 or newer and install FFmpeg for audio splitting. From the repository root, create and activate a virtual environment, install development dependencies, and launch the UI.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
streamlit run app.py
```

## Coding Style and Tests

Use four-space indentation, `snake_case` for modules and functions, and `PascalCase` for classes. Follow existing type annotations and reuse the Pydantic models in `schemas.py` for structured reports.

Name pytest files and functions `test_*`. Mock OpenAI and Notion calls in automated tests. For a focused workflow check, run `python -m pytest tests/test_workflow.py`. Before submitting, run all three verification commands in the activated environment.

```sh
python -m pytest -q                      # Run the full suite
python -m compileall -q app.py src tests  # Check Python compilation
python -m pip check                      # Check dependency compatibility
```

## Commits and Pull Requests

Use a short, descriptive commit subject. Recent history includes `Change Orchestrator` and `Deploy Test`. In a pull request, describe the affected workflow and report the checks you ran. For UI changes, illustrate the behavior with a sample transcript from `samples/`.

Keep credentials, uploaded audio, private transcripts, and generated meeting minutes out of commits and PR attachments.
