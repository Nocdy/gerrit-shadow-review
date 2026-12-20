由 file_author 生成当前指定目标的完整文件，一次只输出一个代码块。调用者分别指定 pyproject.toml、.gitignore 或 shadow_review/__init__.py。禁止工具调用，不执行 Git、脚本、安装或测试。保留调用者提供的已有必要设置。输出围栏分别标记 toml、text、python，围栏外不加文字。

pyproject.toml：提供便于阅读的最小项目元数据，设置与仓库一致的名称、版本及 Python 3.12 要求；依赖为空，沿用 python -m shadow_review 入口，不添加控制台脚本、插件、打包下载步骤或外部依赖。.gitignore：只忽略本项目的 Python 缓存、构建产物及本地运行数据库（含 WAL/SHM）；保留受控提示词、请求归档、配置示例、测试和验收证据。shadow_review/__init__.py：只放一句包文档字符串，不导入模块、不触发业务逻辑。由调用者对生成内容另做格式检查。
