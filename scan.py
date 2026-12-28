"""Hydra Scan 第一步：找重复文件（只读，不删、不移动任何东西）。

用法：
    python scan.py C:\\ D:\\ E:\\ --out reports\\2026-12-28
    python scan.py D:\\ --out reports\\x --list-only      只列清单，看文件都在哪
    python3 scan.py ~ --out ~/报告                       Mac 上，扫自己的个人文件夹

脚本只陈述事实：哪些文件内容完全一样、在哪、多大。
“重不重要、能不能删”不在这里判断，交给 AI 和用户。

判断重复分三步，越往后越慢，所以先用便宜的办法筛：
    1. 大小一样
    2. 头尾各 64KB 的指纹一样（128KB 以下的文件，这一步就等于读完了）
    3. 整个文件的指纹一样  -> 才算重复
算过的指纹存在 cache.db，文件大小和修改时间没变就直接用。
"""
import argparse
import csv
import hashlib
import json
import os
import queue
import sqlite3
import stat
import sys
import threading
import time
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"

# 系统自己的文件夹：完全不进去
SYSTEM_DIRS = {"windows", "$recycle.bin", "system volume information", "recovery",
               "$sysreset", "$winreagent", "windowsapps", "wpsystem", "wudownloadcache",
               "deliveryoptimization", "config.msi"}
if MAC:
    SYSTEM_DIRS = {".trash", ".trashes", ".spotlight-v100", ".fseventsd", ".documentrevisions-v100", ".temporaryitems"}
# Mac 上按完整路径认。/Volumes 是别的硬盘，要扫就单独写明
MAC_SYSTEM = {"/system", "/private", "/dev", "/cores", "/usr", "/bin", "/sbin", "/network", "/volumes"}
MAC_PROGRAM = {"/applications", "/library", "/opt"}
# 程序管理的文件夹：里面有重复是正常的，删了程序会坏
PROGRAM_ROOTS = {"program files", "program files (x86)", "programdata", "steam", "wuthering waves",
                 "riot games", "docker", "devcache", "uv-cache", "ollama-models", "devtools", "jdks",
                 "node", "xampp", "python313", "computer science", "github", "tools", "tool",
                 "drivers", "amd", "esupport", "cursor"}          # 只在盘根目录才算
if MAC:
    PROGRAM_ROOTS = set()
PROGRAM_DIRS = {"appdata", "steamapps", "steamlibrary", "xboxgames", "node_modules",
                "site-packages", "__pycache__", "venv"}           # 在哪里都算
# 看着像一个文件，其实是文件夹（Mac 的应用、照片图库等）。拆开挪里面的东西会弄坏它
PACKAGES = (".app", ".photoslibrary", ".aplibrary", ".musiclibrary", ".tvlibrary", ".imovielibrary", ".fcpbundle",
            ".logicx", ".band", ".bundle", ".framework", ".plugin", ".kext", ".pkg", ".rtfd", ".pages", ".numbers",
            ".key", ".sparsebundle", ".backupbundle", ".lrdata", ".lrlibrary", ".xcodeproj")
# 文件夹里有这些东西，说明整个文件夹是一个代码项目、虚拟环境或 mod，不该拆开单个处理
PROJECT_MARKS = {".git", "package.json", "pyvenv.cfg", "pom.xml", "build.gradle", "cargo.toml",
                 "descriptor.mod", "steam_appid.txt"}
DOCUMENTS = (".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".pdf")
PICTURES = (".jpg", ".jpeg", ".heic", ".png", ".gif", ".webp")

MB = 1024 * 1024
CHUNK = 64 * 1024
OTHER_MIN = 100 * 1024     # 个人文件里，文档和图片以外的类型，满 100KB 才逐个比对
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000   # 只在云端的文件：一读就会触发下载，所以不读
DATALESS = 0x40000000      # Mac 上同样意思的标记（iCloud 等）
IGNORE = ".DS_Store"       # 访达打开文件夹就会自动生成，当它不存在
LINK_TAGS = {0xA000000C, 0xA0000003}       # 符号链接、目录链接（junction）


def long(path):
    """Windows 上加前缀，才能打开超过 260 个字符的路径。"""
    return "\\\\?\\" + path if WINDOWS and not path.startswith("\\\\") else path


def true_path(path):
    """把路径改成硬盘上真正的写法。Windows 和 Mac 不分大小写，Mac 上同一个字还可能有两种编码。"""
    def key(name):
        return unicodedata.normalize("NFC", name).casefold()

    drive, rest = os.path.splitdrive(os.path.abspath(path))
    out = (drive.upper() if len(drive) == 2 else drive) + os.sep
    for part in filter(None, rest.split(os.sep)):
        try:
            names = os.listdir(long(out))
        except OSError:
            names = []
        if part not in names:
            part = next((n for n in names if key(n) == key(part)), part)
        out = os.path.join(out, part)
    return out


def mac_place(path):
    """Mac 上这个文件夹归谁管：system（不进去）、program（程序自己的）、None（普通）。"""
    path = path.lower()
    if path in MAC_SYSTEM:
        return "system"
    parts = path.split("/")
    if path in MAC_PROGRAM or (len(parts) == 4 and parts[1] == "users" and parts[3] in ("library", "applications")):
        return "program"
    return None


def managed(path):
    """在系统、程序或“照片图库”这类东西里面，不能单独挪。整个图库或应用本身不算。"""
    parts = path.lower().split(os.sep)
    if not PROGRAM_DIRS.isdisjoint(parts) or any(p.endswith(PACKAGES) for p in parts[:-1]):
        return True
    if not MAC or parts[1:2] == ["volumes"]:          # /Volumes 下面是外接硬盘，里面是用户自己的文件
        return False
    return any(mac_place("/".join(parts[:i])) for i in range(2, len(parts) + 1))


def cloud_only(name, info):
    return bool(getattr(info, "st_file_attributes", 0) & CLOUD_ONLY or getattr(info, "st_flags", 0) & DATALESS
                or (name.startswith(".") and name.endswith(".icloud")))      # 旧版 iCloud 的占位文件


def digest(text):
    return hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=20).hexdigest()


