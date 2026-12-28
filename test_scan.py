"""用自造的小文件夹检查 scan.py。运行：python test_scan.py"""
import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import scan as scanner

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(HERE, "_test_tmp")
DATA, OUT = os.path.join(TMP, "data"), os.path.join(TMP, "out")


def write(name, content):
    path = os.path.join(DATA, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    return path


def load(name):
    with open(os.path.join(OUT, name), encoding="utf-8") as f:
        return json.load(f)


def short(path):
    return os.path.relpath(path, DATA).replace("\\", "/")


link = os.path.join(DATA, "照片链接")
try:
    big = os.urandom(300_000)
    write("照片/a.jpg", big)
    write("照片/a (1).jpg", big)
    almost = bytearray(big)
    almost[150_000] ^= 1
    write("照片/只差中间一个字节.jpg", bytes(almost))
    for name in "甲乙丙":
        write(f"{name}/x/1.pdf", b"hello")
        write(f"{name}/2.pdf", b"world")
    write("丙/多一个.txt", b"only here")
    write("零碎/1.dat", b"tiny")
    write("零碎/2.dat", b"tiny")                    # 小的非文档：不逐个比对
    write("空/e1", b"")
    write("空/e2", b"")
    os.link(write("硬/原.bin", b"h" * 900_000), os.path.join(DATA, "硬/硬链接.bin"))
    write("node_modules/m1", b"q" * 5000)
    write("node_modules/m2", b"q" * 5000)
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", link, os.path.join(DATA, "照片")],
                       check=True, stdout=subprocess.DEVNULL)
    else:
        os.symlink(os.path.join(DATA, "照片"), link)
    write("甲/.DS_Store", b"finder")              # Mac 自动生成的，不影响“整个文件夹相同”
    for name in ("图库1", "图库2"):
        write(f"{name}/我的.photoslibrary/originals/p.jpg", b"p" * 1_500_000)

    large = os.urandom(5_000_000)                # 走“先头尾、再全文”的路
    write("大/1.bin", large)
    write("大/2.bin", large)
    changed = bytearray(large)
    changed[2_500_000] ^= 1
    write("大/只差中间.bin", bytes(changed))
    write("项目1/.git/HEAD", b"ref")
    write("项目1/a.txt", b"z" * 2_000_000)
    write("项目2/.git/HEAD", b"ref")
    write("项目2/a.txt", b"z" * 2_000_000)
    write("项目2/小.txt", b"hello")               # 项目里的小文件不单独比对

    def scan():
        done = subprocess.run([sys.executable, os.path.join(HERE, "scan.py"), DATA, "--out", OUT, "--min-size", "1",
                               "--cache", os.path.join(TMP, "cache.db")],
                              check=True, capture_output=True, encoding="utf-8")
        return done.stdout

    scan()

    found = sorted(sorted(short(p["path"]) for p in g["paths"]) for g in load("duplicates.json"))
    assert found == sorted([
        ["照片/a (1).jpg", "照片/a.jpg"],                       # 只差一个字节的不在里面
        sorted(["甲/x/1.pdf", "乙/x/1.pdf", "丙/x/1.pdf"]),
        sorted(["甲/2.pdf", "乙/2.pdf", "丙/2.pdf"]),
        ["大/1.bin", "大/2.bin"],
        ["项目1/a.txt", "项目2/a.txt"],
        ["图库1/我的.photoslibrary/originals/p.jpg", "图库2/我的.photoslibrary/originals/p.jpg"],
    ]), found
    zones = {short(p["path"]): p["zone"] for g in load("duplicates.json") for p in g["paths"]}
    assert zones["图库1/我的.photoslibrary/originals/p.jpg"] == "program" and zones["照片/a.jpg"] == "personal", zones
    folders = [sorted(short(p) for p in g["paths"]) for g in load("same_folders.json")]
    assert sorted(["甲", "乙"]) in folders, folders
    assert not any("丙" in g for g in folders), folders         # 丙 多一个文件，整体不算相同

    assert "要读 0 个" in scan()                  # 第二次全部用旧指纹
    write("大/2.bin", bytes(changed))             # 大小没变、内容变了：不能再用旧指纹
    os.utime(os.path.join(DATA, "大/2.bin"), (1, 1))
    scan()
    again = [sorted(short(p["path"]) for p in g["paths"]) for g in load("duplicates.json")]
    assert ["大/2.bin", "大/只差中间.bin"] in again and ["大/1.bin", "大/2.bin"] not in again, again

    # Mac 的规则，不需要真的 Mac 也能查
    place = scanner.mac_place
    assert [place(p) for p in ("/System", "/Volumes", "/Applications", "/Users/amy/Library", "/Users/amy/Documents",
                               "/Users/amy/Documents/Library")] == ["system", "system", "program", "program", None, None]
    if sys.platform == "darwin":
        assert [scanner.managed(p) for p in ("/Volumes/U盘/照片/a.jpg", "/Users/amy/Documents/a.jpg",
                "/Users/amy/Library/a", "/private/var/a", "/Volumes/U盘/图.photoslibrary/a")] == [False, False, True, True, True]
    flag = lambda **kw: SimpleNamespace(**kw)
    assert scanner.cloud_only("a.jpg", flag(st_flags=0x40000000)) and not scanner.cloud_only("a.jpg", flag(st_flags=0))
    assert scanner.cloud_only(".a.jpg.icloud", flag()) and scanner.cloud_only("a.jpg", flag(st_file_attributes=0x400000))
    if sys.platform in ("win32", "darwin"):       # 大小写写错，也要认出硬盘上真正的名字
        assert scanner.true_path(os.path.join(DATA, "NODE_modules", "M1")) == os.path.join(DATA, "node_modules", "m1")
    print("全部通过")
finally:
    if os.path.isdir(link):
        os.rmdir(link) if os.name == "nt" else os.unlink(link)      # 先拆链接，只删链接本身
    shutil.rmtree(TMP, ignore_errors=True)
