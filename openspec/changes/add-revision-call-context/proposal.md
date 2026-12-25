## Why

慢模型按文件批次评审时，调用者和真正执行查询的 Mapper XML 可能不在一起。漏掉未修改的实现类或 SQL 定义，也会让模型只凭单行猜测风险。需要在禁网、低并发、严格证据校验的条件下补齐相关上下文。

## What Changes

- 受信内网 CI 按 Gerrit 当前 revision 构建只读 SQLite 源码索引，分析 Java、Spring、MyBatis 和 SQL。
- 慢模型档可按变更行触发双向检索，每批在固定资源上限内附加源码片段。保留两次独立判断和原有输出契约。
- 关联数据不完整时保留已验证的问题并转人工。原有配置不自动加入此功能。

## Capabilities

### New Capabilities

- `call-context`：按提交版本、变更行和符号连接跨批次证据。

### Modified Capabilities

无。

## Impact

新增索引产生和按项目隔离的保管流程。索引含源码，按代码库同级保护。现有业务任务库无需迁移。评审进程不需要 Git 工作区或新增凭据。
