仅修改 shadow_review/__main__.py，基于附带原文生成最小定向补丁。保持旧 run/human/compare 参数、盲评输出及幂等流程。模型模块现已接受 review(snapshot,replay,model_url,model_name,*,api_key=None,require_key=False)，内部统一负责按优先级读取环境变量、URL/密钥策略和错误归类，非回环 live 调用即使 require_key=False 也强制 TLS 与密钥。

在 run 子命令的 --model-name 附近，新增同一 argparse 互斥组 --api-key 与 --api-key-file，默认 None；秘钥值从不出现在帮助示例或诊断中。禁止同时指定两个选项。--replay 不接受任一显式密钥选项，原本无密钥的 replay 流程保持不变。未给两者时向模型传 None；--api-key 显式空值不能丢失或回退。--api-key-file 只读指定小型普通文件，最多 4096 字节凭证和一个可选尾随 LF/CRLF；移除至多一个行尾，保留其他字节待验证。空文件、额外行、空白/控制字符、非 ASCII、过大、读取异常等立即失败；绝不回退到环境。不允许 FIFO、设备或目录导致无限阻塞。仅向 stderr 输出固定错误类别，不输出参数/文件名/完整异常。传参或文件错误在开启数据库任务前验证，不能留下占用任务。不要读出/打印全环境，凭证不写库不进入日志、快照、结果、模型请求体。

_cmd_run 的 replay 调用保持原四参数；live 调用通过 api_key 关键字传值，保留回环无钥仿真。继续采用已有 _validate_model_url 拦截与 Gerrit 相同的目标，确保解析异常及无主机、无效端口、userinfo 均安全拒绝（不得因比较异常放行）。保留原有模型失败后由 policy.decide 处理、不会获准自动通过的行为。避免改动其他模块或旧命令输出契约。
