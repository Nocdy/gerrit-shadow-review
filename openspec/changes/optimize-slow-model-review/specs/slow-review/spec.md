## ADDED Requirements

### Requirement: Retain full review coverage under grouping

服务 SHALL 在 slow 模式按文件数和用户消息字节上限成组，保留同组主审和独立复核，完整覆盖所有可审新增行。

#### Scenario: Six small Java files
- **WHEN** 六个小文件均可审且每组三个、无额外风险或失败
- **THEN** 进行四次调用，分别覆盖两组的主审和复核，复核不得看到主审结论

#### Scenario: Local blocker
- **WHEN** 本地确定性检查确认未限定的整表删除
- **THEN** 无须模型调用即挂起，保留发现和理由，不准自动放行

#### Scenario: Oversize or excluded input
- **WHEN** 单文件超出输入上限或有不能覆盖的文件
- **THEN** 不以截断内容生成通过，转人工或保留明确的本地阻断

### Requirement: Validate actionable changed-line evidence

服务 SHALL 核对每份报告的文件编号覆盖、原文证据、触发条件、影响与修复建议，只允许受控类别和严重度，保留已有盲评限制。

#### Scenario: Misattributed quote
- **WHEN** 证据只存在于同一文件的另一行，或遗漏同组文件
- **THEN** 报告不完整，不能产生自动审批或合入

#### Scenario: Disagreement
- **WHEN** 相同位置同类发现的两次严重度不同
- **THEN** 保留较高严重度并标记分歧，交人工核实，不向 Gerrit 发送模型原始文本

### Requirement: Resume safely after slow gateway failures

服务 SHALL 在调用前记录预算，按完整阶段保存进度。流式和普通响应都必须验证完整性，限流与中断不能授权。

#### Scenario: Interrupted independent review
- **WHEN** 主审完成后复核收到 429 或连接在 DONE 前关闭
- **THEN** 保留已完成主审及本次扣款，预算内退避后仅重做未完成阶段，缺少完整复核不得通过

#### Scenario: Exhausted or stale review
- **WHEN** 已过期、检查点损坏、补丁或提示发生变化且仅有旧的通过记录
- **THEN** 不复用旧授权，保留人工路径

#### Scenario: Slow successful stream
- **WHEN** 每个分段均在允许等待内且截止前收到唯一候选的 stop 和 DONE
- **THEN** 拼接后执行与普通报告一致的校验，禁止执行任何工具调用
