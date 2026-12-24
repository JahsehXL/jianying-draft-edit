# 版本记录

## v0.3.0

- 重构为通用 Agent Skill（适配 Codex、Antigravity、Cursor 等支持 Agent Skills 的助手），补齐中英文说明与结构化 JSON 接口参考。
- 新增 `scripts/jy.py` 统一入口及 11 项声明式操作，覆盖添加视频、图片、音轨、文字，替换文字，变换、增益、移动、裁剪、移除和基础推拉。
- 支持读取画布与片段完整状态（ID、当前变换、音量、变速、转场）、`dry_run` 预演、`sha256` 快照校验、独立输出和审片结果汇总（视频暗帧/突变、音频问题、接触表清单与修正前后对比）；加强重复片段 ID、帧率、音量和路径边界检查。
- 精简技能发行包（不含测试与开发文档），仓库新增 Ubuntu + Windows 双平台 GitHub Actions CI。
- 自本版本起原创代码与文档采用 AGPL-3.0-only。旧版保留其原始许可证。

## v0.2.0

- 剪映草稿往返、模拟预览、可选纠错、透明叠层、独立人声重音候选与选区跟踪。
- [原版 MIT 许可证](https://github.com/JahsehXL/jianying-draft-edit/blob/v0.2.0/LICENSE)。
