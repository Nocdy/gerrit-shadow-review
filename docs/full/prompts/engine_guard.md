请用 8–12 处短补丁修复当前 engine.py，严禁重写整文件。
1. 开头校验 change 类型恰为 int 且 >0 与 snap['change'] 相等。uploader type 恰为 int，bool 不行。UNKNOWN/MERGING 先设置新 state 再 db.save；只有 live 非内存可以交 actions 对账，禁止再发 POST。
2. 用 job 已存 deadline 填 checks，不得 time.time 加预算反复延长。过期 shadow 必须 SHADOW_DONE + fallback，live 人工。先检查 cooldown/retry_at，429 起算用捕获异常时的新 time.time。WAITING_CI 等待期间复用已存 result，重启不调模型。首次进入 assess 先保存状态 REVIEWING 和 checks，回调复用已有的 CAS。
3. verify 返回 ok 必须 is True，放入 result.ci_ok；在 actions.eligible 调用前把 result 放入 job['result']；would_submit 还要求 db.current(jid) 且未过期。已过期不能 WAITING_CI。
4. 去掉 HOLD / ESCALATE 直接 return 的错误分支！正式 live + writeback + 文件库下二者也必须交 actions.execute 才能发布行评或指派人工。所有影子（含缺省和关闭回写）只保存 SHADOW_DONE。执行 actions 之前 db.save 持久化当前 result/检查点并更新本地 job 的版本，不能丢失 version。HUMAN_REVIEW 自动接管逻辑移到 execute 和 save 之后执行并返回 db.get(jid)，调用 control 传足够长的稳定 request_id。taken 时不保存过时代次。
5. 所有 scope 值使用现有字典，勿引入新依赖或未实现函数，保留异常语义。
