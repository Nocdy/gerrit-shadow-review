仅为现有 shadow_review/console.py 输出短 JSON 替换补丁，禁止重写整文件。针对哈希 2a5de5669810 的下列代码，遵守外层补丁格式。
1. 修改 _is_blind 的真值表。持久化 job.mode 为 live，即使 human=None 也公开；非 live（含缺 mode）且未锁才盲。_detail_view 在实际 result 为空时不输出 result（live PENDING 无结果）。POST explain 对盲态在 db.control 前返回 409。
2. _overview 的 locked 仅有效人工结论，std_locked 限 STANDARD 且机器 verdict 属 PASS/HOLD/ESCALATE。保留 technical_pass 与 false_release。false_hold 分母选 std_locked 内 human==PASS 的任务；分子选其中机器 verdict==HOLD。单条人工 PASS、机器 HOLD 的已锁普通任务必须返回 num=1,den=1，空集合双零。不要从 tech_pass 取数。
3. _policy_view 内两个实际开关都要求 cfg 对应项确为 True 且持久策略未关闭（缺覆盖用部署值）；收紧部署后即使旧覆盖为真也显示关闭。保持 PUT 的现有上限拒绝。GET 到仅供 POST 的 actions 路径返回标准 4xx。仅这几处短替换。
