## Context

本次取设计第 01、03、05、06、08、10 章的影子路径。操作员在受控机器上一次运行一个 CLI，同一数据库同时只有一个调度者。Gerrit、模型端点、免审范围和独立 CI 文件由操作员提供。仓库内容与模型输出均作为数据处理。

## Goals / Non-Goals

交付标准库 CLI、SQLite 文件库、单笔 Ready Change 的只读适配、一个可验证规则和人工盲评。正式评论、投票、合入、多进程租约、Web、身份认证、轮询、完整语义分析、构建执行、组织级自动放行条件和线上质量门槛留待后续。技术 PASS 只覆盖试点规则。CI 成功只表明本地证据符合试点条件。

## Decisions

| 边界 | 接口与口径 |
|---|---|
| source.py | `load_fixture(path)`、`load_gerrit(base_url,change)` 返回同形对象：instance、project、change、patch_set、revision_sha、base_sha、branch、uploader_id、lines。lines 为文件名到行号字符串再到新版新增行原文的映射。合成输入使用同一格式。 |
| Gerrit | GET 数字 Change 的 detail，查询 CURRENT_REVISION 和 CURRENT_COMMIT。由当前 revision 取编号、上传者及单父提交基线。GET 指定 SHA 的 files 和每个变更文件的 diff；去除 Gerrit JSON 防劫持前缀，编码路径，按上下文行和新增行累计新版行号。跳过虚拟提交信息文件。对无法完整表示的输入显式失败，拒绝重定向。 |
| model.py | `review(snapshot,replay,model_url,model_name)` 接受回放 JSON 文件路径或指定的完整 chat/completions URL。HTTP 非流式请求发送模型名和补丁；仅接受完整结束且可解析的结果。模型无工具。结果为 complete 布尔值及 findings 数组，条目含 rule_id、severity、path、line、quote。 |
| policy.py | `decide(snapshot,report,ci)` 返回 verdict、ci_ok、findings、reasons。`ci_valid(snapshot,ci)` 独立核对 revision_sha、base_sha、status=SUCCESS、required_passed=true。试点将新增行以字面量 `<<<<<<< ` 开头定义为 P1 规则 CONFLICT_MARKER。由本地程序核对规则及当前文件、行号和原文。存在可确认违例优先 HOLD；没有确认违例且检查缺失或有未决意见则 ESCALATE；其余完整检查 PASS。 |
| store.py | `open_db(path)`、`claim(conn,snapshot) -> (task_id,should_run)`、`finish(conn,task_id,route,result)`、`lock_human(conn,task_id,verdict)`、`compare(conn,task_id)`。先提交待处理记录，再调用模型。终态结论与状态同一事务提交；重启重做未完成的单次分析。调用模型和落库之间崩溃可再次调用模型。 |
| 独立评审 | run 仅输出 task_id、状态。human 锁定个人对该版的 PASS、HOLD 或 ESCALATE。compare 读取同一任务的双方结论、证据、CI 和是否一致；免审记录的 AI verdict 及一致性均为空。操作员的数据库权限属于本地试点信任边界。 |

### 命令约定

```text
python -m shadow_review run --db DB (--fixture FILE | --gerrit URL --change N) --ci FILE (--replay FILE | --model-url URL --model-name NAME) [--exempt-instance NAME --exempt-project NAME --exempt-id N]
python -m shadow_review human --db DB --task N --verdict PASS|HOLD|ESCALATE
python -m shadow_review compare --db DB --task N
```

## Risks / Trade-offs

单父基线代表当前补丁相对父提交的差异；目标分支可移动。CI 文件来自独立受信操作者，离线证据无法证明现场 CI 接口的身份。试点只报告 ci_ok 和技术状态，不据此声明满足 Gerrit 全部合入条件。生产连通性、隔离与放量须在现场另验。
