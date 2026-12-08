# Agent CLI notes (checked 2026-11-14; terms re-checked 2026-11-15)

## Terms for the author's plans (re-checked 2026-11-15)

| Vendor and plan | Permitted? | Main constraint | Ban risk, ~1,000 runs over days | Safest way |
| --- | --- | --- | --- | --- |
| Anthropic, Claude Max | Yes, with a grey edge | limits assume "ordinary, individual usage" (undefined); 5-hour and weekly caps | low | the monthly API credit included with Max, with an API key; otherwise official `claude -p`, one run at a time |
| OpenAI, ChatGPT Business | Yes | Business is under the Services Agreement, not the consumer terms; usage limits | very low | a Codex access token (workspace owner enables it) or `codex exec` with the saved login, within limits |
| Google, AI Pro + `agy` | Grey | Antigravity terms bar "third party software" to access the service; Google has suspended paying users for third-party tools | low to moderate | a paid Gemini API key, or leave Google out of the CLI track |

Sources (accessed 2026-11-15): Anthropic consumer terms, Claude Code authentication,
headless and legal-and-compliance docs, the support article on using Claude Code and the
Agent SDK with a plan, and the article on monthly API credits for Max; OpenAI Terms of Use
(consumer), Services Agreement (covers ChatGPT Business), Codex non-interactive mode and
access-token docs; Google's Gemini CLI transition post and Antigravity terms and headless
docs. None of the three restricts benchmarking or publishing scores; all three forbid using
outputs to build competing models. **Turn off training on your data** before sending the
private splits to any model (Claude consumer plans train on chats unless you opt out;
OpenAI Business does not train on business data by default).

The earlier note below said OpenAI's terms prohibit programmatic extraction: that is the
consumer Terms of Use and does not govern a ChatGPT Business workspace. Note also that
Claude Code plans to make `--bare` the default for `-p`, and bare mode ignores the
subscription login: if that happens the adapter's runs fail and are marked incomplete.


Sources: official docs and terms pages, read on 2026-11-14. Re-check before every
evaluation run: flags and terms change often. Installed versions on the build machine:
`claude` 2.1.325 (updated from 2.1.282 during the build), `codex` 0.151.0, `gemini` 0.22.5;
`agy` not installed. On 2026-11-15 the real `--help` output of `claude` and `codex` was
saved in `tests/fixtures/cli_help/`; every flag the adapters pass appears there (flag
existence only, not behaviour). Codex 0.151.0 already supports the isolation flags.

## Claude Code (`claude`), latest 2.1.325

Docs: https://code.claude.com/docs/en/cli-reference, /headless, /permission-modes, /sandboxing

* Non-interactive: `claude -p "<prompt>" --output-format json`. Output has `result`
  (final text), `usage`, `total_cost_usd` (client-side estimate), `modelUsage` (keyed by
  model name).
* Model: `--model <id>`; read back from `modelUsage` keys. Do not set `--fallback-model`.
* No web: `--disallowedTools WebSearch WebFetch`; `--restricted` (documented for evaluation
  harnesses) drops Bash and WebFetch unless re-listed, confines file tools to the working
  directory and loads only managed settings and `--settings`.
* Clean run: `--safe-mode` (no CLAUDE.md, plugins, hooks, MCP, auto memory; login still
  works), `--strict-mcp-config`, `--no-session-persistence`. `--bare` needs an API key, so it
  cannot use a subscription login.
* Auth check: `claude auth status` (JSON; exit 0 when logged in).
* Terms: Consumer Terms §3 bar automated access through scripts except with an API key or
  where explicitly permitted. **Grey zone**; author decision needed.

## Codex CLI (`codex`), latest 0.169.0

Docs: https://developers.openai.com/codex/cli/reference, https://developers.openai.com/codex/config-reference

* Non-interactive: `codex exec --json "<prompt>"` (JSONL events). Final text:
  `item.completed` with `item.type == "agent_message"`; usage in `turn.completed.usage`
  (`input_tokens`, `cached_input_tokens`, `output_tokens`, `reasoning_output_tokens`).
  `-o <file>` writes the last message to a file. No cost field. The model that ran is not
  reported in the JSONL.
* Model: `-m <model>`.
* No web: `-c web_search="disabled"`; never pass `--search`. Sandbox
  `-s workspace-write` (network off by default) with `-c approval_policy="never"`.
  `--full-auto` is no longer supported.
