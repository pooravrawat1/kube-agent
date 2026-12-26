# Milestone 2 · Build the Python agent

**Status:** Verified on this Mac with Python 3.9.6 and Ollama 0.40.26. [Observed results](learning-journal.md#milestone-2--python-agent)

The [agent](../agent.py) sends the task and tool definitions to Ollama. When the model returns tool calls, Python validates each call, runs the corresponding [workspace tool](../workspace.py), and sends the results back in the next request. Each run uses one directory, takes work through its command-line entry point, and exits when the model finishes or the run fails. That is the basic process contract a Kubernetes Job will use later.

## Run the sample task

From the repository root, with Ollama running and `qwen3:8b` downloaded, run the following commands. The agent uses Python's standard library.

```bash
mkdir -p workspaces
agent_workspace=$(mktemp -d "$PWD/workspaces/sample.XXXXXX")
cp examples/sample.csv "$agent_workspace/sample.csv"
python3 agent.py --workspace "$agent_workspace" \
  'Analyze sample.csv with analyze_csv. Write report.md with a Markdown table whose columns are Column, Count, Sum, Mean, Min, Max, in that order. Include one row per numeric column and copy the numbers from the tool.'
cat "$agent_workspace/report.md"
cat "$agent_workspace/result.json"
```

The `model_request` and `tool_finished` log events on stderr show the order of requests and calls. The final reply goes to stdout. `result.json` records the model, status, number of model requests, and the final reply or error. Exit code `0` means the loop reached a final reply. Exit code `1` means the run or result write failed. The report is a separate artifact to verify against the expected values.

| Column | Count | Sum | Mean | Min | Max |
| --- | ---: | ---: | ---: | ---: | ---: |
| orders | 4 | 100 | 25 | 10 | 40 |
| revenue | 4 | 700 | 175 | 100 | 250 |

The default endpoint is `http://127.0.0.1:11434`. Override it with `--ollama-url` or `OLLAMA_URL`. The default configuration uses a 4,096-token context, eight model requests, and a 60-second HTTP socket timeout. A socket timeout limits waits during network I/O. Kubernetes will add a separate overall Job deadline later. The agent skips tool calls in the final allowed response if it has no request left to return their results. [Ollama chat API](https://docs.ollama.com/api/chat)

## Tool boundaries

| Tool | What it can do |
| --- | --- |
| `list_files` | List up to 100 visible regular files at the top level of the task directory. |
| `read_text` | Read one UTF-8 text file up to 8 KiB. |
| `write_text` | Create or replace one UTF-8 text file up to 8 KiB. |
| `analyze_csv` | Summarize finite numeric columns in a UTF-8 CSV up to 64 KiB and 16 columns. Blank cells are skipped and label columns are omitted. |

Tools accept plain file names and operate relative to the already open workspace directory. They reject directory components, symlinks, and files with multiple hard links. `result.json` is reserved for the runner. Writes replace the destination atomically. Use a fresh directory for each task so its inputs and outputs have a clear owner. This tool boundary assumes the workspace is private to the run. The Python process itself has the permissions of the OS user that launched it.

## Tests and debugging

```bash
python3 -m unittest discover -s tests -v
```

The tests cover blocked paths and symlinks, argument validation, CSV values, multiple calls in one turn, malformed responses, and the step limit. The loop tests use fake replies and work with Ollama stopped.

To practice tracing a connection failure, point the same runner at the unused port `11433`. Run this from the repository root.

```bash
mkdir -p workspaces
agent_debug_workspace=$(mktemp -d "$PWD/workspaces/debug.XXXXXX")
python3 agent.py --workspace "$agent_debug_workspace" \
  --ollama-url http://127.0.0.1:11433 --timeout 2 'List the files in the workspace.'
printf 'Agent exit: %s\n' "$?"
cat "$agent_debug_workspace/result.json"
```

Expect a `model_request` event followed by a `run_finished` event with `status: failed`, exit code `1`, and `Connection refused` in the result. The failure occurred before a tool could run. Check the URL and test the real server with `curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:11434/api/version`, then run the sample with the default endpoint.

Generated directories under `workspaces/` are ignored by Git. Remove the individual sample and debug directories when you no longer need their records. `ollama stop qwen3:8b` releases the loaded model while keeping the downloaded weights.

## Learning checkpoint

- Find the assistant's tool request, Python's calculated output, and the model's final reply in the agent loop. Which step owns the numbers in the report?
- Explain how the process exit code, structured logs, and saved result each answer a different question. The container will use the exit code and logs, and a mounted workspace will hold the files after the process exits.
