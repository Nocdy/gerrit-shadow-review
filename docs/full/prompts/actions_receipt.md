仅对 actions.py 的 execute 和确认助手做少量精确补丁。按这个顺序修复未知重发：
1. 在任何写动作前（取 change 和 sha 后），若 job.state 是 UNKNOWN 或 MERGING，绝不再走普通流程，只允许读快照对账。回读同 SHA 且同 patch 已 MERGED 时对已有 submit（也含 INTENT）记 ACK 并返回 MERGED；已确认同版本人投票且无未知 submit 时对已有投票意图 ACK 返回 APPROVED；反馈用本轮 tag、作者账号和补丁号对账，证实后 ACK。证据不全返回 UNKNOWN。不能因 db.current 为假直接产生新写入。 
2. 发出 submit 后即使 _post_submit 返回 None 也必须立即回读一次，若精确 SHA 已 MERGED 可 ACK 并返回 MERGED。任何写响应丢失或不能核实必须持久 UNKNOWN 且返回 UNKNOWN，不能返回 HUMAN_REVIEW 自动接管。投票回读已 MERGED 且同版本也要 ACK 返回 MERGED。投后换版不得提交。提交前 fresh 必须重新获取快照，禁止复用投票前的变量。
3. HOLD 和 ESCALATE 的 tag 不用固定 _TAG，按补丁 SHA 和 verdict 生成稳定专属 tag，确认时显式核对期望 tag、正整数服务账号和 _revision_number。不要包含凭据或版本计数。保持函数名、verify 和所有现有保护。

最高优先补充三项，均为运行必修。execute 使用 getattr(db, "name"...) 但 Ledger 仅有 conn，导致无条件 HUMAN_REVIEW。改用 cfg.get("db") 作为 db_name，且核验 db.conn.execute("PRAGMA database_list").fetchone()[2] 为非空文件路径；内存拒绝。fresh 是字典，两处 fresh.self_account_id 改为 fresh.get("self_account_id")，确认时严格要求其类型为 int 且正数。仅在 route==STANDARD 且 fresh.ai_vote 不为 True 时创建新投票意图，免评绝不伪造投票成功。现有确认逻辑不能删除。保证同一哈希前后重复请求不会对同一提交重发动作。输出仅小段 JSON，不要整文件。
