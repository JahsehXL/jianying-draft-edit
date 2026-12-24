# 剪映草稿编辑与自动审片

一套可在 Codex 中使用的本地 Skill，也可单独运行 Python 脚本。适合在剪映里完成初剪后，把重复调整、局部改版和审片交给 AI，最后回到剪映继续剪。默认使用**标准模式**，在后台生成模拟预览，不操作桌面。

> 非剪映官方项目。只处理可读时间线，不提供解密、绕过访问限制或编辑器实时同步。建议先用副本验证。测试环境为 Windows、剪映专业版 12.0.0.15020、Python 3.12 和 pyJianYingDraft 0.3.1。其他版本、系统、字体和缓存可能产生差异。

## 能做什么

| 任务 | 当前实现 | 限制 |
| --- | --- | --- |
| 接手初剪 | 检查工程、提取可读时间线和嵌套依赖，构建独立草稿 | 主文件不可读时需要可读快照或全轨复合片段。无法保证迁移所有缓存、其他时间线和素材库 |
| 剪辑 | 通过 [pyJianYingDraft](https://github.com/GuanYixuan/pyJianYingDraft) 组装剪辑、文字、音轨和关键帧 | 复杂任务由 Codex 编写针对工程的转换代码。现有曲线、倒放和变速不能直接套用基础推拉函数 |
| 标准审片 | 本地合成视频、混音、原画裁切框、关键点与全片总览，检测暗帧、静音和峰值 | 模拟器不等于原生播放器。转场按硬切，特效、文字、复合声音和人声处理有差异 |
| 纠错 | 按需放大小字、去掉与字幕重复的标题实例、调整竖屏取景避开内嵌字幕，再渲染复查 | 规则可能误报。保全原画有时会缩小人物并增加模糊背景。不会自动改音量或保证审美 |
| 对白推拉 | [跟踪选定区域、分析配音重音、生成缩放与位置关键帧](references/camera.md) | 需独立人声、选定初始框和普通视频片段。不会自动识别说话人或判断语义重音，切镜或丢失特征时可能提前停止 |
| 动效 | 将 HyperFrames 等工具渲染的透明视频放到独立轨道 | 内部动画和文字需回源工程编辑 |

## 安装

将仓库克隆到用户技能目录，或下载发布页的技能 ZIP 并解压成同名目录。下例使用 PowerShell。已安装同名技能时请先备份，避免覆盖自己的修改。

~~~powershell
git clone https://github.com/JahsehXL/jianying-draft-edit.git "$HOME/.codex/skills/jianying-draft-edit"
Set-Location "$HOME/.codex/skills/jianying-draft-edit"
python -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
ffmpeg -version
ffprobe -version
~~~

FFmpeg 和 FFprobe 需另行安装并加入 PATH。只读检查和提取仅需 Python 3.10+ 标准库。中文字体可用环境变量 REVIEW_FONT 指定。语音转录可选安装 faster-whisper 并传入本地模型目录。可选动效需自行准备 HyperFrames 环境。技能不附带模型、字体、素材或会员资源。

## 在 Codex 里使用

开启新会话，提供工作目录、草稿名和修改意图。例如

> 用 $jianying-draft-edit 接手我指定的初剪副本。保留原字幕，按对白做轻微推拉，检查标题是否重复。用标准模式预览并纠错，生成一份能继续编辑的新草稿。

已有工程先在剪映中复制一份。若主文件不可读，可在副本中全选目标轨道、新建复合片段，退出到首页后再检查是否产生可读子草稿。并非所有版本都可行。保留生成时的 JSON 快照，后续手动修改不会自动同步到旧快照。

## 独立运行

以下示例接续安装步骤。在技能目录外创建独立工作区。路径为示例，修改为自己的源目录、草稿库和不存在的输出名称。

~~~powershell
$root = "D:\Drafts\初剪副本"
$work = "D:\Editing\本次审片"
New-Item -ItemType Directory -Path $work
& $python scripts/draft.py inspect $root
# 主文件可读时使用下面一行。复合片段改用实际子草稿文件并附加 --entry 材料ID
& $python scripts/draft.py extract "$root/draft_content.json" --out "$work/base.json"
# 仅审查。允许纠错时按需添加 --fix titles duplicates captions
& $python scripts/review.py "$work/base.json" --root $root --out "$work/review"
~~~

打开 review/report.json、before/overview.jpg 和 before/preview.mp4。标准模式每次最多检查 120 秒，长片需按 --start 与 --duration 分窗。传入 --fix 且有可修正项目时才生成 candidate.json 和 after/。可用 --baseline 保护原有片段 ID。确认修正符合意图后再构建。

~~~powershell
& $python scripts/draft.py check "$work/review/candidate.json" --against "$work/base.json"
& $python scripts/draft.py build "$work/review/candidate.json" --root $root --dest "D:\Drafts\审片修正版"
~~~

快速模式只抽样检查。精细模式先本地预览，需用户同意后由 Codex 使用桌面工具复核，脚本不会自行操作剪映。新草稿仍可能依赖外部原片，请勿移动或删除被引用的文件。

## 文档与测试

[工程往返](references/roundtrip.md) · [剪辑接口](references/editing.md) · [审片参数与证据边界](references/review.md) · [透明动效](references/hyperframes.md)

~~~powershell
$env:PYTHONPATH = (Resolve-Path scripts).Path
& $python -m unittest discover -s tests -v
~~~

**隐私**　脚本用于本地处理，请只使用可信的本地工程。使用 AI 服务审片时，按所选工具的实际数据处理方式授权。不要在 Issue 或提交中附带私人草稿、路径、缓存、授权信息或未经许可的素材。

[MIT 许可证](LICENSE) 适用于本仓库原创代码与文档。依赖、剪映、字体、模型和素材遵循各自的许可。
