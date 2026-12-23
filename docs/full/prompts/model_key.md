仅修改 shadow_review/model.py。基于附带原文生成最小的定向替换，沿用项目标准库和旧报告格式。保留前四个位置参数；review 新增仅关键字 api_key=None、require_key=False。在 replay 分支先返回，不读密钥、不发请求，保持旧 ValueError 行为。下述规则在 review 内实施，使直接调用也受保护。

live 前置校验完整目标 URL，仅允许有主机、合法端口、无 userinfo/query/fragment、路径以 /chat/completions 结尾的 HTTP(S)。无需解析 DNS，仅 localhost、字面回环 IP 可使用本地仿真例外；require_key=True 时回环也必须有密钥。其他目标总是需要密钥且必须 HTTPS；内置 TLS 验证，不接受跳转，禁用隐式环境代理，仿真不读系统代理。保留单次 POST、超时及流量限制。

凭证顺序：api_key 非 None 时仅用该值；否则按存在性依次选 REVIEW_MODEL_API_KEY、OPENAI_API_KEY、REVIEW_MODEL_TOKEN。选中项为空或非法立即报 auth，即使回环也不可降级，不得自动 strip。密钥须为非空可见 ASCII、无空白/控制字符，限制合理长度。仅在 Authorization 请求头设置 Bearer 加空格加密钥；请求体、提示词、URL、异常和日志绝不含密钥。不读取整份环境。无密钥且回环允许仿真则完全省略 Authorization。

新增 GatewayError(ValueError)，构造 GatewayError(kind,retry_after=0)，实例有 .kind、.retry_after 非负整秒。live 异常一律安全归类：缺钥/错钥或 401/403=auth；429=rate；网络中断、超时、408/5xx=temporary；其余 HTTP、URL/重定向/不安全传输或响应格式=invalid。Retry-After 支持秒与标准 HTTP 日期，按 UTC 当前时间向上取整，过去/无效为 0，不能截短合法的 600 秒；仅从 429 响应头取。不要将请求对象、错误响应、原始异常链或内容带入异常；不自行重试。保留原有 UTF-8、大小、重复字段拒绝、finish_reason、角色、工具及报告结构校验，live 校验失败统一 invalid，旧调用方可捕获 ValueError。

为服务端分析另加仅关键字 review_role=None、max_output_tokens=None，默认保持旧请求。角色只允许 main、correctness、database、security、independent；对应固定系统指令分别关注强制清单与覆盖、正确性/并发/事务、SQL/性能、安全/架构、独立寻找反例。复核角色不接受前次结论。禁止把调用者提供的自由角色文本写到提示词。正整数 max_output_tokens（排除 bool）映射到请求字段 max_tokens，限制生成预算。若凭证文本出现在模型返回的已解码报告任一字符串（含转义 JSON、键名或嵌套字段），整份报告丢弃，固定 invalid；不要在此错误里输出原文。
