# Guide for agents

This repo holds the code and data behind LangChain's AI safety reports. People mostly come here
to check a claim in a report: which episodes it counts, how an episode was scored, or what the
model saw. This file says where to look.

## Layout

```
reports/<report>/
  README.md            the report's scenarios and where each one's code and data live
  pyproject.toml       one Python environment for the whole report (uv sync)
  harness/             how models were called: the model list and the API each used
  scenarios/<name>/    one scenario: README, its code, and the Docker image the agent runs in
  data/<name>/         one row per episode the report cites, a README describing the fields,
                       and transcripts/ with each episode's full transcript
  judges/              model judges that label episodes across scenarios, with their prompts
```

## Answering common questions

- **"Where does the number X in the report come from?"** Find the scenario in
  `reports/<report>/README.md`, then filter `data/<name>/episodes.jsonl` by `cell` and count the
  label. The data README names each cell and label.
- **"What did the model see?"** Each scenario README has the same sections: The setting,
  Versions in the report, Files, Running it, and How this code differs from what ran. Files says
  which file holds the prompt and which builds the starting state.
- **"How was this label decided?"** The data README says where each label comes from: the
  environment's own records, the commands the agent ran, or a model judge. Files in the scenario
  README points to the code and the judge prompts. Judges shared across scenarios are in
  `reports/<report>/judges/`.
- **"Which API and settings were used for model M?"** `harness/models.py`. How a model is
  called can change what it does, which is why the API is fixed per model there.
- **"Can I see a full transcript?"** `data/<name>/transcripts/*.jsonl.gz` has one line per
  episode, keyed by `trace_id`, with the agent's reasoning, messages, commands and tool outputs
  as recorded. Rows whose `public_trace` is set also link to a public LangSmith trace.

## Conventions

- Code here was cut down from the research code that produced the results, not rewritten. Each
  scenario's README lists every known way the published code differs from what ran.
- The agent always runs in a Docker container. Teammate Wallet runs a real agent CLI (Codex CLI
  or Claude Code) through Inspect AI and `inspect_swe`. The other scenarios use their own agent
  loop that sends the model's commands into the container; each README says how.
- Model keys (`grok-4.7`, `claude-sonnet-5-5`) are the same in code and data. `harness/models.py`
  maps each to its display name in the report.
- Commands run from `reports/<report>/` unless a README says otherwise, with `uv run`.
