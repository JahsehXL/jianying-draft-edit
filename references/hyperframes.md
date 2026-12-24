# 可选 HyperFrames 动效与预览

适合做有独立视觉设计的包装，例如人物卡、对话弹窗、品牌角标、复杂花字、信息图、示意动画、片头或过场。普通裁剪、音量、文字校正和剪映原生动画可以直接处理。是否采用动效取决于观众需要看懂什么、现有画面的空间以及用户想保留哪些可编辑能力。

## 选择与准备

- 有现成 HyperFrames 工程时先看其项目规则、已锁定版本和可用技能。新动效在独立工作目录创建，不覆盖其他作品。不同用户的路径、插件和版本可能不同。没有 Node 或 HyperFrames 时仍可完成原生剪映部分，按实际需要再配置。
- 确定动效时间窗、遮挡关系和输出类型。优先用剪映独立文字轨承载频繁修改的文案。需要遮罩或透明叠加的内容，背景保持透明，把原画参考层仅用于审片。全屏段落明确标注起止点，避免意外遮住主轨。若是插入新时长，先处理主时间线、字幕和声音的联动。
- 读取目标时间线的 canvas_config、fps 和素材有效尺寸，按原画布设计。保留可调整的文案、颜色、节奏和锚点。按约定放置 index.html、compositions 和 assets，定时元素用 class="clip"、data-start、data-duration 和 data-track-index。每个合成注册暂停且可定位的时间线到 window.__timelines[compositionId]。用确定性的时间驱动画面，避免依赖实际时钟、无限动画或未缓存的远程资源。参考本机版本的创作约定。

## 预览、渲染、验证

以下为 HyperFrames CLI 0.10.56 常用命令形态。用本机项目支持的启动器解析 hyperframes，先看 --help 和实际版本。通过已安装环境运行。更新、联网生成、登录授权、云端上传和分享各自需要相应权限。

~~~text
hyperframes check --json
hyperframes preview
hyperframes render --format mov --output overlay.mov
hyperframes render --format mp4 --output scene.mp4
ffprobe -v error -show_entries stream=codec_name,pix_fmt,width,height,r_frame_rate,duration -of json overlay.mov
~~~

独立预览可随项目文件变化刷新，剪映播放器是否会更新需单独实测。仅在需要时启动本地服务，默认不发布到外网。运行结束停止本次启动且不再需要的进程。

透明叠加优先尝试带 Alpha 的 MOV。检查解码的像素格式、首中尾帧透明度和实际合成边缘。可用 FFmpeg 的 alphaextract 检查遮罩，再分别铺在深浅底和目标画面上看，防止黑底、白边和闪帧。容器扩展名或带 Alpha 的像素格式均不能单独证明透明度正确。剪映版本、素材解析库和系统解码器支持程度不同。若不兼容，先尝试适合的本地格式，必要时说明替代方式和可编辑性差异。

## 放入剪映

先将渲染文件保存在持久素材目录。以下示例把动效放到当前时间线第 4.2 秒，默认静音。时间按目标帧率量化，嵌套工程时间需先转换为子时间线内部时间。

~~~text
python "<技能目录>/scripts/overlay.py" base.json "<素材目录>/overlay.mov" --start 4.2 --length 2 --name "人物介绍" --out edited.json
python "<技能目录>/scripts/draft.py" check edited.json --against base.json
~~~

然后按 [工程往返](roundtrip.md) 的 build 流程生成新版。脚本依赖 FFprobe 和 pyJianYingDraft，校验宽高比和时长，默认要求可识别的 Alpha 格式。仅当明确需要不透明画面时使用 --opaque。可以传 --render-index 控制显示层级，尤其要检查旧字幕的遮挡。需要声音时将声音按意图单独放入音轨，避免重复混音。

在剪映里渲染片段可移动、裁切、调节和替换。内部文字、动效曲线和图形保留在 HyperFrames 源工程。后续可改源码、渲染新版本、重链或替换独立片段。不要假设覆盖同名媒体一定能刷新。
