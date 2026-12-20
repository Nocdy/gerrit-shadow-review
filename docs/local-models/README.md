# 离线 OpenCode 开发手册

本次任务由 GPT-6.3 Astra 编写规格并负责独立功能审查。产品实现交给 OpenCode 与本地 Qwen4:35b-a3b，测试和烟测交给 OpenCode 与本地 Gemma4:26b。此次 Gemma 代替 DeepSeek V4 Flash。开发负责人已确认下列运行环境、插件加载和规范校验结果。OpenCode 已收到实现任务，CLI 和功能验收仍待执行。

## 复用开发环境

| 组件 | 本次环境 |
|---|---|
| 基础环境 | `node:24-bookworm`，`linux/arm64`，Node 24.22.3；Python 3.12.12，标准库 sqlite3 使用 SQLite 3.40.1 |
| OpenCode | 官方 v2 标签对应的 `@opencode/cli@2.5.1`，实际执行文件为 `@opencode/cli-linux-arm64/bin/opencode` |
| 已加载插件 | Superpowers 7.1.0，上游提交 `522986dabe61efd8bee711a6ffe30df679cf6195`；`@tarquinen/opencode-dcp@3.2.2`；`oh-my-opencode-slim@3.0.9` |
| MCP 配置 | 已关闭 gh_grep、websearch、context7、grep_app |
| OpenSpec | `@fission-ai/openspec@2.4.1` |

在内网复用时，将制品准备与项目开发分开。准备机只处理经批准的离线 npm 包、传递依赖、对应架构的原生包、插件源码及基础镜像，不挂载项目源码或凭据。核对锁定版本和制品清单，再经本单位批准的制品库或离线介质导入内网。手册随附配置说明，实际二进制由内网制品管理流程分发。

开发容器采用 Docker `--network none`，通过只读挂载的套接字代理，将容器内 `127.0.0.1:11434` 映射到本地 Ollama API。只读指挂载权限，模型推理仍需对 API 发送 POST。在等价环境保留这条单一连接，并确认所需模型已在本地预置。接入配置参考 [OpenCode 脱敏配置](config/opencode.json) 和 [Slim 脱敏配置](config/oh-my-opencode-slim.json)。替换本单位的内网模型别名和已批准的本地插件路径，凭据由运行环境提供。

本次在新工作区先执行下列初始化，将项目已有的 docs 和 OpenSpec 变更覆入后再执行校验。在已有项目中直接校验其现状即可。

```sh
openspec init --tools opencode --scope project --no-animation
# 在准备好的项目根目录恢复受控文档及 openspec/changes/run-shadow-review/
openspec validate run-shadow-review --strict
```

本次严格校验已通过。它检查规格工件；运行行为由[黑盒验收表](../verification/shadow-acceptance.md)逐项验证。

## 单文件任务

从开发容器的项目根目录调用 OpenCode，将一个文件的全文作为一个参数传入。01 使用内置 build，02 至 05 使用限制上下文的自定义主代理 intranet_builder；下列第二条以 02 示范相同调用方式。第三条是后续使用 Gemma 编写测试的示例。

```sh
opencode run --standalone --agent build --model intranet/qwen4:35b-a3b --format json --auto "$(cat docs/local-models/01-model.md)"
opencode run --standalone --agent intranet_builder --model intranet/qwen4:35b-a3b --format json --auto "$(cat docs/local-models/02-source.md)"
opencode run --standalone --agent intranet_builder --model intranet/gemma4:26b --format json --auto "$(cat docs/local-models/07-tests-model-policy.md)"
```

| 阶段 | 选用本目录的同名 .md 文件 | 实际检查 |
|---|---|---|
| 模型、快照和策略 | 01-model、02-source、03-policy | 回放无网络，Gerrit 只发 GET，技术结论与 CI 分开 |
| 持久化及入口 | 04-store、05-cli | 跨进程去重、同版人工锁定、CLI 无提前泄露 |
| 独立测试 | 06-tests-source、07-tests-model-policy、08-tests-cli | 在标准库 unittest 的输出中核对场景与退出码 |
| 烟测 | 09-smoke | 独立临时库分别验证 fixture、模拟 Gerrit 和真实模型 |
| 定点修复 | repair | 替换四个占位项，重跑同一输入与回归用例 |

## 扩展 Java 与 SQL 技术评审

01 的首次调用使用默认 build。该会话反复读取上下文并触发压缩，未写入目标文件。重试时保留原提示词，使用 intranet_builder，在本地 Qwen 的提供方请求配置中将 `body.reasoning_effort` 设为 `none`。换用内网 SDK 时，以本单位实际支持的配置字段及发出的请求为准。通过会话日志核对具体写入路径和验证命令，单凭会话结束无法确认文件已生成。

```sh
opencode run --standalone --agent intranet_builder --model intranet/qwen4:35b-a3b --format json --auto "$(cat docs/local-models/01-model.md)"
```

增量任务以 `openspec/changes/expand-shadow-analysis/` 为准。实现 [10-open-review](10-open-review.md) 时分两次指定目标文件，先改模型提示与校验，再改服务端规则。两处均写入后交由 Gemma 执行[增量测试任务](11-tests-open-review.md)。

```sh
opencode run --standalone --agent intranet_builder --model intranet/qwen4:35b-a3b --format json --auto "目标文件 shadow_review/model.py。$(cat docs/local-models/10-open-review.md)"
opencode run --standalone --agent intranet_builder --model intranet/qwen4:35b-a3b --format json --auto "目标文件 shadow_review/policy.py。$(cat docs/local-models/10-open-review.md)"
opencode run --standalone --agent intranet_builder --model intranet/gemma4:26b --format json --auto "$(cat docs/local-models/11-tests-open-review.md)"
```

## 运行验收

运行 `python -m unittest discover -s tests -v`。再建临时 SQLite 库，使用同一份样例依次运行 run、未锁定的 compare、human、锁定后的 compare，保存每条命令、退出码和脱敏输出。盲审人员在独立锁定前只查看任务回执。

真实模式单独使用 `http://127.0.0.1:11434/v1/chat/completions`，将模型服务访问记录、实际模型名与本次任务对应。OpenCode 的 `intranet/` 前缀用于选择开发模型，产品 CLI 的 --model-name 取服务提供的名称。另用 --replay 和新建临时库验证回放，记录各自来源。更换库或版本可避免终态复用掩盖实际模型调用。若服务不可用，记录未验证原因。留存每次开发调用的模型、目标文件、时间、会话记录及最终验收证据路径。
