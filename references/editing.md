# 剪辑与审片

## 先看本机能力

用项目的 Python 导入 pyJianYingDraft。用 dir、inspect.signature、help、包内源码查看与任务有关的接口、枚举和类型。优先从当前版本生成小样，观察导出的字段与真实工程差异。可用能力远多于随附脚本的便利函数。检查新素材是否需要额外资源、会员、缓存或授权。

以下示例采用 pyJianYingDraft 0.3.1。项目代码将此技能的 scripts 目录加入 sys.path 后导入 draft。工作目录、输入与输出由调用方显式指定。不要把任务代码写回分享包。

~~~python
import pyJianYingDraft as j
import draft as d

# 在提取的工程上单独加标题。start_us 和 length_us 均为微秒。
doc = d.read(base_file)
caption = j.TextSegment(title, j.Timerange(start_us, length_us))
d.append_layer(doc, "text", "开场标题", [caption])
d.write(edited_file, doc)
~~~

添加声音可将片段换成 j.AudioSegment(str(audio_path), j.Timerange(start_us, length_us), volume=gain)，轨道类型用 audio。音量按线性倍率计算，调整已有片段时可乘以 10 ** (dB / 20)。同一轨道上避免不兼容的重叠，需同时发声时分轨。append_layer 适合独立新轨，限制在当前时间线范围内；扩展时长请先规划整体结束点和关联轨道。调用后按稳定 ID 重新获取内部对象。它默认将视觉元素放在最上层，可显式指定 render_index，按目标版本核对实际遮挡。不要无意盖住字幕。

新建工程可在全新输出目录使用以下结构，自选分辨率和帧率。

~~~python
s = j.DraftFolder(str(library_dir)).create_draft(new_name, width, height, fps=fps)
video, bgm = s.append_tracks([j.TrackSpec(j.TrackType.video, "主画面"),
                              j.TrackSpec(j.TrackType.audio, "音乐")])
s.add_segment(j.VideoSegment(str(source), j.Timerange(0, length_us)), video)
s.add_segment(j.AudioSegment(str(music), j.Timerange(0, length_us), volume=0.3), bgm)
s.save()
~~~

先确认两种媒体都够长。0.3.1 的文字片段有时引用未序列化的 speed，随附 append_layer 会按实际 clip.speed 补齐。遇到其他悬空引用时应找到原材料对象，避免简单删掉引用。

## 根据实际要求剪辑

- 结构、节奏、口播：以表演、语义、动作连贯和声音为依据。改切点时分别计算源素材和目标区间，维护跨轨同步、附属字幕、入出动画、转场余量、音效和标记。删除一段后决定保留空隙还是让后续片段整体前移。处理嵌套时逐级换算时间。抽查切点前后，避免切掉字头、尾音或反应镜头。
- 字幕、花字、翻译：定位实际片段的 material_id，核实不同片段是否共享文字材料。富文本 content 可能是嵌套 JSON 字符串。改字后维护样式范围、逐字时间和原生字数索引，检查断行和安全区。只改一处时避免修改共享对象的全部使用者。
- BGM、混音、拟音：按源切入点、淡入淡出、音量包络、静音、变速和人声分离状态还原听感。保留对白可懂度。单独听人声、音乐和混音，检查削波、节拍和突变。
- 转场、滤镜、贴纸、蒙版、变速及其他效果：按当前库或同版本原生样例挂接材料和引用。保留用户已有属性和未知字段。检查资源是否在目标机器可用，以及速度变化是否影响时长。需要原生可编辑时不得默默换成整段烘焙视频。
- 参考片：分析镜头长度、运动方向、停顿、构图与音画关系。迁移表达手法并适配新素材，不机械照抄时间点。

## 已验证的运镜时间基准

Windows 剪映 12.0.0.15020 上，普通正向 1 倍速裁切视频的缩放、位置曲线采用源时间。微秒 time_offset = source_timerange.start + 片段内部时间。片段摆放到主轨的 target_timerange.start 用于定位编辑点，不直接加到曲线时间。例：源起点 16633333，片内 0.5 秒的点写为 17133333。不要对已是源时间的点再次加偏移。

对没有缩放动画、等比缩放的普通素材，可调用 d.add_zoom(seg, [(0,1.0),(500000,1.2),(1100000,1.0)])。点位必须落在当前片段内。原始缩放 133.33% 乘以 1.2 约等于剪映显示 160%。位置关键帧需同时考虑画布中心、原偏移和脸部位置。已有曲线、静帧、倒放、变速、裁切蒙版或独立轴缩放需另行处理。若只让角色放大，应定位实际视频子轨，避免带动字幕和包装。

## 看听与验收

用 FFprobe 确认帧率、音轨和素材时长。按项目需要用 FFmpeg、OpenCV 或可用的视频理解工具看听关键段落，先做带前后余量的局部预览。对比同一帧的构图、运动峰值、字幕与对白、节拍和混音。未听取时只描述波形等实际检查结果。不能将独立渲染的预览当作剪映原生渲染。若获准操作剪映，在新版上查看时间线、选中目标内层片段，检查关键帧和数值，保存重开后再次核实。
