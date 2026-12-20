# 离线 OpenCode 开发手册

本次任务由 GPT-6.3 Astra 编写规格并负责独立功能审查。OpenCode 与本地 Qwen4:35b-a3b 生成产品代码、烟测脚本并修正测试；Gemma4:26b 生成多个测试初稿，其中 tests/test_open_review.py 经 Qwen4 进一步修订。DeepSeek V4 Flash 尚未实测。固定回放与真实 Qwen 烟测均已退出 0，结果见下文。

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

## 通过 file_author 交付单个文件

开发容器首选自定义主代理 `file_author`。它禁用所有工具。调用者把完整原文件（增量修改时）、当前任务、接口约定及输出格式组装为一次请求，经标准输入交给交付程序。程序读取完整文本，将其作为以下 OpenCode 命令的最后一个参数。这里的 `request_text` 指程序从标准输入取得的原始请求文本。

```sh
opencode run --standalone --agent file_author --model intranet/qwen4:35b-a3b --format json "$request_text"
opencode run --standalone --agent file_author --model intranet/gemma4:26b --format json "$request_text"
```

两条命令分别选择 Qwen 和 Gemma。两者的 Python 交付协议相同：OpenCode 退出码为 0、结束原因为 `stop`、最终答复恰含一个完整的 `python` 围栏且内容通过语法检查，才将围栏内字节原样保存到预定目标。调用者在写入后另行执行测试。交付失败时保留失败记录并向本地模型重发修复请求。所有产品文件和测试均由本地模型生成，Codex 负责规格、验收和取证，无人工修改模型输出的步骤。

成功请求按 `docs/local-models/requests/<job>.txt` 归档，内容为实际发送的完整文本。交付清单位于 `docs/local-models/requests/manifest.json`，按成功生成步骤关联请求、模型、目标文件与哈希。复现时重放归档请求，核对本次生成内容和测试结果。本目录编号提示词用于组装请求。早期的 `build` 和 `intranet_builder` 曾反复扫描上下文、触发压缩，未产生预期文件。Qwen 的本地提供方可设置 `body.reasoning_effort=none`；真实内网 SDK 的字段以实际请求协议为准。

局部修复可改用 `patch_author`，要求模型只返回带 before、after 的 JSON。接收程序核对 before 在当前目标中恰好出现一次才替换，出现零次或多次均拒收；保留修前修后哈希并重跑原场景。三个插件已加载；禁用工具的生成代理仍需调用者提供上下文、核对输出和执行测试，插件加载记录不能证明每个插件参与过某一次生成。

| 阶段 | 选用本目录的同名 .md 文件 | 实际检查 |
|---|---|---|
| 模型、快照和策略 | 01-model、02-source、03-policy | 回放无网络，Gerrit 只发 GET，技术结论与 CI 分开 |
| 持久化及入口 | 04-store、05-cli | 跨进程去重、同版人工锁定、CLI 无提前泄露 |
| 独立测试 | 06-tests-source、07-tests-model-policy、08-tests-cli | 在标准库 unittest 的输出中核对场景与退出码 |
| 烟测 | 09-smoke | 独立临时库分别验证 fixture、模拟 Gerrit 和真实模型 |
| 定点修复 | repair | 替换四个占位项，重跑同一输入与回归用例 |
| 增量规则 | 10-open-review、11-tests-open-review、12-model-review-repair | 依据 expand-shadow-analysis 验证 SQL 字面规则、技术疑点和模型报告校验 |
| 打包文件 | 14-packaging | 分别核对 TOML、忽略规则和 Python 包入口 |

按 `openspec/changes/expand-shadow-analysis/` 扩展时，向 Qwen 分别提交 model.py 与 policy.py 的完整上下文。再向 Gemma 提交独立测试任务。[打包提示词](14-packaging.md)也按目标文件分别调用。现有 Python 交付程序只接受 Python 围栏。另行接收 TOML 或忽略文件时，分别使用对应类型的单一围栏，校验 TOML 可以解析、忽略项不会排除受控文件，并保留原始输出与哈希。

## 已验证的烟测与复跑方法

开发容器 `gsr-dev` 中，固定回放记录在 `/tmp/pilot03`，真实 Qwen 记录在 `/tmp/liveQA`。两份 evidence.json 均标为 SUCCESS，各记录了 9 个仿真 Gerrit GET。两次普通任务在 SQLite 中都是 STANDARD / HOLD，model_source 分别为 replay 和 live，后者的 model_name 为 qwen4:35b-a3b。两次免评记录均为 EXEMPT，verdict 为 NULL。人工 HOLD 是烟测输入；这组数据用于检查流程，无法衡量真实评审一致率。首次两份摘要中的 compare_results 为空，详细结论取自各目录的 smoke1.db 与 smoke2.db。后续由 Qwen4 补齐导出，最终固定回放、Qwen4 与 Gemma4 三次复跑均已保留完整对照。见[最终验收](../verification/final.md)。

在项目根目录选择新的输出目录复跑：

```sh
python3 scripts/shadow_smoke.py --out /tmp/review-replay-new
python3 scripts/shadow_smoke.py --out /tmp/review-live-new --model-url http://127.0.0.1:11434/v1/chat/completions --model-name qwen4:35b-a3b
```

运行 `python -m unittest discover -s tests -v`。再建临时 SQLite 库，使用同一份样例依次运行 run、未锁定的 compare、human、锁定后的 compare，保存每条命令、退出码和脱敏输出。盲审人员在独立锁定前只查看任务回执。

真实模式单独使用 `http://127.0.0.1:11434/v1/chat/completions`，将模型服务访问记录、实际模型名与本次任务对应。OpenCode 的 `intranet/` 前缀用于选择开发模型，产品 CLI 的 --model-name 取服务提供的名称。另用 --replay 和新建临时库验证回放，记录各自来源。更换库或版本可避免终态复用掩盖实际模型调用。若服务不可用，记录未验证原因。留存每次开发调用的模型、目标文件、时间、会话记录及最终验收证据路径。
