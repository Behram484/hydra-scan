"""Hydra Scan 第二步：按用户点过头的清单，把东西挪到待删文件夹。不删除任何东西。

用法：
    python move.py 清单_明细.csv --to D:\\to_delete\\2026-12-28 --log 记录.txt        只核对，不挪
    python move.py 清单_明细.csv --to D:\\to_delete\\2026-12-28 --log 记录.txt --go   真的挪
    python move.py --undo 记录.txt                                                  全部挪回原位

挪之前每一项都要重新过三关，有一关不过，这一项就不动：
    1. 文件夹里的文件和清单上一模一样，没有多也没有少
    2. 清单上有副本的，留下的那份还在，两份内容仍然相同
    3. 留下的那份自己不在这次要挪的东西里
"""
import argparse
import csv
import os
import sys
import time
from collections import defaultdict

from scan import IGNORE, WINDOWS, file_id, fingerprint, long

ARROW = "  ->  "


def check(unit, rows, moving, ids):
    if unit != "单个文件":
        now = {os.path.join(d, f) for d, _, fs in os.walk(long(unit)) for f in fs if f != IGNORE}
        listed = {long(r[1]) for r in rows}
        if now != listed:
            return f"和清单对不上：多 {len(now - listed)} 个，少 {len(listed - now)} 个"
    for _, path, size, keep, _ in rows:
        if os.lstat(long(path)).st_size != int(size):
            return f"大小变了：{path}"
        if not keep:
            continue
        if any(keep == m or keep.startswith(m + os.sep) for m in moving):
            return f"留下的那份也在挪动清单里：{keep}"
        if not os.path.exists(long(keep)):
            return f"留下的那份不见了：{keep}"
        a, b = (fingerprint(p, int(size), 1) for p in (path, keep))
        if a[1] != b[1] or a[0] == b[0]:
            return f"内容不再相同：{path}"
        if b[0] in ids:
            return f"留下的那份其实也要挪走：{keep}"
    return None


def disk(path):
    if WINDOWS:
        return os.path.splitdrive(path)[0].lower()
    while not os.path.lexists(path):         # 目标还没建，看它要建在哪个盘上
        path = os.path.dirname(path)
    return os.stat(path, follow_symlinks=False).st_dev


def shift(src, dst):
    if os.path.lexists(long(dst)):
        raise OSError(0, "目标位置已经有同名的东西")
    if disk(src) != disk(dst):
        raise OSError(0, "不在同一个盘，先不挪")
    os.makedirs(long(os.path.dirname(dst)), exist_ok=True)
    os.rename(long(src), long(dst))       # 同一个盘里改位置，不复制内容，要么成功要么没动


def undo(log):
    with open(log, encoding="utf-8-sig") as f:
        pairs = [line.strip()[5:].split(ARROW) for line in f if line.strip().startswith("[OK] ")]
    failed = 0
    for old, new in reversed(pairs):
        try:
            shift(new, old)
            print("挪回", old)
        except OSError as e:
            failed += 1
            print("没挪回", old, e.strerror)
    return failed


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("plan", nargs="?")
    ap.add_argument("--to")
    ap.add_argument("--log")
    ap.add_argument("--go", action="store_true")
    ap.add_argument("--undo")
    args = ap.parse_args()
    if args.undo:
        sys.exit(1 if undo(args.undo) else 0)
    if not (args.plan and args.to and args.log):
        ap.error("要给清单、--to 和 --log")

    units = defaultdict(list)
    with open(args.plan, encoding="utf-8-sig", newline="") as f:
        for row in list(csv.reader(f))[1:]:
            units[row[0] if row[0] != "单个文件" else row[1]].append(row)
    if args.go and os.path.exists(args.log):
        sys.exit(f"记录文件已经存在，不覆盖：{args.log}")

    ids = set()                              # 要挪的每个文件的编号
    for rows in units.values():
        for row in rows:
            try:
                if not os.path.islink(long(row[1])):
                    ids.add(file_id(row[1]))
            except OSError:
                pass                         # 文件不见了等情况，下面逐项核对时会报

    args.to = os.path.abspath(os.path.expanduser(args.to))
    done = bad = size = 0
    log = open(args.log, "x", encoding="utf-8-sig") if args.go else None
    if log:
        log.write(f"===== Hydra Scan 挪动记录 {time.strftime('%Y-%m-%d %H:%M')} =====\n"
                  "说明：每行是 原位置 -> 新位置。没有删除任何东西。想恢复，从新位置移回原位置，"
                  "或运行 move.py --undo 这个文件。\n\n")
    for path, rows in units.items():
        new = os.path.join(args.to, path.replace(":", "", 1) if WINDOWS else path.lstrip(os.sep))
        try:
            problem = check(rows[0][0], rows, units, ids)
            if not problem and args.go:
                shift(path, new)
        except OSError as e:
            problem = e.strerror or str(e)
        if problem:
            bad += 1
            print("[跳过]", path, problem)
        else:
            done += 1
            size += sum(int(r[2]) for r in rows)
            print("[OK]", path)
        if log:
            log.write(f"  [跳过] {path}（{problem}）\n" if problem else f"  [OK] {path}{ARROW}{new}\n")
            log.flush()
    print(f"{'挪走' if args.go else '核对通过'} {done} 项，{size / 1e9:.2f} GB，跳过 {bad} 项")


if __name__ == "__main__":
    main()
