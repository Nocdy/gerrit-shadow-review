## ADDED Requirements

### Requirement: 本地核验新增 SQL 字面违例

系统 SHALL 独立扫描 STANDARD 补丁的新增 SQL 行，按设计中的完整行规则记录 SQL_DELETE_ALL 为已确认 P1 源码违例。

#### Scenario: 模型遗漏完整 DELETE 行

- **WHEN** 普通补丁在 db/jobs.sql 的新版第 9 行新增 `delete FROM job_queue;`，模型返回完整空意见
- **THEN** 得到 HOLD，结果包含 SQL_DELETE_ALL、P1、该路径、第 9 行及精确原文，并提示核实删除范围

#### Scenario: 排除受过滤语句及其他路径

- **WHEN** 普通补丁只在 db/jobs.sql 新增 `DELETE FROM job_queue WHERE done = 1;`，在 notes.txt 新增 `DELETE FROM job_queue;`，模型完整且无疑点
- **THEN** 两行均不命中 SQL_DELETE_ALL，技术结论为 PASS

### Requirement: 人工复核模型提出的具体技术疑点

系统 SHALL 允许模型分析当前 Java、SQL 新增行；对同版证据吻合且说明和建议齐备的 TECH_REVIEW 保存待核意见，开放式意见本身不能成为已确认阻断。

#### Scenario: Java 空值疑点经证据核验

- **WHEN** 普通补丁在 Handler.java 新增 `return customer.getId();`，TECH_REVIEW 精确引用该行，说明客户可能为空并建议核实调用方的空值保证，且没有本地确认的阻断
- **THEN** 结论为 ESCALATE；人工锁定前看不到意见，锁定后 compare 展示该行、说明、建议及待核状态，即使模型标为 P1 也不记作已确认 P1

#### Scenario: SQL 疑点与独立阻断并存

- **WHEN** 同一普通补丁既命中 SQL_DELETE_ALL，又收到引用另一新增 SQL 行、说明关联条件可能遗漏且附核实建议的有效 TECH_REVIEW
- **THEN** 最终结论为 HOLD，锁定后能同时看到已确认的源码违例与待核的关联条件疑点

#### Scenario: 引用或解释无效

- **WHEN** 唯一的 TECH_REVIEW 引用旧行、原文有误、路径不符或缺少非空说明或建议
- **THEN** 该项不能作为有效证据；记录校验失败原因，技术结论为 ESCALATE

#### Scenario: 保留原有免审与回放

- **WHEN** 对名单内当前上传人的补丁提供包含 SQL_DELETE_ALL 字面行的快照，另对普通补丁回放只含原格式 CONFLICT_MARKER 的有效样例
- **THEN** 前者仍为 EXEMPT、空技术结论及零模型调用；后者仍按本版证据确认合并标记，无须给旧样例补填 TECH_REVIEW 专用字段
