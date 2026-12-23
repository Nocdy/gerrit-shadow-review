# 离线验收记录 · 0.2.0

验证基线为影子版 88bc7db，测试使用合成项目、虚构账号和临时数据库。开发和回归运行于禁用外部网络的 Linux 容器。本机模型通过受限中继提供推理。依赖备料独立进行。没有将内网截图、真实地址、实际补丁或密钥用作样本。

## 运行结果

| 项目 | 实测结果 | 证据 |
|---|---|---|
| Python 3.12 标准库 | 86 项通过，覆盖原影子流程、服务入口、权限、恢复、Gerrit 与端到端写回模拟 | [完整测试输出](evidence/all01.txt) |
| 两个本地模型 | Qwen4 35B-A3B 和 Gemma4 26B 分别评审同一合成 Java 变更。每个模型各做一次主审和一次独立复核，均为 SHADOW_DONE、PASS，Gerrit 写入 0 次 | [本地推理](evidence/local-models.txt) |
| 模型认证和常驻服务 | 环境变量、普通文件、显式参数各成功一次，假网关校验凭据。事件输入结束后仍能访问概览，进程正常关闭 | [命令行验证](evidence/service-final.txt) |
| 安全门槛及恢复 | 模拟 VM 和 Docker 执行接口从 RUNNING 到 SUCCESS，幂等键稳定。多笔提交、隐藏成员、人工否决、审批元数据不全和额外未满足要求均不能放行。完整检查点无需再次调用，异常检查点未通过 | [定向验证](evidence/quality01.txt) |
| 浏览器 | 以合成任务登录、查找任务、锁定人工 PASS 后看到模型 ESCALATE，紧急停用使策略版本递增，退出返回登录页 | [列表](evidence/console-list.png) · [锁定后详情](evidence/console-unlocked.png) · [策略页](evidence/console-policy.png) |
| OpenSpec | 2 个原有变更和本轮 operate-gerrit-review 均通过严格校验 | 复核命令见下文 |

认证链路与推理质量分别验证。仿真网关校验虚构的 Authorization 值，本机推理中继不会把测试凭据传给 Ollama。这两次合成样本成功只能证明链路跑通，不能推算误放行率或严重缺陷漏检率。主审和独立复核使用独立调用，同一任务可使用同一模型。

## 复现

在完整包根目录运行。复核已有 Python 用例不需要 OpenCode、在线模型、Docker、外部数据库或真实 Gerrit。OpenSpec 校验另需预装命令。

```sh
python3 -m unittest discover -s tests -v
OPENSPEC_TELEMETRY=0 openspec validate --all --strict --no-interactive
python3 -m shadow_review.service --help
```

仅验证端到端模拟写回时，使用 `python3 -m unittest discover -s tests -p 'test_full_path.py' -v`。进一步的本机推理、浏览器和 HTTP 定向探针是交付时独立执行的补充验收，未并入 86 项计数。内网重做时按[操作手册](README.md)与[Gerrit 矩阵](GERRIT.md)记录各笔请求和回读。

## 代码与证据来源

开发 Agent 使用 OpenCode 2.5.1。Qwen4 负责主体实现及修复，Gemma4 参与控制台与认证测试。Codex GPT 团队负责需求、任务拆分、交付文档、独立审查和验收。校验了最终 22 个变更文件的 83 步生成记录（Qwen4 81 步，Gemma4 2 步），逐项比对 OpenCode 的模型、会话、版本、输入提示词摘要和输出文件摘要。完整记录见 [manifest.json](requests/manifest.json)。已被整文件替换的草稿不计入最终链。中间输出可能尚未通过测试。

## 现场未验证

- 内网代码和现有凭据扩展未提供，本交付未替换内网测试分支。DeepSeek V4 Flash、真实模型网关与行内证书待现场联调。
- 尚未连接真实 Gerrit、编译执行器或 CI。站点插件是否在 +2 后自动合入、当前账号能否投票、标签是否跨版本继承、合入集合及最终原子保护，均须在隔离测试仓实测。未投真实票、未提交真实 Change。
- 现有实现提供轮询、事件输入、单库单进程、受控执行接口和轻量本机控制台。虚拟机隔离、编译环境和 CI 证据发布器由内网提供。没有部署远程执行守护进程。
- 代码评审以新增行及其证据为主，不承诺完整跨文件语义分析。缺少完整覆盖时保留人工处理。控制台指标是人工初判对照，分歧二次裁决和 P0/P1 真值还要另行收集。
