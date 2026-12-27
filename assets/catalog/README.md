# 离线资源索引

resources.gz 是对 [capcut-mate 固定提交](https://github.com/Hommy-master/capcut-mate/tree/c2557cad9f8899f9be5e508b1881841a9494ab1f) 中 config 目录的 bubble、glow、sticker、text_template JSON 和 src/service/text_effect_map_generated.py 数据的精简与重排。仅保留名称、资源编号、效果编号和会员标记，移除预览地址及资源引用。未包含贴纸图、模板内容或可执行扩展。上游许可见本目录 LICENSE 和 NOTICE。

开发者可将上述文件及上游根目录 LICENSE、NOTICE 放到同一个临时目录，运行 python scripts/build_catalog.py 该目录。脚本核对上游 Git 对象编号并仅解析数据，不执行上游 Python。运行期按解压内容的 SHA-256 核验版本。
