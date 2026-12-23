# 管理台操作指南

每个实例管理一个配置好的 Gerrit 仓库。打开运维提供的本机地址（IPv4 回环 127.0.0.1 和实例端口），在登录框输入该实例的令牌。登录后先在「项目配置」核对项目名、模式和角色，避免操作错误的仓库。刷新网页后需要重新登录。

| 角色 | 凭据来源 | 可做的事 |
|---|---|---|
| 查看者 | REVIEW_VIEWER_TOKEN | 查询该仓库的任务、已公开结果、策略和概览 |
| 管理员 | REVIEW_ADMIN_TOKEN | 在查看权限基础上锁定人工结论、操作任务、更新本实例开关 |

两个令牌必须非空且不同，由运行环境注入。浏览器仅在当前页面内存保存令牌，退出后清除。共享管理员令牌对应角色，若需确认具体值班员，请保留交接记录。

## 先做人工评审，再比较结果

1. 从「评审列表」按 Change 或需求号搜索，点「详情」。核对仓库、Change、补丁号、完整 revision_sha、目标基线 base_sha 和轮次 generation。version 是操作版本，操作成功后可能递增。
2. 影子任务的 human 为空时，列表和详情以 BLIND 代替真实状态，可由未筛选的列表或 Change 编号查找。独立检查同一补丁，依据证据选 PASS（可通过）、HOLD（应阻断）或 ESCALATE（需进一步人工判断），填写原因并确认。每项任务仅能首次锁定；审核前先核对是否选中正确代次。
3. 再次打开详情，比较 human 与 result.verdict，检查风险、CI、拟放行及问题位置。EXEMPT 表示免模型评审，其机器结论可为空。判定是否实际合入，应看 MERGED 及对应 Gerrit 版本。显式 live 任务一旦产生结果即可公开；未记录模式的旧任务按影子规则展示。
4. 需要人工持续跟进时，在最新任务点「接管」。锁属于 Change，上传新补丁后仍应检查接管标志。完成处置后在最新任务点「释放」，控制层转入 REQUEUE 等待重新检查。存在未确认外部动作、正在提交或已合入时，先核对远端结果。收到冲突先重新取详情，保留同一操作的原请求号用于处理响应丢失。

「请求解释」登记控制动作，详情展示服务端已公开的结果摘要。动作回执只说明本地台账接收请求。若操作被拒，检查该轮是否已有结论、是否最新以及是否有在途动作。控制层具体限制与版本差异见 [管理台审查记录](audit/console.md)。

## 紧急停用

在「项目配置」点「紧急停用」并确认。重新打开配置，核对 auto_merge、writeback 均为 false，并记录生效的 policy_version。回读失败时把状态记为待确认。已发出的操作继续逐笔核对 Gerrit 的当前补丁、票和合入回执，尤其是 UNKNOWN、MERGING；避免重复提交。解除停用前确认处置完成，管理员按批准范围更新开关。实际值同时受部署上限和台账策略限制，部署不允许开启会返回 403。

## 管理 API

公开入口为 GET /；其余请求携带 Authorization 的 Bearer 令牌。所有读取按实例配置的 project 限定。写操作限管理员，请求体类型为 application/json，最大 16 KiB。写成功返回布尔字段 ok，其值为 true。错误响应带 error 短码。

| 方法和路径 | 输入 | 成功响应 |
|---|---|---|
| GET /api/reviews | page 为从 1 开始的正整数，默认 1；q 对项目、Change、需求号做不区分大小写的子串查询；state 匹配公开状态 | items、total、page；按创建时间倒序，每页 20 笔 |
| GET /api/reviews/{id} | 路径为本台账任务 id | 任务公共字段及允许公开的 result；无结果时省略 result |
| POST /api/reviews/{id}/actions | 仅 action、version、request_id、reason 四项。version 取详情的正整数；request_id 用新的 UUID；同一请求重试沿用原号及原内容。reason 简明非空，控制层最多接受 512 个字符 | ok，随后重新读取详情 |
| GET /api/policy | 无 | project、role、mode、policy_version、auto_merge、writeback、allow_branches、deny_branches、exempt_ids、verify_type |
| PUT /api/policy | 仅 version、auto_merge、writeback；version 取当前 policy_version，两个开关都传 JSON 布尔值 | ok，随后重新读取策略 |
| GET /api/overview | 无 | 下表定义的指标；计数来自本项目台账 |

任务公共字段包括 id、project、change、patch_set、revision_sha、base_sha、branch、uploader_id、generation、version、requirement_id、build_branch、taken、created、updated、state、route、human。两个时间字段是 Unix 秒。详情 result 提供 verdict、risk、ci_ok、would_submit、findings；位置项包括 path、line、severity。管理 API 无直接投票或提交入口。

action 的合法值为 takeover、release、retry、explain、PASS、HOLD、ESCALATE。takeover、release、retry 作用于最新任务。重新评审或释放接管会排入 REQUEUE，记录版本变化。服务端根据版本和请求内容去重，同一编号换内容会冲突。HTTP 401 应重新登录，403 应核对角色或部署开关上限，404 应核对任务及项目，409 应重新获取版本并检查动作前置条件。400、413、415 分别提示请求字段或格式错误、请求过大、媒体类型错误。

## 怎样读运行概览

概览以任务记录为单位，一个 Change 的多个补丁或轮次可以各占一笔。以下“普通样本”专指 STANDARD、已锁人工意见且有有效机器结论的任务。

| 字段 | 口径 |
|---|---|
| total、blind、locked | 本项目全部任务数、仍处盲评数、已锁人工意见数。live 未锁任务可以已经公开，因此后两项之和可小于 total |
| standard、exempt | 普通样本数、已锁 EXEMPT 任务数 |
| technical_pass、would_submit | 普通样本中机器判 PASS 数、策略判定拟放行数 |
| merged、disagree | 已锁任务中状态为 MERGED 的数量；普通样本中人机结论不同的数量 |
| false_release | num 为普通拟放行样本中人工判 HOLD 的数量，den 为全部普通拟放行样本数 |
| false_hold | num 为普通样本中人工 PASS 且机器 HOLD 的数量，den 为普通样本中人工 PASS 的总数 |

分母为 0 表示无样本。例如 3 项已锁普通拟放行中有 1 项被人工判 HOLD，false_release 为 1/3。该结果是初判对照。正式试点验收还需要预先约定的独立 Change 样本、观察时长、另一位授权人员对分歧的裁定，以及 P0/P1 真值；不能凭此页面判断达到上线门槛。
