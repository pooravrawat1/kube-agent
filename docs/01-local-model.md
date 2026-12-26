# Milestone 1 · Run a local model

**Status:** Verified on this Mac with Ollama 0.40.26. See the [learning journal](learning-journal.md) for observed results.

The goal is to verify that Ollama can serve `qwen3:8b` locally, return a plain chat reply, and return a structured request for a tool. The Python agent will use the same HTTP API in Milestone 2.

## 1. Install Ollama and pull the model

Open the [macOS installer](https://ollama.com/download/mac), drag Ollama to Applications, and launch it. If Ollama prompts to add the CLI to your PATH, approve the link or invoke the bundled CLI at `/Applications/Ollama.app/Contents/Resources/ollama`. Keep the API on the default loopback address for this milestone. [macOS setup](https://docs.ollama.com/macos) · [Local API FAQ](https://docs.ollama.com/faq)

```bash
ollama --version
curl --noproxy '*' --fail --silent --show-error --max-time 5 \
  http://127.0.0.1:11434/api/version
ollama pull qwen3:8b
ollama ls
```

The HTTP response should contain a `version` field. The model list should include `qwen3:8b` after the pull completes. Send one request at a time during this milestone. Record a baseline with these commands before loading the model.

```bash
ollama ps
memory_pressure -Q
```

## 2. Verify a CLI chat

```bash
ollama run qwen3:8b --think=false
```

At the Ollama prompt, enter `/set parameter num_ctx 4096`, then send `Reply in one sentence: what is a CSV file?`. Look for a coherent sentence and enter `/bye` to exit the chat. [Ollama FAQ on context size](https://docs.ollama.com/faq)

## 3. Verify HTTP chat

```bash
curl --noproxy '*' --fail-with-body --silent --show-error --max-time 120 \
  -H 'Content-Type: application/json' --data @- \
  http://127.0.0.1:11434/api/chat <<'JSON'
{
  "model": "qwen3:8b",
  "messages": [
    {"role": "user", "content": "In one sentence, explain what a CSV file is."}
  ],
  "stream": false,
  "think": false,
  "options": {"num_ctx": 4096}
}
JSON
```

Expect a single JSON response with `done: true` and a nonempty `message.content`. The first request may include model load time. The API returns timing fields in nanoseconds if you want to separate loading from generation. [Chat API reference](https://docs.ollama.com/api/chat)

## 4. Verify a structured tool call

```bash
curl --noproxy '*' --fail-with-body --silent --show-error --max-time 120 \
  -H 'Content-Type: application/json' --data @- \
  http://127.0.0.1:11434/api/chat <<'JSON'
{
  "model": "qwen3:8b",
  "messages": [
    {"role": "user", "content": "Call analyze_csv with path sample.csv to calculate summary statistics. Wait for the tool result."}
  ],
  "stream": false,
  "think": false,
  "options": {"num_ctx": 4096, "temperature": 0},
  "tools": [
    {
      "type": "function",
      "function": {
        "name": "analyze_csv",
        "description": "Calculate summary statistics for a CSV in the task workspace.",
        "parameters": {
          "type": "object",
          "properties": {"path": {"type": "string"}},
          "required": ["path"],
          "additionalProperties": false
        }
      }
    }
  ]
}
JSON
```

Look in `message.tool_calls` for an entry whose `function.name` is `analyze_csv` and whose `function.arguments` is `{"path":"sample.csv"}`. A reply that merely describes the call fails this check. The tool schema describes a function for the model to request. The sample file and the function implementation arrive with the agent in Milestone 2. [Ollama tool calling](https://docs.ollama.com/capabilities/tool-calling)

## 5. Check memory while the model is loaded

```bash
ollama ps
memory_pressure -Q
```

Run these shortly after the API request. Record `SIZE`, `PROCESSOR`, and `CONTEXT` from `ollama ps` and compare the host reading with your baseline. `PROCESSOR` shows where Ollama loaded the model, and `CONTEXT` should reflect the requested 4,096 tokens. The host reading includes the rest of macOS and your other apps. If the machine becomes sluggish or memory pressure rises, unload the model and record the readings before changing the configuration. [Context and GPU offload checks](https://docs.ollama.com/context-length)

## Debugging exercise

Compare an unused port with Ollama's port while leaving the app running.

```bash
curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:11433/api/version
curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:11434/api/version
```

A refused connection on `11433` means the client could not reach a listener on that port. A version response on `11434` confirms that Ollama is reachable. If chat still fails, inspect the HTTP response and check `ollama ls` for the exact model tag. If chat works but the tool call is missing, compare the request schema and response with the documented example and record the Ollama version. [Tool calling example](https://docs.ollama.com/capabilities/tool-calling)

## Cleanup and checkpoint

```bash
ollama stop qwen3:8b
ollama ps
```

Stopping the model releases its runtime allocation and keeps the downloaded files for the next session. Quit the app if you also want to stop the HTTP listener. [Ollama CLI reference](https://docs.ollama.com/cli)

Record the chat reply, tool name and arguments, loaded model size and placement, and before/after memory readings in the [learning journal](learning-journal.md). At the checkpoint, explain the difference between a model asking for a tool and an agent running it.

| Term | Role in this project |
| --- | --- |
| Language model | Generates text and can return a structured tool request. |
| Agent | Calls the model, validates requests, runs tools, and records results. |
| Tool | A specific function, such as calculating CSV statistics. |
| Container | Runs the packaged agent process with its dependencies. |
| Pod | The Kubernetes unit that runs the agent container and connects it to storage and networking. |
| Job | Creates and tracks Pods until the finite task completes or its retry or deadline policy ends it. |
