"""用假文件把 扫描 -> 清单 -> 挪动 -> 撤销 走一遍。运行：python test_plan.py"""
import csv
import os
import shutil
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(HERE, "_test_plan_tmp")
p = lambda *a: os.path.join(TMP, *a)


def write(name, data):
    os.makedirs(os.path.dirname(p(name)), exist_ok=True)
    with open(p(name), "wb") as f:
        f.write(data)


def run(script, *args):
    return subprocess.run([sys.executable, os.path.join(HERE, script), *args], capture_output=True, encoding="utf-8")


def plan(name, *items):
    write(name + ".txt", "\n".join(items).encode("utf-8"))
    return run("plan.py", p("out"), "--items", p(name + ".txt"), "--out", p(name + ".csv"))


try:
    photo = os.urandom(1_200_000)          # 相同文件夹满 1 MB 才会报
    for home in ("正式", "备份"):
        write(f"data/{home}/照片.jpg", photo)
        write(f"data/{home}/小.dat", b"tiny")            # 太小，扫描不逐个比对，靠相同文件夹找到
    write("data/半份/照片.jpg", photo)
    write("data/OneDrive/照片.jpg", photo)               # 排在前面，但不该选它当留下的那份
    write("data/半份/只有这里有.docx", b"only")
    write("data/硬/原.bin", b"h" * 900_000)
    link = [p("data", "硬", "链接.bin")]
    try:
        os.link(p("data", "硬", "原.bin"), link[0])
    except OSError:                                      # U 盘常用的 exFAT 没有硬链接
        link = []
    write("data/node_modules/x.bin", b"x")
    for home in ("Main", "Spare"):
        write(f"data/{home}/big.bin", photo[::-1])
    write("data/我的.photoslibrary/p.jpg", b"p")
    write("data/备份/.DS_Store", b"finder")               # 不进清单，也不拦着挪
    scan = run("scan.py", p("data"), "--out", p("out"), "--min-size", "1", "--cache", p("cache.db"))
    assert scan.returncode == 0, scan.stderr
    top = run("plan.py", p("out"), "--show", "5")
    assert top.returncode == 0 and "备份" in top.stdout, top.stdout + top.stderr

    done = plan("一", p("data", "备份"), p("data", "半份"), *link)
    assert done.returncode == 0, done.stderr
    with open(p("一.csv"), encoding="utf-8-sig", newline="") as f:
        keep = {os.path.relpath(r[1], p("data")).replace("\\", "/"): r[3] and os.path.relpath(r[3], p("data")).replace("\\", "/")
                for r in list(csv.reader(f))[1:]}
    if not link:
        keep["硬/链接.bin"] = ""
    assert keep == {"备份/照片.jpg": "正式/照片.jpg", "备份/小.dat": "正式/小.dat", "半份/照片.jpg": "正式/照片.jpg",
                    "半份/只有这里有.docx": "", "硬/链接.bin": ""}, keep      # 硬链接不算副本
    assert "没找到副本 1 个" in done.stdout, done.stdout

    both = plan("二", p("data", "正式"), p("data", "备份"), p("data", "半份"), p("data", "OneDrive"))      # 全挪走：不能互相当副本
    assert both.returncode == 0 and "留下的在" not in both.stdout, both.stdout
    disk = [[HERE]] if os.path.ismount(HERE) else []       # 放在外接硬盘最外层跑时，整块硬盘也不能挪
    for bad in (*disk, [p("data", "没有")], [p("data"), p("data", "备份")], [p("data", "node_modules")],
                [p("data", "我的.photoslibrary", "p.jpg")], [os.path.expanduser("~")],
                [os.path.dirname(os.path.expanduser("~"))]):
        assert plan("坏", *bad).returncode != 0 and not os.path.exists(p("坏.csv"))
    assert plan("一", p("data", "备份")).returncode != 0                      # 不覆盖旧清单

    if sys.platform in ("win32", "darwin"):      # 大小写写错时，也不能让两份互相当副本
        wrong = plan("大小写", p("data", "MAIN"), p("data", "spare"))
        assert wrong.returncode == 0 and "留下的在" not in wrong.stdout, wrong.stdout + wrong.stderr
        one = plan("大小写一份", p("data", "SPARE"))
        assert "留下的在 " + p("data", "Main") in one.stdout, one.stdout + one.stderr

    args = [p("一.csv"), "--to", p("待删"), "--log", p("记录.txt")]
    assert f"核对通过 {2 + len(link)} 项" in run("move.py", *args).stdout and os.path.exists(p("data", "备份"))
    assert f"挪走 {2 + len(link)} 项" in run("move.py", *args, "--go").stdout and not os.path.exists(p("data", "备份"))
    assert run("move.py", "--undo", p("记录.txt")).returncode == 0 and os.path.exists(p("data", "备份", "小.dat"))
    print("全部通过")
finally:
    shutil.rmtree(TMP, ignore_errors=True)
