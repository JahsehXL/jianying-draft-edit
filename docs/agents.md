# Agent 接入与工作区

自然语言由宿主 AI 理解。脚本接收结构化参数，不接受待执行的命令字符串。可选择 Skill、CLI 或 MCP 中的一条路径。使用本地工具前确认用户授权的目录和素材。

## 读取技能

把解压得到的 jianying-draft-edit 目录放入宿主发现技能的位置（例如 `.agents/skills/`、`.codex/skills/` 或其他支持 Agent Skills 的目录），或让助手直接读取 SKILL.md。不要把剪映工程放在技能安装目录下。宿主识别不了技能时，把以下内容交给能运行 Python 的助手。

> 先阅读项目的 SKILL.md，用安装目录下的 Python 运行 scripts/jy.py doctor 和 capabilities。根据我的自然语言要求，先读取目标时间线和原画，按 docs/api.md 生成结构化请求。对已有稿先预演，再写独立工作稿，按标准模式审片，有需要就纠错并对比。最后生成未占用的新草稿目录，保留原稿。只报告实际验收过的内容。

## 第一个项目

在仓库目录运行。准备一段至少 3 秒的本地视频，放到 media/source.mp4。以下示例故意使用相对路径，CLI 以工作目录为起点，媒体路径以请求的 root 为起点。

~~~powershell
$py = ".\.venv\Scripts\python.exe"
New-Item -ItemType Directory -Force output
& $py scripts/jy.py examples/create.json
& $py scripts/jy.py examples/describe.json
& $py scripts/jy.py examples/review.json
~~~

查看 output/review/before/preview.mp4 和 output/review/report.json。确认后再运行以下命令生成本地独立目录。想出现在剪映首页时，请事先把 build.json 的 out 改成实际草稿库下未使用的完整路径，不要简单搬动已写入绝对路径的草稿。

~~~powershell
& $py scripts/jy.py examples/build.json
~~~

要改已有稿时先运行 inspect 和 extract。describe 返回可用 ID 和 sha256。根据内容替换 examples/edit.json 的 ID，再运行预演。确认结果后去掉 dry_run 并设定新的 out。重复测试请选择新名称。

## 本地 MCP

这是本项目的选装适配器，基于 [Python MCP SDK](https://github.com/modelcontextprotocol/python-sdk)，仅使用本地 stdio。不会自动注册到其他客户端，也不会调用剪映的付费服务。

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp.txt
~~~

在支持本地 stdio 的客户端中配置。把下例的三个绝对路径替换为自己的 Python、脚本和专用工作目录。不同客户端外层配置可能不同。

~~~json
{
  "mcpServers": {
    "jianying-draft-edit": {
      "command": "D:/Tools/jianying-draft-edit/.venv/Scripts/python.exe",
      "args": ["-B", "D:/Tools/jianying-draft-edit/scripts/agent_server.py", "--workspace", "D:/EditProject"]
    }
  }
}
~~~

- jy_capabilities 返回支持的接口和操作。调用 jy_request 时把单个 JSON 请求放入 request 参数。例如 {"request":{"action":"doctor"}}。
- 在专用目录下用子目录（如 media、source）放置信任的素材和源工程，不要把源工程直接平铺在工作区根目录（否则 build 写入 output 时会因目标在源目录内部而被拒绝）。服务创建 output，写操作限于其直接子项。素材和引用必须留在工作区内。复杂嵌套草稿的构建留给 CLI 单独检查。MCP 生成的工程不自动注册到剪映库。
- jy_preview 可把审片图发给调用客户端，例如 {"review":"output/review","stage":"before","board":"overview"}。调用前可先看 review 返回的 boards 字段确认实际生成了哪些图（stage 可选 before 或 after，board 可选 overview、details 或 source）。必须确认用户允许将画面交给该客户端及其模型。同理，describe 返回的字幕和媒体名称也可能进入模型上下文。
- 服务以启动者的系统权限运行。只使用专门的可信目录，不要指向主目录、磁盘根、密钥目录或含未知链接的共享目录。路径检查不能替代操作系统隔离。不要在处理期间替换文件或链接。CLI 同样只适合可信本地工程。

## 个性化编辑

先通过 capabilities 查询，不把操作清单当成创作上限。需要滤镜、蒙版、复杂混剪、单词时间轴、定制动效等功能时，支持本地代码的助手可以在工作目录用 pyJianYingDraft 编写针对该工程的转换，复用检查、审片和独立构建。MCP 本身不提供任意代码执行。
