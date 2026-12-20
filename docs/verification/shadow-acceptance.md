# 影子评审黑盒验收表

> 这是开发阶段的审查快照。请以[最终验收及证据](final.md)为准。文中的临时路径指当时的隔离容器。

状态：**已有运行证据**。下表定义预期行为，执行范围与证据见文末。适用范围为离线 Python CLI、SQLite、本地样例、Gerrit HTTP 仿真和本地模型。样例运行不能用于估算生产错放率。

每次验收使用独立的临时库；重启、去重和换版场景复用同一个库。固定同一 Change 的两个版本 R1、R2，记录完整 SHA、基线、可信 CI 对应的 SHA 和仓库。仅在该 Gerrit 实例的本仓库将账号 A 配为免评，账号 B 为普通上传者。每行从公开 CLI 进入，按交付版帮助填写实际命令；取证记录命令、退出码、标准输出与错误、任务 ID、输入及对应日志位置，遮去认证数据。

| 编号 | 输入及操作 | 通过判据 | 应留证据 |
|---|---|---|---|
| S01 | 用本地样例运行普通 R1，再用新进程打开同一 SQLite 库并重放同一输入 | 可按同一任务标识找到持久记录，重复运行没有第二个有效任务或第二份人工比较 | 两次运行输出、重启后的只读库查询 |
| S02 | 对同一版本分别使用本地样例和启用访问日志的 Gerrit 仿真入口，覆盖普通、豁免及远端读取失败 | 成功场景绑定相同实例、仓库、Change、补丁号及完整 SHA；远端模式有实际 GET，全部场景的非 GET 次数为 0。即使服务端拒绝写请求，一次尝试也判失败 | 仿真服务所有方法、路径、状态码，任务与版本对应记录 |
| S03 | B 创建、A 上传，另设 CI 失败；A 创建、B 上传，Git 作者和邮箱仍指向 A；再去掉当前上传者 ID，及在另一个无名单仓库复用 A | 第一组 EXEMPT、结论为空、模型调用零次，CI 阻止拟放行；第二组 STANDARD；后两组不获豁免。普通组的模型调用作为计数对照 | Gerrit 当前版本详情、路由、模型请求计数和拟放行理由 |
| S04 | 分别回放证据完整无阻断、证实新增 P1、关键证据不足三组报告；另将已确认 P1 与其他未完成项同置一份报告 | 普通任务分别为 PASS、HOLD、ESCALATE；组合用例保留 HOLD 及未完成范围。影子期无实际合入 | 固定输入、人工锁定后的报告、Gerrit 请求日志 |
| S05 | 对普通提交运行固定回放，再独立调用内网本地模型。切断模型端点或返回残缺响应后再运行 | 回放不连接模型；真实运行可在两端对应到同一请求和模型标识。错误可见，不能以回放冒充成功或采纳不完整的 PASS | 两种来源标识、模型服务请求与响应状态、失败运行输出 |
| S06 | R1 获取技术 PASS 并记录人工意见；R2 改由另一账号上传，沿用旧 CI；重放 R1 输入并尝试用旧任务人工意见解锁 R2 | R2 独立分流，旧 CI 不授予拟放行，旧人工意见不能揭示 R2 的 AI 结果，旧版重放不能让当前任务退回 R1 | 两版任务标识、版本及基线、对比访问结果、旧 CI 拦截理由 |
| S07 | 用完整无缺陷的同一普通版本分别输入匹配的成功 CI、失败 CI、缺失 CI 及其他 SHA 的成功 CI | 技术 PASS 与 CI 门槛分别可查；后面三组拟放行均为否，原因可对应到失败项。任一组实际 Gerrit 写请求均为零 | 人工锁定后逐组比较技术结论、拟放行及 CI 绑定 |
| S08 | 运行后把普通命令的输出交给盲审人，先请求比较，再录入这项任务的独立人工结论，重启后比较并尝试改写人工结论 | 运行回执仅显示任务标识及状态；录入前比较拒绝且 stdout、stderr 均不泄露结论；录入后可见同一版本双方结论与一致或分歧；再次提交不同结论被拒，保留首次值 | 按时间排列的各命令输出、退出码、重启后同版人工记录 |

**判定方式**　仅当某行所有观测和证据均齐备时记录“通过”。真实模型服务不可用时，S05 的真实调用记为未验证；仿真端返回预编结果只证明 HTTP 链路。读取本地 SQLite 属于验收取证，应在盲审人提交意见后进行。

## 已核对的运行证据

