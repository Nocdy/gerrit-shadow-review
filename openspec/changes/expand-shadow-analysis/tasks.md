## 1. 扩展输出与决策

- [x] 1.1 对普通补丁启用 Java、SQL 技术分析提示，HTTP 与回放都接受带说明和建议的 TECH_REVIEW。
- [x] 1.2 增加 SQL_DELETE_ALL 行扫描、同版证据核验及未决事项保存，维持既有结论优先级。

## 2. 离线验收

- [x] 2.1 通过既有 run、human、compare 执行规范中的正反例。保存输入、锁定前输出和锁定后含证据的结果。
- [x] 2.2 在本地 HTTP 模型协议及固定回放中分别核对 TECH_REVIEW；重放旧格式样例及免审样例，记录调用数和既有结果。

## 验收记录及边界

扩展中的正反例均已走 CLI，含旧版冲突标记、无效引用、SQL 与待核意见共存。免评含 SQL 样例由 HTTP 计数交叉验证。真实 Qwen4 与 Gemma4 在 Java 样本均给出 TECH_REVIEW。详见[最终验收](../../../docs/verification/final.md)。