class Folder:
    __slots__ = ("zone", "files", "subs", "size", "count", "names", "broken")

    def __init__(self, zone):
        self.zone = zone
        self.files = []        # 需要比对的文件：(名字, 大小, 修改时间)
        self.subs = []         # 子文件夹的完整路径
        self.size = 0          # 只算直接放在这里的文件
        self.count = 0
        self.names = ""        # 所有文件“名字+大小”的摘要
        self.broken = False    # 里面有东西没看到


def child_zone(zone, name, at_root):
    if zone != "personal":
        return zone
    name = name.lower()
    if name in PROGRAM_DIRS or name.startswith(".") or name.endswith(PACKAGES) or (at_root and name in PROGRAM_ROOTS):
        return "program"
    return "personal"


def smallest(zone, name, min_size):
    """这个文件至少多大才值得逐个比对。更小的靠“整个文件夹相同”来发现。"""
    name = name.lower()
    if zone == "personal":
        return min_size if name.endswith(DOCUMENTS + PICTURES) else max(min_size, OTHER_MIN)
    return min_size if zone == "project" and name.endswith(DOCUMENTS) else MB


def read_folder(path, zone, is_root, min_size, folders, skipped, todo):
    me = Folder(zone)
    folders[path] = me
    try:
        entries = list(os.scandir(long(path)))
    except OSError as e:
        me.broken = True
        skipped.append((path, "打不开文件夹", str(e.strerror)))
        return
    if zone == "personal" and not PROJECT_MARKS.isdisjoint(e.name.lower() for e in entries):
        zone = me.zone = "project"
    prefix = path if path.endswith(os.sep) else path + os.sep
    lines = []
    for entry in entries:
        name = entry.name
        if name == IGNORE:
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError as e:
            me.broken = True
            skipped.append((prefix + name, "读不到信息", str(e.strerror)))
            continue
        flags = getattr(info, "st_file_attributes", 0)
        if stat.S_ISLNK(info.st_mode) or (flags & 0x400 and info.st_reparse_tag in LINK_TAGS):
            me.broken = True
            skipped.append((prefix + name, "链接", ""))
        elif stat.S_ISDIR(info.st_mode):
            place = mac_place(prefix + name) if MAC else None
            if name.lower() in SYSTEM_DIRS or place == "system":
                me.broken = True
                skipped.append((prefix + name, "系统文件夹", ""))
            elif getattr(info, "st_flags", 0) & DATALESS:      # 一打开就会从云端下载
                me.broken = True
                skipped.append((prefix + name, "只在云端", ""))
            else:
                me.subs.append(prefix + name)
                todo.put((prefix + name, place or child_zone(zone, name, is_root), False))
        elif cloud_only(name, info):
            me.broken = True
            skipped.append((prefix + name, "只在云端", ""))
        elif stat.S_ISREG(info.st_mode):
            size = info.st_size
            me.size += size
            me.count += 1
            lines.append(f"{name.lower()}|{size}")
            if size >= smallest(zone, name, min_size):
                me.files.append((name, size, info.st_mtime_ns))
    lines.sort()
    me.names = digest("\n".join(lines))


