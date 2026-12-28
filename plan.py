"""Hydra Scan 中间一步：看扫描结果，把“想挪的东西”变成 move.py 用的清单。只读，不挪不删。

用法：
    python plan.py 报告文件夹 --show 30                        最占地方的重复（--only 路径 只看某处）
    python plan.py 报告文件夹 --items 想挪的.txt --out 清单.csv    每行一个文件或文件夹，写出清单

每个要挪的文件都会重新读一遍，和留下的那份逐一核对。没找到副本的会单独数出来，要给用户看。
"""
import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict

from scan import IGNORE, file_id, fingerprint, long, managed, true_path

# 有几份可以留时，路径里带这些字的排在后面：同步文件夹、下载、临时、备份、待删
WEAK = ("onedrive", "icloud", "google drive", "dropbox", "download", "下载", "temp", "tmp", "临时",
        "backup", "备份", "副本", "copy", "to_delete", "appdata", "cloudstorage", "mobile documents")
HOME = os.path.expanduser("~")
HOME_FOLDERS = {"desktop", "documents", "downloads", "pictures", "movies", "music", "videos"}


def load(report, name):
    with open(os.path.join(report, name), encoding="utf-8", errors="surrogatepass") as f:
        return json.load(f)


def inside(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def show(report, top, only):
    hit = lambda paths: not only or any(inside(p, only) for p in paths)
    print("== 相同的文件夹（内容核对过 = 每个文件都比过；只比名字 = 名字和大小相同，内容没全比）")
    for g in [g for g in load(report, "same_folders.json") if hit(g["paths"])][:top]:
        print(f"{g['size'] / 1e6:.0f} MB x {len(g['paths'])}，{g['files']} 个文件，"
              f"{'内容核对过' if g['content_checked'] else '只比名字'}")
        for p in g["paths"][:6]:
            print("   ", p)
    groups = [g for g in load(report, "duplicates.json") if hit([p["path"] for p in g["paths"]])]
    print("\n== 相同的文件")
    for g in groups[:top]:
        print(f"多占 {g['wasted'] / 1e6:.0f} MB，{g['copies']} 份，每份 {g['size'] / 1e6:.1f} MB")
        for p in g["paths"][:6]:
            print(f"    [{p['zone']}] {p['modified']} {p['path']}")
    where = Counter()
    every = [p["path"] for g in groups for p in g["paths"]]
    drives = {os.path.splitdrive(p)[0] for p in every}
    # 只扫了一个很深的文件夹时，从共同的上一层往下数，不然全挤在一行
    depth = max(4, os.path.commonpath(every).count(os.sep) + 2) if len(drives) == 1 else 4
    for g in groups:
        for p in g["paths"]:
            where[os.sep.join(p["path"].split(os.sep)[:depth])] += g["size"]
    print("\n== 重复的文件都在哪（按每份大小相加，含留下的那份）")
    for folder, size in where.most_common(top):
        print(f"{size / 1e6:10,.0f} MB  {folder}")


def read_items(path):
    with open(path, encoding="utf-8-sig") as f:
        items = [true_path(os.path.expanduser(line.strip().strip('"'))) for line in f if line.strip()]
    for a in items:
        if not os.path.lexists(long(a)):
            sys.exit(f"找不到：{a}")
        if os.path.dirname(a) == a or os.path.ismount(long(a)):
            sys.exit(f"不能挪整个盘：{a}")
        home, low = HOME.lower(), a.lower()
        if inside(home, low) or (os.path.dirname(low) == home and os.path.basename(low) in HOME_FOLDERS):
            sys.exit(f"这是你的个人文件夹本身，不能整个挪：{a}")
        if managed(a):
            sys.exit(f"这是程序自己管的文件夹，不挪：{a}")
        if os.path.islink(long(a)) or os.path.isjunction(long(a)):
            sys.exit(f"这是链接，不挪：{a}")
        if any(a != b and inside(a, b) for b in items) or items.count(a) > 1:
            sys.exit(f"重复写了，或者已经包含在另一行里：{a}")
    return items


def make(report, items, out):
    copies = defaultdict(list)
    for g in load(report, "duplicates.json"):
        paths = [p["path"] for p in g["paths"]]
        for p in paths:
            copies[p] = paths
    twins = [g["paths"] for g in load(report, "same_folders.json")]
    moving = lambda p: any(inside(p, a) for a in items)

    def files_in(item):
        if not os.path.isdir(long(item)):
            return [item]
        return sorted(os.path.join(d, f)[len(long(item)) - len(item):]
                      for d, _, fs in os.walk(long(item)) for f in fs if f != IGNORE)

    ids = set()                          # 要挪的每个文件的编号：留下的那份不能是其中之一
    for item in items:
        for path in files_in(item):
            try:
                if not os.path.islink(long(path)):
                    ids.add(file_id(path))
            except OSError:
                pass

    def candidates(path):
        yield from sorted(copies.get(path, ()), key=lambda p: sum(w in p.lower() for w in WEAK))
        for paths in twins:              # 小文件没有逐个比对，去“相同的文件夹”里找同一个位置的那份
            for home in paths:
                if inside(path, home):
                    yield from (p + path[len(home):] for p in paths if p != home)

    def kept(path, size):
        mine, tried = None, set()
        if os.path.islink(long(path)):
            return ""
        for other in candidates(path):
            if other in tried or moving(other):
                continue
            tried.add(other)
            try:
                if os.stat(long(other)).st_size != size:
                    continue
                mine = mine or fingerprint(path, size, 1)
                its = fingerprint(other, size, 1)
            except OSError:
                continue
            if its[1] == mine[1] and its[0] not in ids:      # 编号相同是同一个文件或硬链接，不算另一份
                return other
        return ""

    rows = []
    for item in items:
        single = not os.path.isdir(long(item))
        mine = []
        for path in files_in(item):
            size = os.lstat(long(path)).st_size
            keep = kept(path, size)
            mine.append(["单个文件" if single else item, path, size, keep, "内容一致" if keep else "没有副本"])
        rows += mine
        alone = sorted((r for r in mine if not r[3]), key=lambda r: -r[2])
        print(f"{sum(r[2] for r in mine) / 1e6:.1f} MB，{len(mine)} 个文件  {item}")
        for folder, n in Counter(os.path.dirname(r[3]) for r in mine if r[3]).most_common(2):
            print(f"    留下的在 {folder}（{n} 个）")
        if alone:
            print(f"    没找到副本 {len(alone)} 个，{sum(r[2] for r in alone) / 1e6:.1f} MB，最大的几个：")
            for r in alone[:5]:
                print(f"      {r[2] / 1e6:.2f} MB  {r[1]}")
    with open(out, "x", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([("所属", "要挪的文件", "大小(字节)", "留下的那份", "核对"), *rows])
    print(f"合计 {len(items)} 项，{sum(r[2] for r in rows) / 1e6:,.0f} MB，写进 {out}。还没有挪。")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("report")
    ap.add_argument("--show", type=int, metavar="N")
    ap.add_argument("--only")
    ap.add_argument("--items")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.show:
        show(args.report, args.show, args.only and true_path(os.path.expanduser(args.only)))
    elif args.items and args.out:
        if os.path.exists(args.out):
            sys.exit(f"清单已经存在，不覆盖：{args.out}")
        make(args.report, read_items(args.items), args.out)
    else:
        ap.error("要给 --show，或者 --items 和 --out")


if __name__ == "__main__":
    main()
