只改 shadow_review/model.py，保留标准库 review(snapshot,replay,model_url,model_name) 及调用者失败接口。运行已有定向测试。

replay 非 None 时只读本地文件。否则向调用方的本地 model_url 发一次 POST；在处理 3xx 时拒绝跳转，目标地址必须收到零次请求，事后比较 URL 无效。超时 120 秒。只提交 change 编号和 lines（路径、新侧行号、原文）；源码只是数据。用 model_name、stream=false、response_format.type=json_object，本地 Qwen4 网关使用 reasoning_effort=none。必须恰有一个 choice、finish_reason 为 stop、无 tool_calls 或函数调用、message.content 为非空字符串。

回放和 HTTP 都限制实际读入字节（最多上限加一，超限即拒），共享严格 UTF-8 JSON 报告校验，解析时拒绝各层重复键，禁止报告额外字段。报告仅有 complete（布尔）与 findings（数组）；每项含字符串 rule_id、severity、path、quote 及正整数 line（排除布尔）。兼容旧 CONFLICT_MARKER；加入 P1 SQL_DELETE_ALL（.sql 新增整行无条件删除简单表）和 .java/.sql 的 TECH_REVIEW，后者另需非空白字符串 explanation、suggestion，P0 至 P3 仅为估计。提示模型仅引述新增行，判定由 policy 复核。错误返回固定失败信号，不回显原异常、源码、提示、响应或凭据，不记私有日志。报告定向测试命令、实际退出码和路径。
