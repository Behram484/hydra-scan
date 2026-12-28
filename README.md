# Hydra Scan

电脑硬盘满了，让 AI 帮你找出重复的文件，和你商量着整理。

- **只挪，不删。** 多余的文件会先挪到一个“待删”文件夹，最后由你自己删。
- **先问你。** 每一批都先给你看清单，你点头才动。照片、证件、合同这类一定先问。
- **能反悔。** 每次挪动都有记录，一句话就能全部放回原位。

支持 Windows 和 Mac。Mac 版在 GitHub 的 Mac 机器上跑过测试，还没在真人的电脑上用过，第一次用请只扫一个小文件夹试试。

## 需要什么

| 东西 | 说明 |
|---|---|
| Claude 付费账号 | 要用里面的 Claude Code，免费账号不能用。整理会用掉你账号的额度 |
| Claude 桌面版 | [下载页面](https://claude.com/download) |
| Python 3.12 或更新 | [下载页面](https://www.python.org/downloads/)。Windows 安装时勾上 “Add python.exe to PATH”。Mac 自带的通常太旧，也要装 |

不会装 Python 也没关系，AI 发现没有时会先问你，再帮你装。

## 怎么用

1. 在这个页面点绿色的 **Code** 按钮，再点 **Download ZIP**。下载后解压（Windows 右键解压，Mac 双击）。
2. 打开 Claude 桌面版，登录，点上面的 **Code**。
3. 在输入框下面选 **Local**（在这台电脑上运行），再点旁边的文件夹按钮，选刚才解压出来的文件夹。要选里面直接能看到 `SKILL.md` 的那一层。
4. 权限模式建议选 **Manual**，这样 AI 每次要运行命令都会先问你。
5. 输入下面这句话，按回车：

```
读 SKILL.md，照着它帮我整理硬盘。
```

接下来 AI 会问你要扫哪个盘。第一次扫描可能要十几分钟以上，以后会快很多。

## 还可以这样说

- “只看看 D 盘的下载文件夹”
- “我的照片有没有重复的？”
- “什么最占地方？”
- “把刚才挪的全部放回去”

## 你要知道的

- **空间不会马上变多。** 文件只是换了位置。先正常用几天电脑，没发现少东西，再自己把待删文件夹删掉。
- **Mac 上可能腾得更少。** 在访达里复制出来的文件，两份常常共用同一块空间，删掉一份腾不出多少。
- **Mac 会弹窗**问 Claude 能不能访问“桌面”“文稿”“下载”。不允许的话，那个文件夹就扫不到。
- **隐私。** 文件内容在你的电脑上比对。但 AI 看到的文件名和文件夹名会发给 Anthropic（做 Claude 的公司）。为了弄清文件夹有没有在用，AI 也可能看到脚本和配置文件里的几行字。
- **别把结果发给别人。** 扫描报告、清单、记录和 `cache.db` 里有你真实的文件名。
- **AI 会看错。** 点头之前自己看一眼清单，特别是写着“没找到副本”的，那可能是唯一的一份。
- **重要的东西先备份。** 这个工具不能代替备份。

## 做不到的

- 只找内容完全一样的文件。压缩过、改过尺寸的相似照片找不出来。
- 只存在云端、没下载到电脑上的文件不会比对。
- 不会动系统、装好的程序和游戏，也不会动 OneDrive、iCloud 这类同步文件夹。
- Mac 的照片图库里面不会拆开整理。图库里的重复照片，用系统自带的“照片”来查更合适。

## 想在任何文件夹里都能用

把整个文件夹改名为 `hydra-scan`，放进 `C:\Users\你的用户名\.claude\skills\`，Mac 是 `~/.claude/skills/`。没有 `skills` 文件夹就新建一个。以后在 Claude Code 里直接说“硬盘满了，帮我找重复文件”，或者输入 `/hydra-scan`。

## 给懂代码的人

只用 Python 自带的库，不用装别的。

| 文件 | 做什么 |
|---|---|
| `SKILL.md` | 给 AI 的说明 |
| `scan.py` | 扫描，只读。先比大小，再比头尾，最后比整个文件 |
| `plan.py` | 看结果，把想挪的东西变成清单，逐个核对留下的那份 |
| `move.py` | 按清单挪动，挪之前再核对一次。也负责撤销 |
| `usage.py` | 统计一次整理用了多少 token |
| `test_*.py` | 测试，直接运行，例如 `python test_scan.py` |

## 许可证

[MIT](LICENSE)。可以免费用、改、转发，保留许可证里的署名就行。作者不承担使用造成的损失。

## English

Hydra Scan helps you find exact duplicate files and tidy a full disk together with Claude Code. It never deletes anything. Files are moved to a holding folder only after you approve a list, and every move can be undone. Works on Windows and macOS (the macOS version passes automated tests but is new). You need a paid Claude plan and Python 3.12 or newer. Download this folder, open it in the Code tab of the Claude desktop app, and say "Read SKILL.md and help me tidy my disk."
