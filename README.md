# game-qa

Unity 6 项目通用的自动化测试工具：按剧本自动开游戏、操作、截图和慢放录像，由程序判定功能对错，AI 只负责指出画面上的可疑点。

工具在**工程副本**里跑（`~/Library/Caches/game-qa/<项目>_QA`），不动正在开发的工程，编辑器开着也能用。

## 用法

```
./qa.sh check <项目目录> [剧本名]          只检查剧本格式
./qa.sh run   <项目目录> <剧本名>          跑一个剧本
./qa.sh run   <项目目录> --all             跑全部剧本，每个重新开一局
./qa.sh mute  <项目目录> <编号> <原因>     不再列出某条已知报错
./qa.sh clean <项目目录>                   删除副本
```

`run` 的选项：`--repeat N` 重复几遍，`--no-ai` 只做程序判定，`--keep-open` 跑完不关副本编辑器。

报告在 `<项目>/Library/GameQA/<时间>-<剧本>/report.html`。全部通过时退出码为 0。

结论分三种：**通过**；**失败**（功能不符合要求）；**无法完成**（编译、开局、准备没到位，不算游戏缺陷）。

AI 分析调用命令行版 `claude`，要先在终端运行 `claude` 登录一次。没登录时报告照出，只是没有 AI 部分。

## 接入新项目

在项目里建 `Tools/QA/`：

- `project.json`：起始场景、开局超时，以及只在副本里做的替换（`isolate`，用来换联机端口）。
- `QaAdapter.cs`：静态类，实现 `Start()`、`Ready()`、`Run(string)`、`State()`。平时不参与编译，跑测试时才拷进副本。
- `scenarios/*.json`：剧本。

`State()` 返回 JSON，必须有 `player.pos`、`camera.pos`、`camera.yaw`、`camera.pitch`，其余按剧本需要加。
`goTo` 和 `lookAt` 靠这几项工作。可以照抄 Xianxu 和 Doomsday 的写法。

写剧本的规则见 [skill/game-qa/SKILL.md](skill/game-qa/SKILL.md)。

## 目录

- `qa/`：工具本体。`link.py` 管和插件通信，`clone.py` 管副本，`scenario.py` 管剧本和判定，`analyze.py` 管 AI，`report.py` 管报告
- `unity/com.gameqa.boot`：启动包，让副本自动进 Play
- `unity/com.ramenvr.autopilot`：Autopilot 的 Unity 插件，来源见 `unity/PLUGIN.md`
- `tests/`：`.venv/bin/python -m unittest discover -s tests`