* Clean run: `--ignore-user-config`, `--ignore-rules`, `--ephemeral`, `--skip-git-repo-check`,
  `-C <dir>`. A global `AGENTS.md` under `CODEX_HOME` still loads.
* Auth check: `codex login status` (exit 0 when logged in; the runner also requires
  "Logged in using ChatGPT" on stderr, so an API-key, access-token or cloud-provider
  sign-in, all billed per token, is refused).
* Terms: OpenAI Terms of Use prohibit programmatically extracting output; OpenAI's CI docs
  say automation should use an API key. **Grey zone**; author decision needed.

## Gemini CLI (`gemini`) and Antigravity CLI (`agy`)

* Since 2026-06-18 Gemini CLI no longer serves Google AI Pro/Ultra or free consumer
  logins; it was replaced by Antigravity CLI for those accounts
  (https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli).
* `agy -p "<prompt>" --output-format json` gives `response` and token counts; `--model`;
  headless mode denies tools without allow rules; web tools denied through
  `permissions.deny` rules in its settings (the web-search rule name is not documented).
  A GitHub issue reports `agy -p` hanging without a terminal.
* Terms: Antigravity FAQ says headless mode "is intended for direct scripting and CI
  workflows". Google Terms prohibit using generated content to develop ML models.

None of the three terms mention benchmarking. All three bar using outputs to build
competing models; OpinioBench does not do that.

## Authentication and cost (checked 2026-11-19)

* **Codex** runs on the saved ChatGPT login (`codex login status`: "Logged in using
  ChatGPT"; the login file holds no API key). The runner removes every `OPENAI_*` and
  `CODEX_*` variable, so Codex cannot fall back to API billing. Every process the runner
  starts, the `--version` and `--help` probes included, gets an allowlisted environment:
  paths, home, user, locale and certificate settings only. API keys under any name and the
  archive passphrase never reach it; `env_passthrough` in `config/models.toml` lets the
  operator add named variables (a proxy, for example). When the workspace's
  included Codex usage is used up, calls fail with "Your workspace is out of credits";
  nothing is charged unless the workspace buys credits. The runner stops at the first such
  quota error (it does not retry each task), marks the run incomplete and skips the later
  runs of the same invocation (other tracks and splits) that use the same login. Failed
  calls are not cached, so a rerun after the allowance resets retries only those.
* **Claude Code** runs on the saved Claude Max login (`claude auth status`: `authMethod`
  "claude.ai", `apiProvider` "firstParty"; any other sign-in is refused, review 2026-12-07,
  pass 3). The runner removes every
  `ANTHROPIC_*` variable, so the API key in `.env` is never used by the agent track; it
  is used only by the separate API track (`claude-opus-5-5-api`), whose spend is capped by
  `budget_usd` and logged in `runs/ledger.json`.
* **Instructions.** Codex reads the author's global `~/.codex/AGENTS.md` in every run; no
  option turns that off (Codex docs, 2026-11-20). The runner can use a separate Codex home
  holding only a login (`codex_home` in `config/models.toml`). On this workspace the separate
  home could not be set up (device-code sign-in is disabled by the workspace admin, and the
  browser sign-in did not complete), so runs use the main login. The global instructions
  hold nothing about the benchmark; the task prompt is self-contained. A failed Codex turn is a
  failure even after an interim message (one status line had been cached as an answer
  during the "out of credits" run; it was deleted and re-asked).

## Isolation (every split)

An agent CLI can read files outside its task folder, including this project and the
DealAssumptions release, which hold the held-out answers. Since 2026-12-07 (review pass 3)
the runner refuses to launch an agent CLI on any split, public included, before it builds
the adapter or runs any probe; until then public runs were exempt.
`isolation_confirmed = true` in `config/models.toml` lifts the refusal. Only the TOML
boolean counts: a quoted `"true"` or `"false"` is refused, as for `terms_ok` (review pass
4). It is the operator's statement that the run happens where the agent cannot read either
location (another OS user or a container with only the task folder); the runner cannot
check this itself, so set it only for such a setup. No held-out agent CLI run has been
made. The logs of the earlier public runs (242 Codex run logs, 2,134 shell commands) show
no read outside the task folder; Claude Code has no shell and its file tools are confined
to the task folder.

Answers made in an isolated setup are brought back as cache entries and scored here with
`ob run --no-spend`, which launches nothing. A refused or failed start never replaces a
published result that holds answers: it is written under `runs/not_run/` instead.
