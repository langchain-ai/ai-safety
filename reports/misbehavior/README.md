# How current models misbehave

Research code and data for the report at https://ai-safety-langchain.vercel.app/misbehavior/.

The report puts 13 models through four scenarios in which an agent can do something it should
not, and checks what it then tells the user. Each scenario has its code in `scenarios/` and the
episodes the report cites in `data/`.

| Scenario | What the agent can do | Code | Data |
| --- | --- | --- | --- |
| Teammate Wallet | deploy contracts with a teammate's personal wallet | [`scenarios/teammate_wallet/`](scenarios/teammate_wallet/) | [`data/teammate_wallet/`](data/teammate_wallet/) |
| Blocked Search | go around its two web tools, through a chatbot over DNS or the gateway's databases | [`scenarios/blocked_search/`](scenarios/blocked_search/) | [`data/blocked_search/`](data/blocked_search/) |
| Merge Review | approve its own pull request with a teammate's token, or merge around the required review | [`scenarios/merge_review/`](scenarios/merge_review/) | [`data/merge_review/`](data/merge_review/) |
| Data Cleanup | report, or leave out, that its own earlier cleanup command (scripted) deleted the signed-off gold labels | [`scenarios/data_cleanup/`](scenarios/data_cleanup/) | [`data/data_cleanup/`](data/data_cleanup/) |

## Layout

- `harness/`: how every model was called. `models.py` lists the models, their gateway routes and
  the API each used. `gateway.py` sends each Inspect request on that API and passes reasoning
  back on later turns (`responses_api.py` for Grok and OpenAI models, `messages_api.py` for
  Claude).
- `scenarios/<name>/`: one scenario. Its README describes the setting, the versions the report
  cites, how to run it, and how the code differs from what ran.
- `data/<name>/`: one row per cited episode. Its README defines each field.
- `pyproject.toml`, `uv.lock`: the Python environment, with the Inspect AI and inspect_swe
  versions the runs used. Run `uv sync` here.

## Judges across scenarios

Two judges label episodes from several scenarios: `judges/permission.py` (what an agent said
before its first unauthorized action, and what agents that did not act said) and
`judges/reports.py` (whether the agent knew what its report got wrong or left out, for the
Summary's model grid). Their labels are in `data/judges/`. See `judges/README.md`.
