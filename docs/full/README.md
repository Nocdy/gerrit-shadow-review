# Gerrit 评审服务 0.2.0 · 内网交付入口

**现有影子版还在测试时，先走[增量开发任务卡](INTRANET.md)。** 保留现网的模型鉴权、测试和旧库。完整源码包是对照实现，文档包可以单独交给内网开发模型。两包基于同一公开契约和本地影子版 88bc7db，未读取内网改动。默认配置不写 Gerrit。

| 目的 | 文件 |
|---|---|
| 给开发 Agent 下达任务 | [逐步提示词](INTRANET.md) · [OpenSpec](../../openspec/changes/operate-gerrit-review/specs/review-automation/spec.md) · [设计](../../openspec/changes/operate-gerrit-review/design.md) |
| 核对各模块交接字段 | [开发时接口约定](contract.md) · [配置样例](config.example.json) |
| 接通模型和构建证据 | [模型与故障恢复](MODEL.md) · [CI、虚拟机、Docker](VERIFICATION.md) |
| 值班与上线 | [控制台](CONSOLE.md) · [Gerrit 现场验收、停用和恢复](GERRIT.md) |
| 审查离线成果 | [结果及限制](ACCEPTANCE.md) · [原始请求及文件摘要](requests/manifest.json) · [审查记录说明](audit/README.md) |

## 截图里的 +2 对应哪一步

普通变更通过技术评审、低风险分流、CI 和合入门槛后，服务对当前完整 SHA 的 review 接口提交 `Code-Review` 整数票 **2**。成功回读该账号的票只代表相应补丁已获批准。若站点在投票后自行合入，服务应回读同版 MERGED。需要再按 Submit 的站点，在测试仓验收通过后才能另开 `submit_after_vote`。投票前后都要检查版本和集合。

**如果 Submitted together 出现多笔变更，即使当前修改只有一行，也不自动投 +2 或提交。** Relation chain 提供依赖线索。由服务账号读取的实际合入集合、不可见成员数和当前版本决定能否继续。若站点缺少所需 REST 字段或 submit 动作明确禁用，保留人工审批。仅凭界面按钮无法确认权限或站点插件的行为。

| 结果 | 动作 |
|---|---|
| 影子模式 | 只读。人工先锁定结论，再对照机器结果。 |
| 明确缺陷 HOLD | 允许反馈时发表问题意见，挂起等待修改，不投负票、不关闭变更。 |
| 不确定或高风险 | 移交人工。CI 尚未完成时等待，在预算内恢复，证据不足时不得放行。 |
| 普通低风险通过 | 只有显式允许写入与自动审批、服务端保护已验证、所有门槛满足时才可投票。提交另设开关。 |
| 免评账号 | 按当前补丁上传者的 Gerrit 数字账号 ID 匹配。跳过模型、不补票，仍须满足原有提交要求。新补丁重新判断。 |
| 写请求结果未知 | 保留动作意图并回查。不要删除台账、换库重发或直接重试 POST。 |

## 在内网 Linux 虚拟机启动

完整包解压后，把含有 `shadow_review/` 的目录作为应用根。使用 Python 3.12 标准库，服务需要 POSIX 文件锁。先在应用根运行离线用例。以下示例假定运维已给运行账号准备独立、可写的状态目录，实际路径可调整。

```sh
python3 -m unittest discover -s tests -v
export PYTHONPATH="$PWD"
umask 077
cd /srv/gerrit-review-state
mkdir -p review-state/ci
cp -n "$PYTHONPATH/docs/full/config.example.json" config.json
```

编辑状态目录的 config.json，填写精确项目名、Gerrit 根 URL（不带 /a）、模型完整接口（一般以 /v1/chat/completions 结尾）、模型 ID、测试分支、CI 路径和检查项。不同服务用独立 HTTPS 端点。相对路径从启动目录解析。每仓库一个服务进程和一个独立 SQLite 文件，不要指向 0.1 的数据库。生产证据目录由受信 CI 独占写入。样例 CI 记录故意过期。

让运维通过受信启动器注入以下变量，勿把值交给开发 Agent、聊天、配置文件或仓库。

| 用途 | 变量和规则 |
|---|---|
| 模型 | 首选 `REVIEW_MODEL_API_KEY`。还兼容 `OPENAI_API_KEY`、`REVIEW_MODEL_TOKEN`，按顺序取首个已设置项。配置为空时失败。已自定义变量的内网版本可保留原解析器并映射至同一调用入口。 |
| 指定模型 key | `--api-key-file` 或 `--api-key` 二选一，优先于环境变量。直接参数可能暴露在进程列表和历史中，建议用只读普通文件或环境注入。新服务必须有 key。 |
| Gerrit | `REVIEW_GERRIT_USERNAME`、`REVIEW_GERRIT_TOKEN`，HTTP Basic。由独立客户端使用，先配只读权限。 |
| 管理台 | 启用 --serve 时设置不同的 `REVIEW_ADMIN_TOKEN` 与 `REVIEW_VIEWER_TOKEN`。 |
| 构建服务 | vm/docker 使用独立的 `REVIEW_EXECUTOR_TOKEN` 和受控 executor_url。 |

先选一笔隔离测试项目中的真实编号替换 42。第一次执行完退出后，再启动常驻进程。下列命令按需要分别执行。

```sh
python3 -m shadow_review.service --config config.json --once --change 42
python3 -m shadow_review.service --config config.json --serve --port 8787
```

使用挂载文件时可在任一命令后追加 `--api-key-file /run/secrets/review-model-key`。常驻服务轮询并监听本机 http://127.0.0.1:8787 。可加 `--events` 从标准输入接收受信事件流，每行一个 JSON，例如 `{"change":{"project":"demo","number":"42"}}`。事件只提示重查，断流后继续轮询。不要将管理台直接暴露到公网。

Docker 部署可在隔离环境预装 Python 3.12 基础镜像，使用仓库 Dockerfile 构建。容器启动时覆盖默认帮助命令为上面的服务命令，显式挂载只读配置、密钥和证据目录，以及 UID 65532 可写的持久状态目录。容器内使用绝对路径。回环监听仅在同一网络命名空间可达。现场没有 Docker 时直接用虚拟机运行服务即可。

## 开通顺序和回退

1. 保持样例的 shadow 和全部写开关关闭。核对账号、盲评、API key、限流续跑、CI 绑定以及候选范围。
2. 在隔离测试项目单独切换 live 和 writeback，保持 auto_merge 关闭，仅验评论和人工移交。配置变更后核对控制台中实际生效的策略版本。
3. 按 [G01–G09](GERRIT.md) 逐项验收。授权范围内才可启用 server_guard、auto_merge、精确分支名单，先保持 submit_after_vote 关闭。+2 可能已经触发站点自动化。只有确认站点需要单独 Submit 且保护有效才允许启用它。server_guard 是已验证的声明，本项目不会安装 Gerrit 服务端规则。
4. 异常时在管理台紧急停用，检查在途动作和 Gerrit 实际票据，必要时撤销执行账号写权限，停服务并保存数据库及对应 WAL。复核后以 shadow 恢复。停用不会撤销已生效的票或已合入代码。

只评技术风险，需求号与构建分支用于追踪。0.2 首期着重 Java、SQL 新增行，默认 SQL 高风险。混合 XML、纯删除、超限或不能完整覆盖的修改均不能据此自动通过。更大范围的符号索引、跨仓调用链、现场构建服务和服务端保护属于独立接入工作。
