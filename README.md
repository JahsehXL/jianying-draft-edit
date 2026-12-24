# 剪映草稿编辑与自动审片

[English](docs/README.en.md) · [下载技能包](https://github.com/JahsehXL/jianying-draft-edit/releases/latest) · [Agent 接入](docs/agents.md) · [JSON 接口](docs/api.md) · [AGPL-3.0-only](LICENSE)

把初剪交给 AI，拿回一个可以继续调整的剪映草稿。可以从本地素材新建，也可以接手可读的时间线。默认在后台生成预览、检查问题和制作副本，保留原工程。

> 把第二段配音调低 3 dB，开头的标题改成“今天的咖啡”。说到重点时轻轻推近，不挡脸和字幕。先看预览，有问题就改，最后给我一个新草稿。

AI 助手负责理解这类请求、选镜和判断审美。这个项目提供本地工具，完成可重复的操作并返回检查结果。无需绑定指定模型或剪映官方 MCP。非剪映官方项目。

## 怎么接入

| 你的助手支持 | 入口 | 适合场景 |
| --- | --- | --- |
| 读取 Agent Skills | [SKILL.md](SKILL.md) | 解压技能包，由助手按说明工作 |
| 运行本地程序 | [JSON CLI](docs/api.md) | 命令行、自动化流程、其他语言的程序 |
| 本地 MCP stdio | [可选 MCP 服务](docs/agents.md#本地-mcp) | 工具发现、发起剪辑请求、获取审片图 |
| 仅聊天，无法调用本地工具 | [请求示例](examples) | 可拟定方案，不能直接改电脑上的文件 |

## 能改什么

| 任务 | 已支持 | 需要注意 |
| --- | --- | --- |
| 从素材起稿 | 视频、图片、音轨、顺接、叠层、常速变速、部分转场 | 需要本机可读素材与有效源区间 |
| 改已有剪辑 | 裁短、移动、移除单个实例，改音量、标题、位置、缩放、旋转和透明度 | 默认不联动后续片段，复杂转场和已有动画会触发保护 |
| 对白推拉 | 分析独立配音，在选定区域跟踪角色，规划缩放与位置关键帧 | 需选初始框。声学重音不代表语义，不做说话人识别 |
| 自动审片 | 时间线检查、预览视频、原画裁切框、OCR、暗帧、静音和峰值提示 | 每个窗口最多 120 秒。转场按硬切模拟，嵌套声音、字体和专属特效可能有差异 |
| 可选纠错 | 放大小字、去掉重复标题实例、保全被裁掉的内嵌字幕，再次生成预览 | 有意强调可能误报。保全字幕可能缩小人物并增加模糊背景 |
| 动效包装 | 将透明视频作为独立轨道加入工程 | 动效内部文字需要在源工程里改 |

**不支持解密、实时热更新、原工程无损覆盖或保证全部效果一致。** 编辑器保存后若主文件不可读，可以尝试在副本中把目标轨道建成复合片段，退出到首页再检查子草稿。不同版本结果可能不同。生成时保留的快照不会同步之后的手改。

## 快速开始

下载发布页的 ZIP 后解压，在含 SKILL.md 的目录打开终端。下面以 Windows PowerShell 为例，另行安装 FFmpeg 与 FFprobe 并放入 PATH。

~~~powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py scripts/jy.py doctor
& $py scripts/jy.py capabilities
~~~

让助手读取 [SKILL.md](SKILL.md)，或者把整个目录放到助手支持的技能路径。需要 MCP 时另装 requirements-mcp.txt。使用 CLI 的助手可先跑[第一个项目](docs/agents.md#第一个项目)，无需注册技能。若只做草稿探查、检查和提取，可以用 Python 3.10+ 标准库。

本地验证环境为 Windows、Python 3.12、[pyJianYingDraft](https://github.com/GuanYixuan/pyJianYingDraft) 0.3.1。历史样稿在剪映专业版 12.0.0.15020 中抽查过。新版接口已做程序和模拟预览测试，其他客户端、剪映版本与操作系统需另行验证。

## 深入使用

- [Agent 接入与隐私](docs/agents.md) · [请求字段、操作与错误](docs/api.md)
- [初剪交接与草稿构建](references/roundtrip.md) · [自定义 Python 编辑](references/editing.md)
- [审片和纠错](references/review.md) · [人物跟踪与对白运镜](references/camera.md) · [HyperFrames 动效](references/hyperframes.md)
- [贡献和测试](CONTRIBUTING.md) · [版本说明](CHANGELOG.md)

请只处理有权使用的本地工程。新草稿可能继续引用外部原片。不要在公开 Issue 或提交里附上私人草稿、路径、凭据、未授权素材或预览图。

## 许可证

Copyright © 2026 JahsehXL。自 v0.3.0 起，本仓库原创代码与文档使用 [GNU AGPL v3 only](LICENSE)，SPDX 标识为 AGPL-3.0-only。历史发布 [v0.2.0](https://github.com/JahsehXL/jianying-draft-edit/tree/v0.2.0) 保留当时的 MIT 许可。依赖、模型、字体、剪映和媒体各自遵循原有许可。
