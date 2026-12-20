## Why

只有合并标记一条规则时，试点样本难以回答 Java 和 SQL 代码评审是否能帮助评审人发现问题。一个明确的 SQL 源码规则可以稳定复现阻断样本。模型发现的其他风险需要保留现场证据，供人核实。

## What Changes

扩展普通补丁的分析。新增一个 P1 字面量规则 SQL_DELETE_ALL；模型可报告具体的 Java 或 SQL 疑点 TECH_REVIEW，附触发条件、影响及核实建议，随同版人工判断揭示。复用原有 CLI、行映射、回放协议及 SQLite 任务。

## Capabilities

### New Capabilities

- `shadow-technical-analysis`：绑定当前新增行的 SQL 规则核验和 Java、SQL 人工复核意见。

### Modified Capabilities

无。

## Impact

依赖 run-shadow-review 的采集、盲评与存储流程。改动面限于模型提示与结构化输出、策略和已锁定结果的呈现。不增加数据源、命令或执行代码的能力。
