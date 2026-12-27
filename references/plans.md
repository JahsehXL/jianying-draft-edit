# 多轨计划与已有剪辑计划

以 [jianying-local-edit v0.3.1](https://github.com/OneGuoZexin/jianying-local-edit/tree/eeb290df5a9543a3269f3dbfbd439f9ebf14ea66) 的公开计划为参考。这里使用本技能的 JSON 入口，时间以秒为主，帧区间、微秒和毫秒字段另行标明。

## 从素材新建

把上游新建计划放入 create.spec。保留原来的 add_video、add_audio、add_image 写法。省略 op 时，clips 按后缀区分视频和图片，audio 为本地音频。多条字幕可以放在同一轨道。每条需要 start、duration、text，可以传 track、size、bold、x、y、highlight、color、flower、intro、outro、loop。颜色为 #RRGGBB，单条字幕的花字和关键词高亮互斥。主画面、音轨和字幕不要复用同一个轨道名。

~~~json
{
  "action":"create","root":"D:/Media","out":"D:/Work/plan.json",
  "spec":{
    "width":1920,"height":1440,"fps":30,
    "clips":[{"path":"对话.mp4","start":0,"duration":3,"in":2,"track":"主画面"}],
    "audio":[{"path":"提示音.wav","start":0,"duration":0.5,"volume":0.4}],
    "captions":[
      {"start":0,"duration":1,"text":"普通字幕"},
      {"start":1,"duration":1,"text":"高亮字幕","highlight":"高亮","color":"#FFC229"},
      {"start":2,"duration":1,"text":"原生花字","flower":{"name":"立体综艺花字","allow_uncached":true}}
    ]
  }
}
~~~

先用 dry_run 并省略 out。生成可读 JSON 后 review、build。clips 可指定 filter、effect、transition，按[原生样式](styling.md)传资源名与本机资源目录，如 {"name":"_1980","resource_path":"完整缓存目录","intensity":35}。转场和动画可传 duration。只传名称时需要显式设置 spec.allow_uncached=true，生成资源 ID 引用，剪映是否可加载以本机为准。脚本不会下载素材。旧格式 add_video / add_image 自带的 transition 字段继续沿用原来的库行为。

矩形由 spec.mask_template 提供本机模板绝对路径。在视频行写入 "mask":{"type":"矩形","size":0.65,"rect_width":0.8,"keys":[{"t":0,"center_x":-50,"width":600},{"t":2,"center_x":50,"width":850}]}。size 和 rect_width 为素材高宽比例，keys 中中心相对素材中心，向右和向下为正，中心和宽高为像素，rotation 为角度，feather 为 0–100。省略的属性沿用前值。rectangle 直接操作采用另一套归一化单位，见[原生操作](native-ops.md)。普通矩形和模糊特效的 effect_mask 不能互换。

## 已有草稿

先 locate 定位工程，再 inspect 或 describe 传 start / end 查看相交片段。核对活动时间线、原文、片段 ID 和帧率。edit_plan.plan 支持按顺序应用 subtitle、insert_subtitle、timing、replace、volume。old 按该步执行时的文本或文件名精确匹配。完整示例需要根据真实项目替换 ID，范围和路径都不能照搬。

~~~json
{
  "action":"edit_plan","input":"D:/Work/job/base.json","root":"D:/Drafts/demo","dry_run":true,
  "plan":{"fps":30,"edits":[
    {"op":"subtitle","segment":"字幕ID","old":"旧句子","text":"新句子","frames":[30,60]},
    {"op":"insert_subtitle","segment":"字幕ID","old":"新句子","text":"下一句","frames":[60,90]},
    {"op":"timing","segment":"画面ID","old":"镜头.mp4","frames":[0,90]},
    {"op":"replace","segment":"声音ID","old":"旧.wav","path":"D:/Media/新.wav","source_us":[0,1000000]},
    {"op":"volume","segment":"声音ID","old":"新.wav","gain":0.4}
  ]}
}
~~~

frames 为起始帧与结束帧，不包含末帧。fps 可写 "30000/1001"。音视频 timing 只平移。replace 的 source_us 是微秒入点与持续时间，未给时用完整新媒体，需在半帧容差内匹配，实际素材必须足够覆盖目标。gain 为线性绝对增益，1 表示原声。subtitle 可加 rise_ms 和本机 preset_dir。未给目录时只在 Windows 已有缓存中查找唯一匹配项。逐字、复杂样式及动画引用需单独处理。

通过预演后去掉 dry_run，指定新 out 和基线 sha256，按[事务流程](transaction.md)暂存、核对、写回或另建草稿。遇到不兼容的片段、未知代理映射或原素材缺失时不要强行覆盖。

## 资源检索

- {"action":"resources","kind":"flower","query":"综艺","free":true,"limit":20,"offset":0}
- {"action":"cached","root":"C:/实际剪映缓存目录","kind":"text_intro","name":"冲屏位移"}

通过 capabilities.resource_kinds 获取类别，intro/outro 指视频，text_intro/text_outro/loop 指文字。free=true 仅返回明确标记非会员的结果。查询结果的 key 可直接用于精确名称，数字开头的名称可能带下划线。cached 仅检测指定目录中匹配资源编号且含配置的候选路径，多个版本需人工或基于当前工程选择。贴纸、文字模板、气泡、发光字目前仅支持查索引。资源状态、权限和最终渲染以剪映为准。
