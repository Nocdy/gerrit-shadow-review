# 0.3.0 · 内网慢模型评审

**建议先选一批已经人工评完的变更，在独立影子实例试跑 slow。** 现有环境变量和指定 key 两种接法都可保留。新功能在 `python3 -m shadow_review.service` 生效。原命令行回放和标准档继续可用。

| 你手里的版本 | 从这里开始 |
|---|---|
| 自行改过 0.2，准备让内网模型升级 | [增量任务卡](INTRANET.md)与[本次 OpenSpec](../../openspec/changes/optimize-slow-model-review/specs/slow-review/spec.md) |
| 正在测 0.1，只有影子命令 | 先用 [0.2 任务卡](../full/INTRANET.md)接入常驻服务，保留你们的认证适配，再实施本轮卡片 |
| 想先看效果 | [离线对照](ACCEPTANCE.md) · [传输复测](transport-qa.md) · [评审证据复测](evidence-qa.md) |
| 想直接试参考实现 | [慢模型配置](config.slow.example.json) · [环境、密钥与启动](../full/README.md) · [真实站点放行检查](../full/GERRIT.md) |

## 先改一个字段

在现有有效的服务配置副本中加入 `"review_profile": "slow"`。先保持原来的非流式网关。配置会改变任务指纹，请为对照组使用独立数据库、只读账号和相同版本的可信 CI 证据。不要并行启动两套带写权限的服务。

下表列出新增字段。完整 JSON 示例在 [config.slow.example.json](config.slow.example.json)，项目、Gerrit 根地址、模型完整 URL、模型名、分支及 CI 检查项均需按站点配置。请保留 `mode=shadow` 与原来的写保护。

| 字段 | standard 默认 | slow 默认 | 如何调整 |
|---|---:|---:|---|
| review_profile | standard | slow | 只接受这两个字符串。未配置走 standard。 |
| batch_files | 不分组 | 3 | 1–6。小改动合并审查，错引文件时先降至 2，再考虑 1。 |
| batch_bytes | 不分组 | 8192 | 1024–32768。用户消息 UTF-8 字节上限，含文件名、行号及 JSON 开销。单文件过大直接人工。 |
| model_timeout_seconds | 120 | 480 | 1–1800 秒。套接字等待时间。排队或首字节慢时留足余量，仍受任务预算约束。 |
| model_output_tokens | 512 | 384 | 128–2048。每次请求最大输出量。经常因长度截断时先减小分组，再提高至 512 或 768。 |
| model_stream | false | false | 只有网关确认支持兼容 SSE 时才改 true。先试一笔正常变更和一笔故意断流。 |

原有 `deadline_seconds` 限制整笔任务，`max_calls` 限制请求总数，`max_tokens` 是保守的预算估算，不等于模型实际计费量。一组至少两次请求，另给重试留余量。比如 6 个小文件每组 3 个，正常需 4 次请求。若文件较大而每组只有 1 个，则需 12 次，原有 10 次预算不足会转人工。可根据现场耗时、队列和允许的总预算调整。不要同时放开所有上限。

### 启动与回退

参考实现解压到独立目录，在 Linux Python 3.12 环境使用。示例假定已经按 [0.2 启动说明](../full/README.md)准备应用根、运行目录、凭据、只读 CI 发布目录以及可写状态目录。先在应用根执行回归，再从受信状态目录启动。把示例编号 42 换成测试仓的 Change 编号。

```sh
python3 -m unittest discover -s tests -v
export PYTHONPATH="$PWD"
cd /srv/gerrit-review-state
umask 077
cp -n "$PYTHONPATH/docs/slow/config.slow.example.json" slow.json
```

填写 slow.json 中的占位项，核对 `required_checks` 非空，注入已有 `REVIEW_GERRIT_USERNAME`、`REVIEW_GERRIT_TOKEN` 和模型凭据后分别执行下列命令。常驻管理台另需原有管理员与查看者令牌。

```sh
python3 -m shadow_review.service --config slow.json --once --change 42
python3 -m shadow_review.service --config slow.json --serve --port 8787
```

指定 key 文件仍用 `--api-key-file /run/secrets/review-model-key`，与 `--api-key` 互斥。显式指定优先，其后依次为 `REVIEW_MODEL_API_KEY`、`OPENAI_API_KEY`、`REVIEW_MODEL_TOKEN`。内网已有其他变量名时保留映射。不要在项目配置里填 key。现有站点的模型服务必须支持实际请求里的 JSON 对象格式和模型选项。slow 使用 temperature 0，若网关不接受该参数，请按任务卡在现场网关适配层明确转换并测试。

恢复原配置时先停新实例，核对在途写请求及未确认结果，保留状态库。恢复之前的配置文件并启动原实例。只改 profile 而保留显式的超时、输出上限、stream 时，这些自定义参数会继续生效。

## 评审方式如何变化

1. **先处理能确定的结论。** 例如本地规则命中未限定的整表删除，直接 HOLD，授权反馈时按原规则评论，不再耗时询问模型。超限、混合不支持的文件或命中高风险策略仍转人工。
2. **按组发送必要证据。** 同一补丁内排序相邻的文件按数量和字节双限成组。主审核对新增行为及空指针、边界、事务、并发、SQL、权限、凭据、资源、异常与控制流。独立复核只看到同一组源行，另找反例和可见的调用关系。没有额外的关键词专项往返。
3. **逐条核验。** 需要全部文件 ID、准确新增行和同行逐字证据，记录触发、影响和修复建议。证据不符不判通过。只有固定类别和位置进入检查点，业务代码、模型自由文本不会作为自动评语发布。对同一类、同一位置保留最高严重度。模型疑点与分歧一律交人工。
4. **只补未完成的阶段。** 请求前预留预算，完整阶段写入 SQLite。429 或中途失联由现有调度器安排重试。任务、基线、配置和提示词必须一致。中断的文本不拼接到下次请求。收到明确截断、格式错误或预算不足时转人工。
5. **沿用 Gerrit 的授权边界。** 技术 PASS 后仍由原有 CI、分支、变更组、人工否决、停用及版本检查决定下一步。若开启写入，+2 和 Submit 仍是两个不同动作。慢模式不会扩大执行账号权限。

SSE 仅处理单个候选、单行 data JSON、可选冒号心跳、stop 与 [DONE]。流式能让服务接收持续输出，模型本身每秒生成的 token 数不变。请求头阶段的缓慢响应仍可能占用线程超过截止时间，迟到结果不会授权。服务单进程顺序调度，大量任务时需监控积压。

## 参考来源与采用范围

- [Superpowers · Requesting Code Review](https://github.com/obra/superpowers/blob/main/skills/requesting-code-review/SKILL.md) 强调向独立审查者提供专门准备的上下文。这里将复核输入限定在同组新增行，避免继承主审观点。
- [Alibaba · Open Code Review](https://github.com/alibaba/open-code-review) 采用确定性处理与模型判断相结合的方式，并组织文件分组。这里用规模可控的路径排序分组，不执行仓库工具，也不声称已做全仓依赖分析。
- [Anthropic · Code Review](https://github.com/anthropics/claude-plugins-official/blob/main/plugins/code-review/README.md) 利用多角度评审和筛选减少误报。这里使用两段串行评审和可校验的文件、行号、证据约束，不依赖模型自行给出的置信分批准 Gerrit。

这些公开仓库用于设计调研。服务运行无需访问 GitHub 或安装上述插件。