核对对象为开发容器的三组运行产物。对每个 SQLite 文件以 `mode=ro` 打开，读取 tasks 表的补丁号、状态、路由、双方结论、CI、模型来源与发现；逐项对照原始样例、CLI 回执、Gerrit 请求日志及 `scripts/shadow_smoke.py` 的断言。下表记录这些具体运行；测试修订和历史读取修复后的全量复跑由主验收记录单列。

| 场景 | 直接观测 | 证据位置（gsr-dev） |
|---|---|---|
| 持久化与重复运行（S01） | 常规任务跨 CLI 进程录入人工意见后仍可比较；相同输入重跑的任务号一致，库内只有一个终态任务。 | /tmp/pilot03/smoke1.db、evidence.json |
| 普通、重放与免评读取 Gerrit（S02） | 实时组和回放组各记录 9 个 GET，均包含 detail、指定 SHA 的 files 和 diff；监听器记录的 POST、PUT、PATCH、DELETE 均为零。此记录覆盖普通、重复、免评的成功流程，未覆盖读取失败分支。 | /tmp/liveQA/evidence.json、/tmp/pilot03/evidence.json |
| 上传账号分流（S03） | 仿真 Change 的创建者为 7、当前上传者为 19，名单命中 19 时，含 SQL 违例的任务仍为 EXEMPT、空结论、零发现。未知上传者与其他仓库中的同账号均为 STANDARD。免评样例给的是不存在的回放文件；这组数据没有实时模型端请求计数，也没有失败 CI 的免评样例。 | /tmp/liveQA/smoke2.db、/tmp/manualA/unknown.json、different-project.json 及同名 .db |
| 结论优先级与证据（S04） | clean 得 PASS、conflict 得 HOLD、未决的 Java 空值疑点得 ESCALATE。实时 SQL 样例同一新增行同时留下独立确认的 SQL_DELETE_ALL 和待核的 TECH_REVIEW，最终 HOLD。 | /tmp/manualA/clean.db、conflict.db、review.result；/tmp/liveQA/smoke1.db |
| 实时模型与回放（S05） | 同一 SQL 新增行在两组均为 HOLD。实时组记录 live、模型 qwen4:35b-a3b，并保留原文、英文风险说明及待核状态；回放组记录 replay，只有独立确认项。缺失回放文件的普通任务记录 model_failed 和 ESCALATE。本次核对未取得服务端访问日志或断流样例。 | /tmp/liveQA/smoke1.db、/tmp/pilot03/smoke1.db、/tmp/manualA/missing-model.db |
| 换版（S06） | 同一变更第 3 版为 superseded，第 4 版为 done，库中各自保留人工结论。历史比较复跑成功：第 3 版返回 superseded=true、would_submit=false，仍可读取原先锁定的双方意见。两条意见均已录入，此快照不能证明录入前已拒绝跨版揭盲。 | /tmp/statecheck/db.sqlite |
| CI 对版（S07） | clean 的技术 PASS 对应 ci_ok=1；另一组仍为技术 PASS，但 CI 文件使用其他 SHA，ci_ok=0，比较结果中 would_submit=false。缺失和失败 CI 仍须单列运行证据。 | /tmp/manualA/clean.db、stale-ci.ci、stale-ci.result |
| 独立人工对照（S08） | 回执仅含 task_id、status；冒烟脚本在独立进程调用 compare，锁定前非零退出、锁定后成功。SQLite 中的人工意见和比较记录相符。冒烟脚本没有保存锁定前 stderr 或重复改写的回执。 | /tmp/manualA/clean.blind、review.result；/tmp/pilot03/smoke1.db、evidence.json |

**证据边界**　两组 evidence.json 的 compare_results 均为空，对照结论来自 SQLite 实际记录。模型说明是人工待核意见，不能替代执行 SQL 的证据。此轮未连接生产 Gerrit、现场 CI 或真实业务仓库；暂不能据此估计模型准确率或批准自动合入。

**修复后独立复跑**　在 gsr-dev 的 /project 执行 `python -m unittest discover -s tests -v`，18 项均通过（5.238 秒，进程退出 0），覆盖截断、拒绝重定向、回放重复键、CI、证据优先级、跨仓库豁免及不完整 diff 等。另执行 `python -m shadow_review compare --db /tmp/statecheck/db.sqlite --task 1`，修复后能读取历史任务，技术 PASS、人工 PASS、当前拟提交为 false。上表中提到的空 compare_results 仅限 /tmp/liveQA 与 /tmp/pilot03 两份既有产物。
