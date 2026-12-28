"""用假文件检查 move.py。运行：python test_move.py"""
import csv
import os
import shutil
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(HERE, "_test_move_tmp")
p = lambda *a: os.path.join(TMP, *a)


def write(name, data):
    os.makedirs(os.path.dirname(p(name)), exist_ok=True)
    with open(p(name), "wb") as f:
        f.write(data)


def run(*args):
    return subprocess.run([sys.executable, os.path.join(HERE, "move.py"), *args], capture_output=True, encoding="utf-8")


def tree():
    return {os.path.relpath(os.path.join(d, f), TMP): open(os.path.join(d, f), "rb").read()
            for top in ("src", "keep") for d, _, fs in os.walk(p(top)) for f in fs}


try:
    rows = []
    for unit in ("好", "变了", "多了", "没了"):
        write(f"src/{unit}/a.bin", b"same" * 1000)
        write(f"src/{unit}/日志.txt", b"log")
        write(f"keep/{unit}.bin", b"same" * 1000)
        rows.append([p("src", unit), p("src", unit, "a.bin"), 4000, p("keep", unit + ".bin"), ""])
        rows.append([p("src", unit), p("src", unit, "日志.txt"), 3, "", ""])
    write("src/单.bin", b"one" * 1000)
    write("keep/单.bin", b"one" * 1000)
    rows.append(["单个文件", p("src", "单.bin"), 3000, p("keep", "单.bin"), ""])
    # 两份互相当“留下的那份”：一份都不能挪
    write("src/互1.bin", b"both" * 10)
    write("src/互2.bin", b"both" * 10)
    rows.append(["单个文件", p("src", "互1.bin"), 40, p("src", "互2.bin"), ""])
    rows.append(["单个文件", p("src", "互2.bin"), 40, p("src", "互1.bin"), ""])
    with open(p("plan.csv"), "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([["所属", "文件", "大小", "留下", "核对"], *rows])
    if sys.platform in ("win32", "darwin"):       # 同一个文件换个大小写，也得认出来
        write("src/Case1.bin", b"case" * 10)
        write("src/Case2.bin", b"case" * 10)
        rows.append(["单个文件", p("src", "Case1.bin"), 40, p("src", "CASE2.bin"), ""])
        rows.append(["单个文件", p("src", "Case2.bin"), 40, p("src", "CASE1.bin"), ""])
        with open(p("plan.csv"), "w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows([["所属", "文件", "大小", "留下", "核对"], *rows])
    skip = 7 if sys.platform in ("win32", "darwin") else 5
    # 清单写好以后，情况变了
    write("src/好/.DS_Store", b"finder")          # Mac 上看过一眼文件夹就会多出来，不算变了
    write("src/变了/a.bin", b"diff" * 1000)
    write("src/多了/新文件.docx", b"new")
    os.remove(p("keep", "没了.bin"))

    before = tree()
    args = [p("plan.csv"), "--to", p("out"), "--log", p("log.txt")]
    assert "核对通过 2 项" in run(*args).stdout and tree() == before and not os.path.exists(p("out"))
    out = run(*args, "--go").stdout
    assert "挪走 2 项" in out and f"跳过 {skip} 项" in out, out
    gone = set(before) - set(tree())
    assert gone == {os.path.join("src", "好", ".DS_Store"), os.path.join("src", "好", "a.bin"), os.path.join("src", "好", "日志.txt"), os.path.join("src", "单.bin")}, gone
    assert run("--undo", p("log.txt")).returncode == 0
    assert tree() == before
    print("全部通过")
finally:
    shutil.rmtree(TMP, ignore_errors=True)
