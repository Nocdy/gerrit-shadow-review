## ADDED Requirements

### Requirement: Bind an immutable revision
系统 SHALL 以实例、项目、Change、补丁号、当前完整 SHA、目标分支基线和配置代次区分任务，每次操作重新读取权威状态。

#### Scenario: New patch after a vote
- **WHEN** 投票后上传新的补丁或切换目标基线
- **THEN** 不向新补丁补发投票或提交，旧评审不得放行新版本

#### Scenario: Duplicate notification
- **WHEN** 事件重复或轮询遇到相同的有效版本
- **THEN** 复用该任务且不重复发送外部动作

### Requirement: Authenticate without exposing secrets
系统 SHALL 支持指定模型密钥和环境密钥，禁止将真实密钥写入任务、提示词、报告或错误信息。

#### Scenario: Key selection
- **WHEN** 显式给定有效密钥且环境中存在另一密钥
- **THEN** 仅向配置的模型端点发送显式密钥，Gerrit 请求使用独立凭据

#### Scenario: Missing or invalid credential
- **WHEN** 模型鉴权失败且没有完整评审结果
- **THEN** 不批准或提交，向操作员提供脱敏错误

### Requirement: Recover the model workflow
系统 SHALL 持久化评审进度、累计预算、重试时间和截止时间，保留已确认问题。

#### Scenario: Rate limited and restarted
- **WHEN** 网关返回 429 和等待时长后进程重启
- **THEN** 冷却结束前不请求，已完成检查无需重做，超时转人工

#### Scenario: Incomplete output
- **WHEN** 响应截断、证据锚无效或必要复核未完成
- **THEN** 不得推断通过

### Requirement: Isolate observation from feedback
系统 SHALL 在影子模式下保持 Gerrit 零写入，并在人工提交独立结论前隐藏模型结论。

#### Scenario: Lock a verdict
- **WHEN** 管理员提交人工判断
- **THEN** 锁定后允许比对且不得改写首个判断

#### Scenario: Defect found
- **WHEN** 在正式反馈模式发现可定位缺陷
- **THEN** 发布可追溯评论，保留待修复状态，不给负票，不关闭变更

### Requirement: Enforce approval and submit separately
系统 SHALL 仅在外部条件明确、单笔可控、同版验证通过、策略允许且无人接管时自动放行；默认审批采用 Code-Review +2。

#### Scenario: Grouped submission
- **WHEN** Submitted together 包含第二笔变更或不可见项，或无法证明独立性
- **THEN** 禁止自动投票并禁止提交

#### Scenario: Approve only
- **WHEN** 普通评审结果为完整低风险 PASS，其他必需条件均满足且站点配置只投票
- **THEN** 仅向该 SHA 投允许的正票，未回读到同版 MERGED 时不得报告已合入

#### Scenario: Exempt uploader
- **WHEN** 当前上传人的账号 ID 命中本项目免评名单
- **THEN** 不调用模型，不补票，只有其余门槛已满足且明确允许提交时才直接提交

#### Scenario: Lost receipt
- **WHEN** 远程请求已发送但无法确认是否生效
- **THEN** 恢复时只对账，未确认前不重发不升级权限

### Requirement: Stop automation on takeover
系统 SHALL 提供受权控制、跨补丁人工接管、版本冲突拒绝和脱敏审计。

#### Scenario: Stale operator
- **WHEN** 管理员在旧页面重试已换版任务
- **THEN** 拒绝陈旧操作并保持当前决定不变

#### Scenario: Emergency stop
- **WHEN** 管理员关闭自动审批或部署层收紧权限
- **THEN** 后续动作必须遵守较窄权限，存量评审不得自行恢复写入
