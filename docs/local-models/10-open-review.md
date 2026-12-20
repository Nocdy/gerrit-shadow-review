按调用者指定的目标文件执行一次增量修改，只写 shadow_review/model.py 或 shadow_review/policy.py 其中一个。先读 openspec/changes/expand-shadow-analysis 的能力规范和目标文件。保留现有接口、历史回放和 CONFLICT_MARKER；禁止安装包、联网、改测试或做全库梳理。

model.py 任务：同时更新系统提示与返回校验。接纳 SQL_DELETE_ALL 和 TECH_REVIEW；后者保留 rule_id、severity、path、line、quote 并要求非空白 explanation、suggestion。引导模型评审 .java/.sql 的新增行，只提交有具体位置、说明和建议的技术疑点。真实模型与回放遵守同一契约；失败不得当作完整无发现。

policy.py 任务：独立扫描后缀精确为 .sql 的新增行。P1 SQL_DELETE_ALL 仅匹配整行 DELETE FROM <标识符>;，关键词限 ASCII 大小写折叠，词间至少一个空格或制表符，行首尾及分号前允许水平空白；标识符为 [A-Za-z_][A-Za-z0-9_]*。这是针对源码字面的规则。TECH_REVIEW 只接受 .java/.sql，核对本版路径、行号、整行原文和两个新增字段。有效候选在 findings 中保留说明与建议，标为待人工核实；P0/P1/P2/P3 仅为估计，候选只触发 ESCALATE，独立确认的 HOLD 优先。保留现有 CI、豁免和盲审语义。依规范处理漏报与证据无效。用对应的现有测试验证，列出实际改动与退出码。
