# Prompt history — retrieve every prompt, in delivery order

A prompt console is only as good as the history it is built from. This folder is the
retrieval method: it pulls every prompt a person sent in a Claude project — to the
orchestrator (project chat) and to each thread — and compiles them into one ordered,
SHA-stamped record that a console, a handoff, or a fresh session can load.

It sits beside [`console-as-code`](../../skills/console-as-code/SKILL.md): the console
assembles the *operating* prompt from blocks; this compiles the *conversation* prompts
from the platform. Same discipline — built, not pasted; stamped, so it can be recomputed.

## 1. Retrieve (inside a Claude project session)

Save each tool result **verbatim** as a JSON file. Do not summarize or re-type bodies.

| Source | Tool call | Save as |
|---|---|---|
| Orchestrator | `read_project_chat(full_bodies=true, limit=100)` — follow `cursor` until `has_more` is false | `raw/chat-<n>.json` |
| Thread list | `list_threads(limit=100)` — follow `next_cursor` | `raw/threads.json` |
| Each thread | `read_thread(thread_id=…, order="oldest_first", full_bodies=true, limit=100)` — follow `cursor` | `raw/thread-<slug>-<n>.json` |

Read **every** thread in the list, including done and resolved ones. Pass
`full_bodies=true` or long prompts come back cut at ~8 KB.

## 2. Compile

```bash
python3 -I ops/prompt-history/compile_prompt_history.py \
  --chat raw/chat-1.json \
  --thread raw/thread-design-1.json --thread raw/thread-atlas-1.json \
  --threads raw/threads.json \
  --author-id <user id from the messages> \
  --project "<project name>" \
  --out history/<project>-prompt-history
```

Outputs `<out>.jsonl` (one prompt per line) and `<out>.md` (numbered table + full text).

## 3. What the script enforces (not advice)

- **Prompts only.** Keeps `author == "user"`; agent replies, status cards and routing
  notices are dropped. `--author-id` narrows to one person.
- **Each prompt once.** A thread root is the same message as the chat post that started
  it; it is kept once and marked `project chat + thread (started it)`.
- **Routing is followed.** When the orchestrator routes a chat message into a thread
  (`message_routed` card), the prompt is filed under that thread and marked `(routed)`.
- **Delivery order.** Sorted by the platform's `created_at`, ties broken by id.
- **Stamped.** The `.md` header carries `sha256` of the `.jsonl`; re-running on the same
  dumps reproduces it byte for byte.

Advisory (not checked by the script): that you fetched *every* page and *every* thread.
State the counts you fetched when you report the result.

## 4. Verify

```bash
python3 -I ops/prompt-history/compile_prompt_history.py \
  --chat ops/prompt-history/fixtures/chat.json \
  --thread ops/prompt-history/fixtures/thread-a.json \
  --threads ops/prompt-history/fixtures/threads.json --out /tmp/fx
# expect: compiled 3 prompts ... sha256:c1be3ce21745e6586d02aa84e1817352f78499cbd01072ab5f2ac4cbd07ea828
```

The fixture covers a thread root seen twice, a routed chat message, and a dropped agent card.

## Privacy

Compiled histories contain the person's own words. This repository is public: keep
compiled histories in project files or a private repo, never in this tree. Only the
method and the synthetic fixture live here.
