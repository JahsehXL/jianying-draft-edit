# 原生滤镜、特效和文字动效

`styling.apply(doc, op, root=None)` 对现有可读时间线返回独立副本，不修改输入。动作以片段 `id` 定位，仅接收唯一顶层片段。除花字由本地 `catalog.exact("flower", name)` 查询外，资源名使用 pyJianYingDraft 的精确枚举名或原生名称。会员资源会被拒绝。默认传入 `resource_path`，路径必须是本地存在且包含资源 ID 目录的完整绝对路径。

```json
{"op":"filter","id":"视频片段ID","name":"1980","intensity":35,"resource_path":"C:/缓存/7127828208690433311/资源目录"}
{"op":"video_effect","id":"视频片段ID","name":"原生特效名","resource_path":"C:/缓存/资源ID/资源目录"}
{"op":"transition","id":"前一个片段ID","name":"原生转场名","duration":0.4,"resource_path":"C:/缓存/资源ID/资源目录"}
{"op":"text_animation","id":"文字片段ID","name":"向上滑动","phase":"in","duration":0.3,"resource_path":"C:/缓存/资源ID/资源目录"}
{"op":"flower","id":"文字片段ID","name":"花字精确名称","resource_path":"C:/缓存/资源ID/资源目录"}
```

滤镜强度取值为 0 至 100。转场需相邻片段连续且前一片段尚无转场，时长不得超过两边片段。动画支持 `phase` 为 `in`、`out` 或 `loop`，现有同类型动画与关键帧不会被覆盖，出入场时间不能相互重叠。文字动画的本地资源目录需要 `config.json` 和 `anim.prefab`。花字需要本地目录索引和标注免费的资源。新增内容使用独立 ID，并保留先前的滤镜、特效与其他片段引用。

明确接受剪映自行获取缺失资源时，可省略 `resource_path` 并传入 `"allow_uncached":true`。此时草稿只含资源标识，不保证剪映能下载或渲染。此选项不会联网，也不将无效的本地路径视为有效资源。未开启该选项时缺少资源会报错。

这些操作只保证结构及资源引用检查，剪映版本差异、素材效果、转场视觉与导出需要原生验收。不要对真实工程直接调用，应先遵循技能的预演、备份及独立草稿流程。
