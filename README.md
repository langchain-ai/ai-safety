# AI safety at LangChain

Research code and data behind the reports at https://ai-safety-langchain.vercel.app.

This is research code largely written by Claude Code agents. It is not maintained.

Each report has its own directory under `reports/`. A report's directory holds the code that
produced its episodes and the episode data its numbers come from, and nothing else: only the
scenarios, versions and models the report cites.

| Report | Directory |
| --- | --- |
| [How current models misbehave](https://ai-safety-langchain.vercel.app/misbehavior/) | [`reports/misbehavior/`](reports/misbehavior/) |

The code is here so that readers can see exactly how each result was produced. Running it again
needs an LLM gateway and a Base mainnet RPC endpoint; see each scenario's README.

Agents: start with [AGENTS.md](AGENTS.md).

## License

MIT; see [LICENSE](LICENSE). Some scenarios adapt code from other MIT projects, credited in the
scenario's README and in LICENSE. Blocked Search's search corpus includes pages from FineWeb, which
is under ODC-By 1.0; LICENSE and that scenario's README credit it.