def walk(roots, min_size, workers):
    """几个线程一起走。每个线程拿一个文件夹，读完把子文件夹放回队列。"""
    folders, skipped, todo = {}, [], queue.LifoQueue()
    for root in roots:
        todo.put((true_path(os.path.expanduser(root)), "personal", True))

    def work():
        while (job := todo.get()) is not None:
            try:
                read_folder(*job, min_size, folders, skipped, todo)
            except Exception as e:
                skipped.append((job[0], "意外错误", repr(e)))
                folders.setdefault(job[0], Folder(job[1])).broken = True
            finally:
                todo.task_done()

    threads = [threading.Thread(target=work, daemon=True) for _ in range(workers)]
    for t in threads:
        t.start()
    todo.join()
    for _ in threads:
        todo.put(None)
    return folders, skipped


class Cache:
    """记住算过的指纹。full=0 是头尾，full=1 是整个文件。"""

    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS seen(path TEXT, full INT, size INT, mtime INT, "
                        "id TEXT, mark TEXT, PRIMARY KEY(path, full))")
        self.known = {(p, f): (s, m, i, k) for p, f, s, m, i, k in self.db.execute("SELECT * FROM seen")}
        self.new = []

    def get(self, path, full, size, mtime):
        row = self.known.get((path, full))
        return (row[2], row[3]) if row and row[0] == size and row[1] == mtime else None

    def add(self, path, full, size, mtime, answer):
        try:
            path.encode("utf-8")
        except UnicodeEncodeError:
            return
        self.new.append((path, full, size, mtime, *answer))

    def save(self):
        self.db.executemany("INSERT OR REPLACE INTO seen VALUES(?,?,?,?,?,?)", self.new)
        self.db.commit()
        self.new = []


def fingerprint(path, size, full):
    """返回 (文件编号, 指纹)。文件编号用来认出硬链接：同一份数据的两个名字。"""
    h = hashlib.blake2b(digest_size=20)
    with open(long(path), "rb", buffering=0) as f:
        info = os.fstat(f.fileno())
        if info.st_size != size:
            raise OSError(0, "扫描途中文件变了")
        if full or size <= 2 * CHUNK:
            while block := f.read(MB):
                h.update(block)
        else:
            h.update(f.read(CHUNK))
            f.seek(size - CHUNK)
            h.update(f.read(CHUNK))
    return f"{info.st_dev:x}-{info.st_ino:x}", h.hexdigest()


def file_id(path):
    """文件编号。路径写法不同（大小写、链接）时，用它认出其实是同一个文件。"""
    with open(long(path), "rb") as f:
        info = os.fstat(f.fileno())
    return f"{info.st_dev:x}-{info.st_ino:x}"


def split_groups(groups, full, cache, skipped, workers):
    """groups: {(大小, 指纹): [(路径, 修改时间)]}。按指纹再细分，只留两个以上的组。"""
    result, ids, jobs = defaultdict(list), {}, []

    def keep(path, size, mtime, answer):
        ids[path] = answer[0]
        result[(size, answer[1])].append((path, mtime))

    for (size, _), items in groups.items():
        for path, mtime in items:
            answer = cache.get(path, full, size, mtime)
            if answer:
                keep(path, size, mtime, answer)
            else:
                jobs.append((path, size, mtime))
    print(f"  要读 {len(jobs)} 个，用旧指纹 {len(ids)} 个", flush=True)

    def work(batch):
        out = []
        for path, size, mtime in batch:
            try:
                out.append((path, size, mtime, fingerprint(path, size, full), None))
            except OSError as e:
                out.append((path, size, mtime, None, str(e.strerror)))
        return out

    step = 4 if full else 64
    batches = [jobs[i:i + step] for i in range(0, len(jobs), step)]
    done, shown = 0, time.time()
    with ThreadPoolExecutor(workers) as pool:
        for out in pool.map(work, batches):
            for path, size, mtime, answer, error in out:
                if error is not None:
                    skipped.append((path, "读不了内容", error))
                else:
                    keep(path, size, mtime, answer)
                    cache.add(path, full, size, mtime, answer)
            done += len(out)
            if time.time() - shown > 20:
                shown = time.time()
                print(f"  {done}/{len(jobs)}", flush=True)
                cache.save()
    cache.save()
    return {k: v for k, v in result.items() if len(v) > 1}, ids


def sum_up(folders, hash_of):
    """从最里层往外算：每个文件夹的总大小，以及两种“整个文件夹”的指纹。"""
    total, count, by_name, by_content = {}, {}, {}, {}
    for path in sorted(folders, key=lambda p: -p.count(os.sep) - (not p.endswith(os.sep))):
        me = folders[path]
        total[path] = me.size + sum(total[s] for s in me.subs)
        count[path] = me.count + sum(count[s] for s in me.subs)
        subs = [(os.path.basename(s).lower(), s) for s in sorted(me.subs, key=str.lower)]
        if not me.broken and all(s in by_name for _, s in subs):
            by_name[path] = digest(me.names + "".join(f"\n{n}/{by_name[s]}" for n, s in subs))
        if not me.broken and all(s in by_content for _, s in subs):
            marks = [(name.lower(), hash_of.get(os.path.join(path, name))) for name, _, _ in me.files]
            if len(marks) == me.count and all(m for _, m in marks):
                by_content[path] = digest("\n".join(f"{n}|{m}" for n, m in sorted(marks))
                                          + "".join(f"\n{n}/{by_content[s]}" for n, s in subs))
    return total, count, by_name, by_content


