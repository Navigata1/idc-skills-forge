#!/usr/bin/env python3
"""Compile a person's prompt history from Claude project dumps, in delivery order.

Inputs are the raw JSON results of the project tools, saved verbatim to files:
  --chat    read_project_chat pages   ({"messages": [...]})           (repeatable)
  --thread  read_thread pages         ({"thread_id": ..., "messages": [...]})  (repeatable)
  --threads list_threads result       ({"sessions": [{thread_id, title}, ...]}) (optional)

Rules (enforced by this script, not advice):
  * only messages with author == "user" are prompts (agent replies, status cards and
    routing notices are dropped); --author-id narrows to one person
  * a message is kept once, by id, even when it appears in both the chat and a thread
    (a thread root is the same message as the chat post that started it)
  * order is created_at ascending, ties broken by id -- the order the platform recorded
  * the outputs are stamped with the sha256 of the JSONL, so a reader can recompute it

Outputs: <out>.jsonl (one prompt per line) and <out>.md (readable, numbered).
Standard library only. Run with `python3 -I`.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--chat", action="append", default=[], help="read_project_chat JSON page")
    ap.add_argument("--thread", action="append", default=[], help="read_thread JSON page")
    ap.add_argument("--threads", help="list_threads JSON (for thread titles)")
    ap.add_argument("--author-id", help="keep only this user id")
    ap.add_argument("--project", default="", help="project name for the header")
    ap.add_argument("--out", required=True, help="output path stem, e.g. history/api-connect")
    args = ap.parse_args(argv)

    titles = {}
    if args.threads:
        for s in load(args.threads).get("sessions", []):
            titles[s["thread_id"]] = s.get("title", "")

    prompts = {}

    def take(msg, where, thread_id):
        if msg.get("author") != "user":
            return
        if args.author_id and msg.get("author_id") != args.author_id:
            return
        rec = prompts.setdefault(msg["id"], {
            "id": msg["id"],
            "created_at": msg["created_at"],
            "author": msg.get("author_name", ""),
            "thread_id": thread_id,
            "thread_title": titles.get(thread_id, ""),
            "seen_in": [],
            "starts_thread": False,
            "routed_to_thread": False,
            "attachments": [a.get("filename", "") for a in msg.get("attachments", [])],
            "body": msg.get("body", ""),
        })
        if where not in rec["seen_in"]:
            rec["seen_in"].append(where)

    routed = {}  # chat message id -> thread it was routed into by the orchestrator
    for path in args.chat:
        for m in load(path).get("messages", []):
            if m.get("author") == "agent":
                try:
                    card = json.loads(m.get("body", ""))
                except (ValueError, TypeError):
                    continue
                if isinstance(card, dict) and card.get("kind") == "message_routed":
                    for mid in card.get("message_ids", []):
                        routed[mid] = card.get("thread_root_id", "")
                continue
            take(m, "project chat", m.get("thread_id", m["id"]))
    for mid, tid in routed.items():
        if mid in prompts and tid:
            prompts[mid]["thread_id"] = tid
            prompts[mid]["routed_to_thread"] = True
    for path in args.thread:
        page = load(path)
        tid = page.get("thread_id", "")
        for m in page.get("messages", []):
            take(m, "thread", tid)
            if m["id"] == tid and m["id"] in prompts:
                prompts[m["id"]]["starts_thread"] = True

    # A chat prompt that started a thread lives in that thread; fill its title.
    for rec in prompts.values():
        if rec["thread_id"] in titles:
            rec["thread_title"] = titles[rec["thread_id"]]
            if rec["id"] == rec["thread_id"]:
                rec["starts_thread"] = True

    ordered = sorted(prompts.values(), key=lambda r: (r["created_at"], r["id"]))
    for n, rec in enumerate(ordered, 1):
        rec["seq"] = n

    def where(r):
        w = " + ".join(r["seen_in"])
        return w + (" (routed)" if r["routed_to_thread"] else "")

    jsonl = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in ordered)
    sha = hashlib.sha256(jsonl.encode("utf-8")).hexdigest()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".jsonl").write_text(jsonl, encoding="utf-8")

    lines = [
        f"<!-- prompt-history -- {len(ordered)} prompts -- sha256(jsonl):{sha} -->",
        f"# Prompt history{(' -- ' + args.project) if args.project else ''}",
        "",
        "Every prompt the person sent, to the orchestrator (project chat) and to each thread,",
        "in the order the platform recorded them (UTC). Agent replies are omitted.",
        "",
        "| # | Sent (UTC) | Delivered to | Thread |",
        "|---|---|---|---|",
    ]
    for r in ordered:
        lines.append(f"| {r['seq']} | {r['created_at']} | {where(r)} | {r['thread_title'] or '-'}"
                     f"{' (started it)' if r['starts_thread'] else ''} |")
    lines.append("")
    for r in ordered:
        lines += [
            f"## {r['seq']}. {r['created_at']} -- {where(r)}"
            f"{(' -> ' + r['thread_title']) if r['thread_title'] else ''}",
            "",
            f"`{r['id']}`" + (f" · attachments: {', '.join(r['attachments'])}" if r["attachments"] else ""),
            "",
            r["body"].rstrip(),
            "",
        ]
    out.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")
    print(f"compiled {len(ordered)} prompts -> {out}.md / {out}.jsonl  sha256:{sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
