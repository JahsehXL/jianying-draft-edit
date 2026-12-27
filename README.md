# 剪映草稿编辑与自动审片

[English](docs/README.en.md) · [下载技能包](https://github.com/JahsehXL/jianying-draft-edit/releases/latest) · [SKILL.md](SKILL.md) · [JSON 接口](references/api.md) · [AGPL-3.0-only](LICENSE)

一套通用的剪映本地剪辑 **Agent Skill**。把剪辑需求直接告诉你的 AI 助手（Codex、Antigravity、Cursor 等支持 Agent Skills 的桌面助手均可使用），AI 会负责理解意图、分析画面与声音、调用本地脚本完成修改和后台模拟审片，最后交回一个**保留原工程、可继续在剪映精剪的新草稿**。

> 把第二段配音调低 3 dB，开头的标题改成“今天的咖啡”。说到重点时轻轻推近，不挡脸和字幕。先看预览，有问题就改，最后给我一个新草稿。

无需绑定指定模型，也不调用剪映付费服务。非剪映官方项目。

## v0.5 本地版

- [多轨与精确帧计划](references/plans.md)支持剪点保护、拟音替换、字幕高亮、花字和独立音轨。已有草稿可以按时间范围检查。
- [编辑原生样式](references/styling.md)和[素材库同步](references/media-sync.md)支持在现有工程上进行定点修改。
- 本地可查 18 类资源。新增五类离线索引来自 capcut-mate，仅包含元数据。来源、改动、许可证和署名见[索引说明](assets/catalog/README.md)。贴纸等查询命中不等于可用素材。
- 本项目使用本机 Python 和 pyJianYingDraft，不安装额外的剪映组件。可写回范围限已关闭的可读明文工程，复杂子工程仍走独立构建。

## 能做什么

默认交付独立草稿。指定写回时支持[明文工程备份、暂存、写回和恢复](references/transaction.md)。可用 `python -B scripts/check_install.py` 运行临时工程自检。

| 任务 | 已支持 | 需要注意 |
| --- | --- | --- |
| [字幕操作](references/subtitle-ops.md) | 继承样式、关键词高亮、向上滑动入场 | 单样式文本，动画需本机预设 |
| [原生操作](references/native-ops.md) | 定点换素材、资源查询、复合片段特写、动态矩形 | 蒙版需本机模板，原生效果需在客户端复核 |
| 从素材起稿 | 视频、图片、音轨、顺接、叠层、常速变速、部分转场 | 需要本机可读素材与有效源区间 |
| 改已有剪辑 | 裁短、移动、移除单个实例，改音量、标题、位置、缩放、旋转和透明度 | 默认不联动后续片段，复杂转场和已有动画会触发保护 |
| 扩展剪辑 | AI 可直接结合 `pyJianYingDraft` 编写项目专用 Python 处理滤镜、蒙版、批量出片等 | 需本机已装 `pyJianYingDraft` 并在独立工作目录运行 |
| 对白推拉 | 分析独立配音，在选定区域跟踪角色，规划缩放与位置关键帧 | 需先选初始框；声学重音不代表语义，不做说话人识别 |
| 自动审片 | 时间线检查、预览视频、原画裁切框、OCR、暗帧、静音和峰值提示 | 单窗最长 120 秒；转场按硬切模拟，嵌套声音、字体和专属特效可能有差异 |
| 可选纠错 | 放大小字、去掉重复标题实例、保全被裁掉的内嵌字幕，再次生成预览 | 有意强调可能误报；保全字幕可能缩小人物并增加模糊背景 |
| 动效包装 | 将透明视频作为独立轨道加入工程（可选搭配 HyperFrames） | 动效内部文字需要在源工程里改 |

**不支持解密、实时热更新、原工程无损覆盖或保证全部特效与剪映 100% 一致。** 剪映保存后若主文件不可读，可在副本中把目标轨道建成复合片段、退回首页后再读取子草稿；不同剪映版本结果可能不同。

## 安装与准备

1. 从 [Release 页面](https://github.com/JahsehXL/jianying-draft-edit/releases/latest) 下载 `jianying-draft-edit.zip`，解压后放到你的 AI 助手读取技能的目录（例如 `.agents/skills/jianying-draft-edit`、`.codex/skills/jianying-draft-edit` 或项目内的技能目录）。
2. 确保本机已安装 Python 3.10+，以及 FFmpeg / FFprobe 并加入 `PATH`。
3. 在技能目录或你的项目虚拟环境中安装依赖（以下以 Windows PowerShell 为例）：

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py scripts/jy.py doctor
```

*仅做草稿探查、检查和提取时只需要 Python 3.10+ 标准库；不要把你的剪映工程或私人素材放在技能安装目录下。*

安装完成后，直接在对话中告诉 AI 你的剪映工程路径和修改想法即可。如果所用助手未自动加载技能，直接让它先读取技能目录下的 `SKILL.md`。

## 验证环境

功能设计参考 [OneGuoZexin/jianying-local-edit](https://github.com/OneGuoZexin/jianying-local-edit) 的公开操作流程，使用本项目的 Python 接口独立实现。

本地验证环境为 Windows、Python 3.12、[pyJianYingDraft](https://github.com/GuanYixuan/pyJianYingDraft) 0.3.1，仓库配置了 Ubuntu 与 Windows 双平台 CI。历史样稿在剪映专业版 12.0.0.15020 中抽查过；其他剪映版本与操作系统请以实测为准。

## 参考文档

- [JSON 操作接口](references/api.md) · [初剪交接与草稿构建](references/roundtrip.md) · [自定义 Python 编辑](references/editing.md)
- [标准审片与纠错](references/review.md) · [人物跟踪与对白运镜](references/camera.md) · [HyperFrames 动效](references/hyperframes.md)
- [版本记录](CHANGELOG.md) · [贡献与测试](CONTRIBUTING.md)

请只处理有权使用的本地工程与素材。新草稿可能继续引用外部原片。不要在公开 Issue 或提交里附上私人草稿、路径、凭据、未授权素材或预览图。

## 许可证

Copyright © 2026 JahsehXL。自 v0.3.0 起，本仓库原创代码与文档采用 [GNU AGPL v3 only](LICENSE)（SPDX：`AGPL-3.0-only`）。历史发布 [v0.2.0](https://github.com/JahsehXL/jianying-draft-edit/tree/v0.2.0) 保留当时的 MIT 许可。第三方依赖、模型、字体、剪映和媒体素材各自遵循原有许可。
