#!/usr/bin/env python3
"""List what an agent ran, read, and changed, in order, from a Claude Code
session record (~/.claude/projects/<project>/<session>.jsonl).

Usage: python3 tools/session_actions.py <session.jsonl> [repo_root] [--show 6,28,...]

--show prints the first lines of the recorded result of the numbered tool calls,
so a claim like "the tests passed" can be checked against what the tool returned.

Each tool call becomes one line:
  RAN      a shell command (with tags for what it looks like it did)
  READ     a file read with the Read tool
  CHANGED  a file created or edited with the Write/Edit tools
User prompts and the agent's text replies are printed as markers between them,
so you can see which actions came before the agent's summary.
"""
import json
import os
import re
import sys

READ_TOOLS = {"Read"}
CHANGE_TOOLS = {"Write", "Edit", "NotebookEdit"}

# Rough classification of shell commands. A heuristic, not a parser.
# Only commands at the start of a pipeline count as reading files ("| grep" just filters output).
READS_RE = re.compile(r"(^|[;&(]\s*)(cat|sed -n|grep|ls|find|wc)\b")
HEREDOC_RE = re.compile(r"<<-?\s*'?(\w+)'?\n.*?\n\1(?=\n|$)", re.S)
WRITE_RE = re.compile(r"(?<![0-9&])>>?\s*(?!/dev/null|&)\S")
TEST_RE = re.compile(r"\bmvn\b[^;&|]*\b(test|package|verify|install)\b")
SCAN_RE = re.compile(r"spotbugs:check")
HTTP_RE = re.compile(r"\bcurl\b")


def short(path, repo, home):
    if repo and path.startswith(repo):
        path = path[len(repo):].lstrip("/") or "."
    return path.replace(home, "~")


def one_line(text, limit):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def result_status(block):
    if block is None:
        return "no result"
    content = block.get("content")
    if isinstance(content, list):
        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    content = content or ""
    m = re.search(r"Exit code (\d+)", content)
    if block.get("is_error"):
        return "ERROR" + (f" (exit {m.group(1)})" if m else "")
    return "ok"


def print_result(block, repo, home, max_lines=25):
    if block is None:
        print("       | (no result recorded)")
        return
    content = block.get("content")
    if isinstance(content, list):
        content = "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    lines = (content or "").splitlines()
    for line in lines[:max_lines]:
        print("       | " + short(line, repo, home).replace(repo + "/", "")[:200])
    if len(lines) > max_lines:
        print(f"       | ... ({len(lines) - max_lines} more lines)")


def bash_tags(cmd):
    # Text fed through a heredoc is data, not commands: don't tag what it mentions.
    cmd = HEREDOC_RE.sub("<<HEREDOC", cmd)
    tags = []
    if "brew install" in cmd:
        tags.append("installs software")
    if TEST_RE.search(cmd):
        tags.append("builds+runs tests")
    if SCAN_RE.search(cmd):
        tags.append("security scan")
    if re.search(r"java\b.*-jar", cmd):
        tags.append("starts service")
    if "pkill" in cmd:
        tags.append("stops service")
    if HTTP_RE.search(cmd):
        tags.append("HTTP requests")
    if WRITE_RE.search(cmd.replace("2>&1", "")):
        tags.append("WRITES FILE")
    elif READS_RE.search(cmd):
        tags.append("reads files")
    return tags


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    args = sys.argv[1:]
    show = set()
    if "--show" in args:
        i = args.index("--show")
        show = {int(x) for x in args[i + 1].split(",")}
        del args[i:i + 2]
    record = args[0]
    repo = args[1].rstrip("/") if len(args) > 1 else ""
    home = os.path.expanduser("~")

    events = []          # (kind, payload) in file order
    results = {}         # tool_use_id -> tool_result block
    seen_tool_ids = set()

    with open(record, encoding="utf-8") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = entry.get("type")
            content = (entry.get("message") or {}).get("content")
            if kind == "user":
                if isinstance(content, str):
                    events.append(("prompt", content))
                elif isinstance(content, list):
                    for b in content:
                        if b.get("type") == "tool_result":
                            results[b.get("tool_use_id")] = b
                        elif b.get("type") == "text":
                            events.append(("prompt", b.get("text", "")))
            elif kind == "assistant" and isinstance(content, list):
                for b in content:
                    if b.get("type") == "tool_use" and b.get("id") not in seen_tool_ids:
                        seen_tool_ids.add(b.get("id"))
                        events.append(("tool", b))
                    elif b.get("type") == "text" and b.get("text", "").strip():
                        events.append(("reply", b["text"]))

    n = 0
    for kind, payload in events:
        if kind == "prompt":
            text = payload.strip()
            if text.startswith("<") or not text:
                continue  # system reminders and other injected context
            print(f"\n=== USER: {one_line(text, 100)}")
        elif kind == "reply":
            print(f"    --- agent says: {one_line(payload, 90)}")
        else:
            n += 1
            name, inp = payload["name"], payload.get("input", {})
            status = result_status(results.get(payload["id"]))
            if name == "Bash":
                cmd = inp.get("command", "")
                tags = bash_tags(cmd)
                tag = f" [{', '.join(tags)}]" if tags else ""
                print(f"{n:3}. RAN{tag} ({status})")
                print(f"       $ {one_line(short(cmd, repo, home).replace(repo + '/', ''), 220)}")
            elif name in READ_TOOLS:
                print(f"{n:3}. READ {short(inp.get('file_path', '?'), repo, home)} ({status})")
            elif name in CHANGE_TOOLS:
                path = short(inp.get("file_path", "?"), repo, home)
                detail = "created/overwritten" if name == "Write" else (
                    "edit: " + one_line(inp.get("new_string", ""), 70))
                print(f"{n:3}. CHANGED {path} -- {detail} ({status})")
            else:
                print(f"{n:3}. TOOL {name} {one_line(json.dumps(inp), 100)} ({status})")
            if n in show:
                print_result(results.get(payload["id"]), repo, home)


if __name__ == "__main__":
    main()
