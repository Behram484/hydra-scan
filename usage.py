"""统计 Hydra 在 Claude Code（桌面版）里用了多少 token 和时间。只读。

用法：
    python usage.py                              当前会话，从头到现在
    python usage.py --since "2026-12-28 14:22"   只算这个时间以后的
    python usage.py --session <会话编号>

数字来自 Claude Code 存在本机的会话记录（用户文件夹下的 .claude/projects）。
这个格式不是公开约定，以后版本可能会变；读不到时会直接报错，不会编一个数字。
"""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

FIELDS = {"input_tokens": "新输入",
          "cache_creation_input_tokens": "写入缓存",
          "cache_read_input_tokens": "读取缓存",
          "output_tokens": "输出"}


def find_session(session):
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    session = session or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        sys.exit("不知道是哪个会话，请用 --session 指定")
    found = list(base.glob(f"*/{session}.jsonl"))
    if not found:
        sys.exit(f"找不到会话记录：{session}")
    main = max(found, key=lambda p: p.stat().st_mtime)
    return [main, *(main.parent / session).glob("subagents/**/*.jsonl")]   # 子任务也算


def read_replies(paths, since):
    """每条回复只留一份。同一条回复会在记录里出现好几次，直接相加会多算。"""
    replies = {}
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue            # 正在写的最后一行可能不完整
                message = row.get("message") if row.get("type") == "assistant" else None
                if not message or not message.get("usage") or not row.get("timestamp"):
                    continue
                when = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
                if since and when < since:
                    continue
                usage = {k: message["usage"].get(k) or 0 for k in FIELDS}
                old = replies.get(message["id"])
                if old:
                    usage = {k: max(usage[k], old["usage"][k]) for k in FIELDS}
                replies[message["id"]] = {"model": message.get("model"), "usage": usage, "when": when}
    return list(replies.values())


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--session")
    ap.add_argument("--since", help="本机时间，例如 2026-12-28 14:22")
    args = ap.parse_args()
    since = datetime.fromisoformat(args.since).astimezone() if args.since else None

    replies = read_replies(find_session(args.session), since)
    if not replies:
        sys.exit("这段时间里没有 AI 回复的记录")
    times = [r["when"].astimezone() for r in replies]
    print(f"{min(times):%Y-%m-%d %H:%M} 到 {max(times):%H:%M}，AI 回复 {len(replies)} 次")
    for model in sorted({r["model"] for r in replies}):
        mine = [r["usage"] for r in replies if r["model"] == model]
        print(f"{model}：" + "，".join(f"{name} {sum(u[k] for u in mine):,}" for k, name in FIELDS.items()))


if __name__ == "__main__":
    main()
