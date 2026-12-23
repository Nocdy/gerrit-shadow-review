# 模型网关接入与排错

## 首次接入

先向模型平台取得三项信息：已批准的完整对话 URL、精确模型名，以及可访问该模型的 API key。URL 要以 `/chat/completions` 结尾，例如 `https://model.example.invalid/v1/chat/completions`。把地址填入受信配置的 `model_url`，把平台提供的模型标识原样填入 `model_name`。不要把凭证填入模型名或 URL。远端需要 HTTPS，并通过系统信任链验证证书。仅本机回环仿真允许 HTTP。新服务启动总是要求模型密钥，旧命令可使用无密钥的本机仿真或离线回放。适配器禁用自动跳转和环境代理，应直接配置最终地址。

真实接入从旧 CLI 的单笔合成快照开始。以下示例在项目根目录执行，变量由部署者设置；`MODEL_KEY_FILE` 是已挂载的凭证文件路径，`FIXTURE` 是已准备好的合成变更 JSON。

```sh
python3 -m shadow_review run \
  --db "$REVIEW_DB" --fixture "$FIXTURE" \
  --model-url "$MODEL_URL" --model-name "$MODEL_NAME" \
  --api-key-file "$MODEL_KEY_FILE"
```

| 密钥来源 | 实际选择规则 |
| --- | --- |
| 显式输入 | CLI 的 `--api-key-file` 与 `--api-key` 互斥。两者都把一个显式值传给网关。交互联调优先用文件，命令行参数可能出现在进程列表或终端历史。 |
| 环境变量 | 无显式输入时，依次取第一个存在的 `REVIEW_MODEL_API_KEY`、`OPENAI_API_KEY`、`REVIEW_MODEL_TOKEN`。服务进程也可用这个顺序注入密钥。第一个已设置项为空或格式错误会失败，删除无效项或修正该项后再试。 |
| 文件格式 | 普通文件，密钥长 1～4096 字节，只接受可见 ASCII，不能包含空格或制表符。允许一个结尾 LF 或 CRLF。凭证文件最终路径不能是符号链接。 |
| 本地回放 | 改用 `--replay "$REPORT_JSON"` 替代模型 URL、模型名和密钥参数。回放只校验本地报告，可排查报告结构；验证鉴权要用 live 调用。 |

密钥轮换时更新注入源，并确认运行中的进程实际接收到新值。已有终态的旧 CLI 任务会复用原结果。要验证新密钥，可以用另一个合成变更或专用验证数据库先做单笔调用，并保留原评审库。

## 报告与盲评

网关发送一次非流式 POST，正文内含模型名、系统指令和以数据形式编码的变更行。分析器按文件分配主评、专项与独立复核，每次调用请求最多 512 个输出 token。适配器要求兼容 `response_format=json_object` 和 `reasoning_effort=none` 的对话接口。HTTP 响应读取上限为 10 MiB，单次调用的网络超时参数为 120 秒。

成功响应必须只有一个 choice，且 `finish_reason` 为 `stop`。其 `message.content` 应是 JSON 字符串，解码后的报告只有 `complete` 与 `findings`，例如 `{"complete":true,"findings":[]}`。Markdown 围栏、重复键、工具调用、截断和拒答均会触发错误或转人工。技术发现要提供可在本次快照逐字核对的路径、新侧行号、引用以及非空解释与建议。

旧 CLI 的 `run` 正常结束只打印任务编号和 `done`。模型不可用时，它仍运行本地规则，可产生 HOLD 或 ESCALATE。先由人工独立锁定真实结论，再用同一数据库查看对照。

```sh
python3 -m shadow_review human --db "$REVIEW_DB" --task "$TASK_ID" --verdict "$HUMAN_VERDICT"
python3 -m shadow_review compare --db "$REVIEW_DB" --task "$TASK_ID"
```

## 判断下一步

| 现象 | 排查或处理 |
| --- | --- |
| `api_key_file_invalid` 或 `auth` | 检查进程所选的凭证来源、文件可读性和换行格式。401/403 再核对密钥有效期、模型访问权与平台策略。日志里只记错误类别。 |
| `rate` 或 `WAITING_MODEL` | 调度器记录重试时间。429 的 `Retry-After` 可为秒或 HTTP 日期，与本地退避取较晚者。不要手工反复触发同一任务。 |
| `temporary` 或 `RETRYING` | 检查网关可达性、证书链、连接中断、408 或 5xx。调度器的本地退避从约 10 秒开始指数增长并加抖动，单次本地退避封顶 300 秒；有效的更长 `Retry-After` 仍然生效。 |
| `invalid` 或 `model_failed` | 依次核对最终 URL、模型名、是否发生跳转、响应格式、结束原因及本次变更是否能在预算内完成。用合成输入重现，记录 HTTP 状态、模型名和请求时间；排错记录不要附 Authorization、密钥、完整源码或模型原文。 |
| 重启后复核，或预算耗尽 | 调度器按文件和角色尝试恢复已完成单元。尝试次数、调用与 token 预留计入预算。超额、失效或无法还原的证据应交人工复核。旧 CLI 仅做一次调用，不调度退避。 |
| `WAITING_CI` | 检查同一版本、基线与验证档位的独立 CI 证据。模型成功完成不会补齐缺失测试。 |

## 内网适配与升级

已有行内模型名映射、证书、路由或鉴权扩展时，先保留现有配置与本地补丁，再逐项对照 `shadow_review/model.py` 的 `review` 参数、凭证来源和错误类别合并更新。保留本行已批准的改动；不要用示例文件整份覆盖。升级后用合成快照分别复核正常响应、401、429、截断响应和重启后的未决发现，再启用新的模型版本。
