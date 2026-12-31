# DailyFeed

Local weekly workflow that asks for a topic, checks recent configured RSS feeds, and creates a sourced tutorial with a Python sample, animated GIF, and Word document. It commits and pushes a package only when the topic has a meaningful, syntax-valid code sample.

The workflow does not post to LinkedIn or any other social site. Generated code is syntax-checked but never executed. Review the published material before sharing it.

## One-time setup

1. Install Python 3.12+ and Git for Windows.
2. Install dependencies from this repository:

   ```powershell
   cd D:\AI\DailyFeed
   python -m pip install -r requirements.txt
   ```

3. Configure `GEMINI_API_KEY` as a Windows user environment variable using **Edit environment variables for your account** from the Start menu. Do not put the key in this repository or share it in chat. Open a new terminal after setting it. API calls may incur charges according to the provider's current terms and quotas.

4. Sign in to GitHub once through Git Credential Manager so Git can push to `origin`:

   ```powershell
   git credential-manager github login --browser
   ```

5. Register the weekly Sunday 9:00 AM Windows task:

   ```powershell
   Set-ExecutionPolicy -Scope Process Bypass
   .\setup_schedule.ps1
   ```

## Run manually

```powershell
cd D:\AI\DailyFeed
.\run_weekly.bat
```

The launcher prompts for a topic. To provide one without prompting:

```powershell
.\run_weekly.bat --topic "Idempotent data quality checks for batch pipelines"
```

For the unattended Sunday task, copy `topic.txt.example` to `topic.txt` and put one topic in that local file before the task runs. The scheduled run stops before calling Gemini if the file is missing or blank. `topic.txt` is ignored by Git so your local topic is not pushed.

For a local preview that does not require a clean Git worktree or publish to GitHub:

```powershell
python .\dailyfeed.py --no-push
```

You can combine a custom topic and local preview:

```powershell
python .\dailyfeed.py --topic "Idempotent data quality checks for batch pipelines" --no-push
```

Generated packages are saved under `content\YYYY-MM-DD-topic-slug\` and pushed to the current branch. Each package contains:

- `article.md` — social-ready tutorial with source citations
- `article.docx` — formatted Word version
- `example.py` — a small Python sample (syntax-checked, not executed)
- `explainer.gif` — animated concept diagram
- `sources.json` — feed metadata used to ground the article

## Configuration and safeguards

- Edit `config.json` to adjust RSS sources, recency window, model, and output directory.
- Manual runs prompt for a topic; scheduled runs read the local `topic.txt` file.
- The model receives only RSS titles, descriptions, dates, and URLs; it is instructed not to invent source-backed facts.
- The generated article includes numbered source references. Verify claims and links before sharing.
- A package is created or published only when Gemini explicitly confirms the topic supports a meaningful code example, provides non-empty explanatory code, and that code parses successfully. Generated code is not executed.
- The workflow refuses to publish if required sources are unavailable, no current relevant topics are found, model output is malformed, the Python sample fails syntax parsing, or the Git working tree is not clean.
- Git commits include only the generated topic directory. The script does not run generated code.
- The publishing target is the repository's current branch. Keep a clean working tree before running.
- Logs are written to `logs\`.

The configured feed URLs are official Databricks and Microsoft Azure blog RSS feeds. Add only feeds you are permitted to consume.

## Run tests

From the repository root:

```powershell
python -B -m unittest discover -s tests -v
```
