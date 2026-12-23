修复下面的台账真实缺陷，必须每段精确，避免大块复制。不修改契约。
1. tx() 现在嵌套调用 put_meta/write 必然 BEGIN 冲突。改为使用标准库 contextmanager 与 RLock，持锁检查 self.conn.in_transaction，嵌套时仅 yield self，外层才 BEGIN IMMEDIATE、COMMIT 及异常回滚，始终释放锁。schema 非当前版本直接异常。cooldown(until) 更新时返回 max(cur,until)。
2. latest(change) 必须按 generation 降序返回最新 job 字典或 None，不能返回整数。对应 current 及 observe 中两处用户改为读取字典，current 拒绝 REQUEUE。intent 进入事务后再 current，意图初始值必须是 INTENT；receipt 仅合法 ACK UNKNOWN。
3. _new_job 加入 instance、parent_sha；retry_at 默认数字0不能None；state 按 WIP 和状态选 PAUSED/CLOSED/PENDING。observe 对已存在任务必须在同版直接返回之前处理 WIP 和状态 CLOSED、MERGED 及恢复（先保留未完成写的 UNKNOWN 对账）；暂停或关闭变更不能每轮新建，同版切状态必须 version+1。重新 Ready 再换代。irow 不为空时新 UNKNOWN 也应落库。
4. save 的 policy_version 来自事务内再读，保持行锁时比较；除 state/checks/result/retry_at/attempts 等调度字段外，其它身份与人工字段按数据库值保留。只允许最新代次更新。把 version 加一结果返回。
