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

### Unity 6 · Package Manager

1. 将本仓库的命令行工具和 Unity 桥接包一起更新。Unity 中打开 Window → Package Management → Package Manager，点 +，选择以下一种方式安装 `com.xinruan.game-qa`。
   - Install package from disk，选择本仓库的 `unity/com.xinruan.game-qa/package.json`。
   - Install package from tarball，选择在该包目录执行 `npm pack` 生成的 tgz。
   - Install package from git URL，包含该目录的版本发布后使用 `https://github.com/Xinruan123/game-qa.git?path=/unity/com.xinruan.game-qa`，团队可在末尾加 `#提交哈希` 固定版本。
2. 已有 Autopilot 的项目可直接复用。缺少时点击 Tools → Game QA → Install Autopilot，等待 UPM 安装和编译完成。
3. 在项目自己的编辑器程序集实现全局静态类 `QaAdapter`，提供公开静态方法 `void Start()`、`bool Ready()`、`string Run(string line)` 和 `string State()`。使用 asmdef 的项目可放在 `Packages/com.<项目名>.game-qa/`，包含 package.json 和引用游戏程序集、限制为 UNITY_EDITOR 的 asmdef。游戏代码在 Assembly-CSharp 时放入项目已有的 Assets/Editor 目录。通用包不引用具体游戏。
4. 配置下方的剧本和项目文件，执行 `./qa.sh check <项目目录> <剧本名>` 和 `./qa.sh run <项目目录> <剧本名>`。UPM 模式不会写入 Assets，控制文件在 `Library/GameQaSession/`。

旧项目迁移时先等待队列空闲并运行 `./qa.sh stop <项目目录>`，保留 Unity。将 `Tools/QA/QaAdapter.cs` 移入第 3 步的程序集，确认旧 `Assets/GameQaGenerated` 中只有自动生成的副本后移除该目录及 .meta，刷新 Unity。未装包的旧项目仍走原生成流程。所有共享队列的客户端都要更新，避免旧版工具再次生成脚本。

在项目里建 `Tools/QA/`，包含以下文件。

- `project.json` 至少包括 `name`（项目名）、`scene`（场景资源路径）和 `readyTimeout`（开局秒数）。旧 `isolate` 字段不再执行。原工程使用真实端口和存档路径，适配器应隔离测试进度。
- `scenarios/*.json`：剧本。

`State()` 返回 JSON，必须有 `player.pos`、`camera.pos`、`camera.yaw`、`camera.pitch`，其余按剧本需要加。
`goTo` 和 `lookAt` 靠这几项工作。可以照抄 Xianxu 和 Doomsday 的写法。

写剧本的规则见 [skill/game-qa/SKILL.md](skill/game-qa/SKILL.md)。

## 目录

- `qa/`：工具本体。service.py 管本机队列，engine.py 管测试生命周期，`link.py` 管和插件通信，`editor.py` 管原工程连接，`scenario.py` 管剧本和判定，`analyze.py` 管 AI，`report.py` 管报告
- `unity/com.xinruan.game-qa` 负责刷新、连接插件和控制 QA Play，`qa/inplace_boot.cs` 仅供旧项目使用
- `unity/com.ramenvr.autopilot`：Autopilot 的 Unity 插件，来源见 `unity/PLUGIN.md`
- `tests/`：`.venv/bin/python -m unittest discover -s tests`
