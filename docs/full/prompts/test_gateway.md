仅生成 tests/test_gateway.py，用标准库 unittest。通过实际 model.review、旧 CLI 的 main/子进程、analysis.assess/fallback、verify.verify 验证公共接口。临时库/文件/环境，真实 loopback ThreadingHTTPServer 接收请求并提供可控严格 JSON 和故障；每例清理，禁止真实账号、外网、宿主命令或 Docker。凭证只用无效合成哨兵，断言失败时不回显请求头。沿用原 20 个测试不修改。

网关：回环可无钥，require_key=True 缺钥发包数为零。验证显式及三层环境优先级，空/换行显式密钥即使有合法环境也拒绝，敏感值不入 body/stdout/stderr/数据库。--api-key-file 尾部换行正确读取，显式文件与 env 同时存在时使用文件；空文件/多行拒绝不回退。旧 replay 独立于 key 可用。真实请求体包含角色固定系统指令和 max_tokens，Authorization 只到意图地址；从合法 /chat/completions 路径返回重定向，在第二处理器验证零到达。尝试非回环明文和假回环名字时在 opener 前禁止，无外网连接；返回嵌套转义密钥、重复 JSON 字段、finish_reason=length 均拒绝。验证认证/限流/临时/无效分类，429 秒数与未来 HTTP-date（包括 >300 秒）、过去/无效值=0；一次调用只有一次请求。

分析：给定同时触发主/专项检查的合成快照，使用记录调用的 model.review 替身或回环服务，在第 2 单元先 429 再成功；将 checks 严格 JSON 序列化重建，先前成功单元不再调用，失败仍计预算。_save_checks 预留在请求之前；拒绝不匹配快照/指纹、超预算与高风险/不完整 PASS。独立复核不接收首次结论、缺陷未核实转人工；fallback 重试耗尽有确认 SQL 删除则 HOLD 无确认则 ESCALATE。持久化不含整段代码、原始回复或凭证。

验证：运行真实临时 CI 文件与两种隔离执行器 loopback POST，检查准确的固定字段、Bearer、稳定 Idempotency-Key；校验正常与 pending，拒绝缺少必跑项、run=0、skipped>0、bool 当整数、错 revision/base、过期、未来、旧式 required_passed-only。以上拒绝均不得有 ok=True。别用笼统 assertRaises(Exception) 或提前捕获错误伪造成功，关键安全用例有成功路径对照。