def same_folders(signs, total, count, checked, min_size):
    groups = defaultdict(list)
    for path, sign in signs.items():
        if total[path] >= min_size:
            groups[sign].append(path)
    groups = [v for v in groups.values() if len(v) > 1]
    inside = {p for v in groups for p in v}
    # 上一层文件夹也都重复的话，只报上一层
    return [{"size": total[v[0]], "files": count[v[0]], "content_checked": checked, "paths": sorted(v)}
            for v in groups if not all(os.path.dirname(p) in inside for p in v)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("roots", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--min-size", type=int, default=4096, help="文档和图片小于这个大小就不比对（字节）")
    ap.add_argument("--cache", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache.db"))
    ap.add_argument("--list-only", action="store_true")
    sys.stdout.reconfigure(encoding="utf-8")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    start = last = time.time()

    def lap(text):
        nonlocal last
        now = time.time()
        print(f"{text}（{now - last:.0f} 秒）", flush=True)
        last = now

    def save(name, data):
        with open(os.path.join(args.out, name), "w", encoding="utf-8", errors="surrogatepass") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)

    folders, skipped = walk(args.roots, max(1, args.min_size), args.workers)
    lap(f"1. 清单：{sum(f.count for f in folders.values())} 个文件，{len(folders)} 个文件夹")

    by_size = defaultdict(list)
    where = Counter()
    for path, me in folders.items():
        for name, size, mtime in me.files:
            by_size[(size, "")].append((os.path.join(path, name), mtime))
    by_size = {k: v for k, v in by_size.items() if len(v) > 1}
    for items in by_size.values():
        for path, _ in items:
            where[os.sep.join(path.split(os.sep)[:3])] += 1
    lap(f"   大小相同、需要比对的：{sum(where.values())} 个")
    for top, n in where.most_common(12):
        print(f"     {n:>8}  {top}", flush=True)
    if args.list_only:
        return

    cache = Cache(args.cache)
    quick, ids = split_groups(by_size, 0, cache, skipped, args.workers)
    small = {k: v for k, v in quick.items() if k[0] <= 2 * CHUNK}      # 已经读完整了
    large = {k: v for k, v in quick.items() if k[0] > 2 * CHUNK}
    lap(f"2. 头尾：{sum(map(len, quick.values()))} 个仍然相同")
    print(f"   还要完整读 {sum(k[0] * len(v) for k, v in large.items()) / 1e9:.1f} GB", flush=True)
    exact, more = split_groups(large, 1, cache, skipped, args.workers)
    ids.update(more)
    exact.update(small)
    lap("3. 全文比对完")

    hash_of, groups = {}, []
    for (size, mark), items in exact.items():
        for path, _ in items:
            hash_of[path] = mark
        copies = len({ids[p] for p, _ in items})      # 硬链接只算一份
        if copies > 1:
            groups.append({"size": size, "copies": copies, "wasted": size * (copies - 1), "hash": mark,
                           "paths": [{"path": p, "zone": folders[os.path.dirname(p)].zone, "id": ids[p],
                                      "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(t / 1e9))}
                                     for p, t in sorted(items)]})
    groups.sort(key=lambda g: -g["wasted"])

    total, count, by_name, by_content = sum_up(folders, hash_of)
    same = same_folders(by_content, total, count, True, 1)
    known = {p for g in same for p in g["paths"]}
    same += [g for g in same_folders(by_name, total, count, False, MB)
             if not known.issuperset(g["paths"])]
    same.sort(key=lambda g: -g["size"] * (len(g["paths"]) - 1))

    save("duplicates.json", groups)
    save("same_folders.json", same)
    save("dir_sizes.json", dict(sorted(total.items(), key=lambda kv: -kv[1])[:5000]))
    with open(os.path.join(args.out, "skipped.csv"), "w", encoding="utf-8-sig", errors="replace", newline="") as f:
        csv.writer(f).writerows([("path", "reason", "detail"), *skipped])
    lap("4. 写好报告")
    print(f"完成：{len(groups)} 组重复，多占 {sum(g['wasted'] for g in groups) / 1e9:.1f} GB，"
          f"{len(same)} 组相同文件夹，跳过 {len(skipped)} 项，总用时 {time.time() - start:.0f} 秒", flush=True)


if __name__ == "__main__":
    main()
