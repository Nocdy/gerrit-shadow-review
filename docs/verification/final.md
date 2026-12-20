# 影子评审 0.1.0 · 最终验收

**本次通过的范围**　单机 Python CLI 从模拟 Gerrit 只读获取一个当前补丁，到模型评审、本地规则校验、SQLite 持久化、人工结论锁定和逐笔对照。真实调用了本机两个模型。Gerrit、CI、补丁和人工意见均为合成数据。没有在生产系统中评论、投票或提交。

## 验收结果

| 复核内容 | 实际观察 | 可复核文件 |
|---|---|---|
| 独立执行 | 20 项 unittest 通过。另在 UID 65532、无网络、无额外能力、只读根文件系统和临时 /tmp 的新容器中重跑 20 项及回放，全部通过 | [首次全量通过](results/unittest.txt) · [新镜像复跑](results/image-check.txt) |
| 固定回放 | 普通 SQL 任务 HOLD，免评任务无技术结论。重复运行复用任务编号 | [回放](results/replay-smoke.json) |
| 真实 Qwen4 与 Gemma4 | 两次各有普通、免评两条记录，普通任务均为 live / HOLD。每轮仿真 Gerrit 接收 9 个 GET，三轮合计 27 个 GET，未观察到写请求 | [Qwen](results/qwen-smoke.json) · [Gemma](results/gemma-smoke.json) |
| Java 行级疑点 | 两个模型都引用了 Handler.java 第 13 行的 customer.trim()。Qwen 标为 P1，Gemma 标为 P0。两次均记为 TECH_REVIEW、pending_review、ESCALATE。合成人工选择 HOLD，因此 agreement=false | [输入](results/java-input.json) · [CI](results/java-ci.json) · [Qwen](results/qwen-java.json) · [Gemma](results/gemma-java.json) |
| 换人上传与限流 | 账号 19 的 SQL 补丁获免评，模拟网关请求计数为 0。换账号 20 上传新版本后请求为 1，旧任务失效。网关回 429，普通任务转人工 | [测试名与通过记录](results/unittest.txt) 中 test_exemption_then_standard_escalation |
| 进程中断 | 服务器收到请求并阻塞后，另一个连接确认唯一记录为 pending。终止该评审子进程，用原输入重启，复用 task_id。两次请求、最终只有一行。第二次网关返回 429，最终为 ESCALATE | [test_pending_recovery_after_restart](results/unittest.txt) |
| 版本和盲评 | 旧任务锁定结果可查，superseded=true、would_submit=false。新版须另行锁定。重复锁定、用旧版本重跑或提前查看均被拒绝 | [历史版本](results/history.json) · [CLI 记录](results/cli-cases.json) |
| 模拟放行 | 旧 CI 不改变干净样例的技术 PASS，但 ci_ok、would_submit 均为 false。上传者未知或仓库不匹配时进入标准路径 | [stale-ci、unknown、different-project](results/cli-cases.json) |

SQL 例中的 HOLD 由程序扫描新增行确认。早期[一次 Qwen 对照](results/qwen-initial.json)还返回同一行的开放式技术意见。最终复跑未再保存该项。模型输出存在波动，不能用相同的最终状态推断模型意见相同。独立规则仅能确认规定的源码形式，无法证明 SQL 已执行。

## 复现与证据解释

从项目根目录执行 [README](../../README.md) 中的命令。复现 Java 样例时，分别用两个模型名、两个新数据库。下面列出 Qwen 的一次完整调用。示例中提前执行 compare 应返回非零状态，人工意见是固定的合成输入。

```sh
e=docs/verification/results
db=$(mktemp -d)/java.db
python3 -m shadow_review run --db "$db" --fixture "$e/java-input.json" --ci "$e/java-ci.json" \
  --model-url http://127.0.0.1:11434/v1/chat/completions --model-name qwen4:35b-a3b
python3 -m shadow_review compare --db "$db" --task 1
python3 -m shadow_review human --db "$db" --task 1 --verdict HOLD
python3 -m shadow_review compare --db "$db" --task 1
```

[CLI 取样](results/cli-cases.json)另存 20 个命令行场景，与 unittest 数量分开计算。每个键下的 json、ci、review 是快照、CI 和模型回放。没有 review 时使用不存在的文件。blind 为 run 输出，locked 是部分场景提前查看时返回的错误。human 为锁定回执，人工选项保存在 result.human_verdict。result 包含完整对照。exempt、unknown、different-project 三组按 http://gerrit.local、demo、19 指定名单。exempt-sql 使用 demo、billing、19。其他组不指定名单。

扩展场景包含 sql-rule、sql-filtered、java、mixed、old-line、wrong-quote、other-file、no-reason、no-advice、exempt-sql、legacy 和 disagree。五种无效证据均转人工，旧格式冲突标记仍能命中，SQL 字面违例与待核意见可同时保留。

## 审查结论及限制

- [早期模型审查](model-initial-review.md)和[CLI 审查](cli-store-review.md)用于保留纠错轨迹。最终版拒绝重复 JSON 键、非正常结束、拒答及工具请求。经本地模型修订后历史结果可读，盲评受 CLI 锁定顺序控制。具有 SQLite 文件读权限的人仍能直接查看原始记录。
- 只处理显式触发的单笔任务。新版本到来要再次执行 run。没有部署 Gerrit 监听器、凭据托管、真实 CI 拉取、编译执行器、管理页面、投票或自动合入。技术范围限新增行与试点规则，不验证业务需求或全调用链。
- 429 直接产生需要人工处理的终态。进程中断后重新执行未完成任务会再调用模型。没有后台队列、自动退避、多进程租约或从中断 token 继续推理。一个数据库按单调度者使用。CI 仅使用首次处理该版本时的受信本地文件。
- would_submit 只组合未失效、技术 PASS 或免评、CI 对版成功这几项。未知上传人不会免评，但标准路径匹配这些条件时也可能显示 true。它未核验独立变更、风险级别和 Gerrit 全部提交条件，不得用于驱动真实合入。
- 只采用合成数据与受控地址进行演练。模型和 Gerrit 端点由操作员配置，正式接入前要在网络层固定允许地址、独立处理鉴权并复核权限。模型调用以代码片段为输入，不提供 shell、Git 或写回工具。未连接真实 Gerrit，也没有生产误放率、模型准确率或人工效率结论。
- [工具记录](results/toolchain.txt)对应断网容器，说明三个插件被加载。OpenSpec CLI 独立校验。模型是通过本地专用转发访问的，未测 DeepSeek V4 Flash。开发容器和协调容器均使用无外网路由的 Docker 网络模式。离线制品准备和私有 GitHub 发布与开发分离。
