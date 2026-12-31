# game-qa

Unity 6 项目通用的自动化测试工具：按剧本自动开游戏、操作、截图和慢放录像，由程序判定功能对错，AI 只负责指出画面上的可疑点。

所有项目都在**指定的原工程目录**测试，不创建测试工程副本。优先连接该目录已打开的 Unity，否则按 ProjectVersion.txt 打开原工程。遇到手动 Play 或其他 Autopilot 连接时保留现场。

## 用法

```
./qa.sh check <项目目录> [剧本名]          只检查剧本格式
./qa.sh run   <项目目录> <剧本名>          排队执行并复用原工程 Unity
./qa.sh run   <项目目录> --all             排队跑全部剧本
./qa.sh preview <报告目录或原图>            本地生成轻量预览，不启动 Unity
./qa.sh status <项目目录>                查看 worker、Unity 进程和队列
./qa.sh cancel <项目目录> <任务ID>        取消指定任务
./qa.sh restart <项目目录>               排队重新连接并开局验证
./qa.sh stop <项目目录>                  停止空闲队列服务，保留 Unity
./qa.sh mute  <项目目录> <编号> <原因>     不再列出某条已知报错
./qa.sh clean <项目目录>                   已禁用，拒绝删除工程
```

`run` 支持 `--repeat N` 重复执行和 `--no-ai` 只做程序判定。兼容旧参数 `--cold` 和 `--keep-open`，每轮均重新连接、刷新资源、等待编译并重新开局，保留 Unity 进程。

Claude、Codex 和其他客户端按 `Tools/QA/project.json` 的 `name` 共享本机先进先出队列。不同名称独立排队。同名 worktree 轮流在各自实际目录运行，各用对应编辑器。以轮到任务时磁盘上的文件为准，包含未提交改动。

单个剧本限时 30 分钟，排队时间另算。客户端断开会取消任务，AI 看图在客户端完成。任务结束只退出 QA 启动的 Play，恢复原启动场景设置。服务空闲 30 分钟后退出，Unity 保持打开。有任务时拒绝 stop。

报告在 `<项目>/Library/GameQA/<时间>-<任务ID>-<剧本>/report.html`。全部通过时退出码为 0。

**看图验收**：读取 `result.json` 后，运行 `./qa.sh preview "<报告目录>"`，按输出顺序查看拼图（最长边 960px、JPEG 质量 75）。首次使用会在工具的 `.venv` 中按需安装 Pillow。预览保存在 `~/Library/Caches/game-qa/previews/`，不改动报告和原图。录像默认每段选至多 6 帧，动作验收用 `--all-frames` 逐帧检查；细节不清时用 `./qa.sh preview "<原图路径>" --crop X Y 宽 高` 无损裁剪。

使用 AI 技能时，请将技能目录链接到本仓库的 `skill/game-qa/`，或同步整个目录（含 `scripts/`）。仓库更新后，重新加载技能即可使用默认的轻量看图流程。

结论分三种：**通过**；**失败**（功能不符合要求）；**无法完成**（编译、开局、准备没到位，不算游戏缺陷）。

AI 分析调用命令行版 `claude`，要先在终端运行 `claude` 登录一次。没登录时报告照出，只是没有 AI 部分。

## 接入新项目

复用已有的 `com.ramenvr.autopilot` 包。缺失时按项目包管理约定在原工程接入，可在 `Packages/manifest.json` 的 dependencies 中加入 `"com.ramenvr.autopilot": "https://github.com/ramenvr/autopilot.git?path=/plugin/unity/com.ramenvr.autopilot#60ddaaf5b39110bb87ea1b580b201b9d25f9742e"`。等待 Unity 导入和编译完成。

将 `/Assets/GameQaGenerated/` 和 `/Assets/GameQaGenerated.meta` 加到工程的 Git 忽略规则。首次运行自动生成仅在 UNITY_EDITOR 编译的 GameQaBridge.cs 和 QaAdapter.cs。若后台 Unity 未自动导入，刷新该编辑器资源。控制文件在 `Library/GameQaSession/`。

在项目里建 `Tools/QA/`，包含以下文件。

- `project.json` 至少包括 `name`（项目名）、`scene`（场景资源路径）和 `readyTimeout`（开局秒数）。旧 `isolate` 字段不再执行。原工程使用真实端口和存档路径，适配器应隔离测试进度。
- `QaAdapter.cs` 定义静态类，实现 `Start()`、`Ready()`、`Run(string)`、`State()`。
- `scenarios/*.json`：剧本。

`State()` 返回 JSON，必须有 `player.pos`、`camera.pos`、`camera.yaw`、`camera.pitch`，其余按剧本需要加。
`goTo` 和 `lookAt` 靠这几项工作。可以照抄 Xianxu 和 Doomsday 的写法。

写剧本的规则见 [skill/game-qa/SKILL.md](skill/game-qa/SKILL.md)。

## 目录

- `qa/`：工具本体。service.py 管本机队列，engine.py 管测试生命周期，`link.py` 管和插件通信，`editor.py` 管原工程连接，`scenario.py` 管剧本和判定，`analyze.py` 管 AI，`report.py` 管报告
- `qa/inplace_boot.cs` 负责刷新、连接插件和控制 QA Play
- `unity/com.ramenvr.autopilot`：Autopilot 的 Unity 插件，来源见 `unity/PLUGIN.md`
- `tests/`：`.venv/bin/python -m unittest discover -s tests`
