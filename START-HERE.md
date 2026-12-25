# Gerrit 评审服务 0.4.0

**跨批次调用链分析**　[部署与边界](docs/context/README.md) · [给内网模型的任务卡](docs/context/INTRANET.md) · [验收证据](docs/context/ACCEPTANCE.md) · [影子配置](docs/context/config.context.example.json)

已有 0.3 服务时从本轮任务卡开始。CI 按 Patch Set 完整 SHA 构建 Java、Spring XML、MyBatis 和 SQL 索引。服务按变更行取上下文，复用慢模型双审流程。此功能默认关闭，需在 slow 档显式配置目录。只拿到文档包时，先用任务卡开发并验证，再执行运行指令。

---

# Gerrit 评审服务 0.3.0

**慢模型接入**　[运行与配置](docs/slow/README.md) · [内网增量提示词](docs/slow/INTRANET.md) · [实测结果](docs/slow/ACCEPTANCE.md) · [配置样例](docs/slow/config.slow.example.json)

内网已有 0.2 服务时，先比较现场鉴权和任务表，再按增量卡接入。只有 0.1 影子命令时，先按下方 0.2 任务卡建立服务。0.3 保留标准档与原有命令。写回、自动投票和合入均默认关闭。

---

# Gerrit 评审服务 0.2.0

**0.2 基线**　[内网升级任务卡](docs/full/INTRANET.md) · [服务配置与启动](docs/full/README.md) · [Code-Review +2 现场验收](docs/full/GERRIT.md) · [离线测试记录](docs/full/ACCEPTANCE.md)

新版保留原影子命令，另提供 `python3 -m shadow_review.service`。默认不写 Gerrit。完整包包含源码，文档包只用于内网增量开发。下文是 0.1 影子版的历史说明，仅适用于旧命令和当时的验收范围。

---

# 内网交接手册 · Gerrit 影子评审

这次的目标是让本地模型独立交付一个 Python 3.12 命令行项目。项目接收单个 Gerrit Change，检查当前补丁的新增行，在 SQLite 文件库中记录技术意见。开发者先独立锁定人工结论，再对照意见和证据。只有这个影子流程已经跑过，启用自动提交另行验收。

| 你想做什么 | 从这里开始 |
|---|---|
| 已拿到完整项目，先跑一次 | [README 的离线演示](README.md)，准备 Python 3.12 即可 |
| 只有文档包，准备让内网模型实现 | 阅读下面的任务分配，然后打开[输入清单](docs/local-models/requests/manifest.json) |
| 判断本次能证明什么 | [最终验收记录](docs/verification/final.md)与[脱敏对照数据](docs/verification/results/cli-cases.json) |
| 规划下一阶段 | [长期设计](docs/design/README.md)中的十章及样例。仅把当前两项 OpenSpec 作为本轮交付范围 |

## 一、在隔离区准备输入

1. 核对[工具和模型配置](docs/local-models/README.md)。开发机提前准备 OpenCode 2.5.1、Node、OpenSpec、三项插件和 Python 3.12。本包不含镜像、模型权重、访问令牌或 npm 依赖。仅准备制品的容器可访问批准的制品源，开发容器不连接公网。
2. 把本包内的 docs 和 openspec 放进独立工作区，使用独立的 OpenCode 配置目录。三个配置示例均在 [config](docs/local-models/config/opencode.json)。先把模型地址、模型 ID 和插件绝对路径映射为内网值。示例中的 127.0.0.1 是容器内的模型代理，不能直接访问宿主机。DCP 配置中的 schema 地址仅作编辑器提示，离线时不必解析。禁用外部 MCP。
3. 先读[基础规格](openspec/changes/run-shadow-review/specs/shadow-review/spec.md)及[技术扩展](openspec/changes/expand-shadow-analysis/specs/shadow-technical-analysis/spec.md)。基础协议和扩展一起生效。冲突时以两份变更设计、交付清单和最终验收记录为准。长期设计中的服务配置、报告 Schema 和写回策略不直接适用于本轮 CLI。
4. 开发时只给模型本任务的合成数据。文件交付账户无 Git、Gerrit、发布权限。由调用方检查返回的路径和格式，在独立临时目录运行测试。禁止把模型输出直接交给 shell。重新生成的程序也需要先审阅再运行。

## 二、把任务交给本地模型

对新代码库优先按下表逐个文件发送首个请求。完整请求已经包含必要的上下文。每一轮只接收一个文件，不要求小模型通读整套设计。表中每个名称对应 docs/local-models/requests 里的同名 txt 文件。28 份文本来自最终交付的生成步骤。失败试稿没有混入。

| 阶段 | 文件与首次生成任务 | 本轮必须检查 |
|---|---|---|
| 项目 | pyproject.toml → toml，.gitignore → ignore，shadow_review/__init__.py → packagepy | Python 3.12，运行时无第三方依赖 |
| 读入 | source.py → source4，model.py → 12-model-final | 当前 SHA、当前上传人、拒绝不完整输入和重定向 |
| 评审 | policy.py → pol3，store.py → store2，__main__.py → cli3 | 规则证据、版本去重、事务边界和人工盲评 |
| 验证 | test_model_policy.py → tm3，test_source.py → ts4，test_shadow_cli.py → t-cli3，test_open_review.py → g-tech3，test_recovery.py → t-recovery | 按真实接口执行，保留失败输出，检查断言是否真的覆盖需求 |
| 演练与部署 | scripts/shadow_smoke.py → smoke3，Dockerfile → dockerfile2，.dockerignore → dockerignore | 普通和免审路径、HTTP 访问记录、无特权离线复跑 |

在已配置的开发容器内，以下命令演示首轮请求。将输出留在临时目录，逐项核验后再落盘。不要把完整会话日志提交到 GitHub。

```sh
openspec validate --all --strict --no-interactive
logdir=$(mktemp -d)
opencode run --standalone --agent file_author --model intranet/qwen4:35b-a3b \
  --format json "$(cat docs/local-models/requests/source4.txt)" > "$logdir/source4.jsonl"
opencode run --standalone --agent file_author --model intranet/gemma4:26b \
  --format json "$(cat docs/local-models/requests/g-tech3.txt)" > "$logdir/g-tech3.jsonl"
```

[清单](docs/local-models/requests/manifest.json)按目标路径组织。每个 steps 数组记录顺序、模型、代理、请求摘要、输入和输出 SHA-256。第一次生成取最终文本中的单个目标围栏。修复任务使用 patch_author，核对输入文件哈希后才可采纳 before / after，每段原文必须只命中一次。重跑模型可能生成不同内容。这时按[修复模板](docs/local-models/repair.md)重新提供当前文件、具体失败和不准放宽的断言。历史修补请求包含当时的原文，不能直接套用到新文件。模型附带解释时，独立核验唯一可用的结构化输出；不确定就重发。

本轮使用 Team Mode 分开负责规格、提示词和功能审查。OpenCode 调用 Qwen4 和 Gemma4 生成代码。Gemma4 代替本机无法部署的 DeepSeek V4 Flash。切换到内网 DeepSeek 时先改模型别名，再从测试任务开始做同一套验收，不能把本次结果视作 DeepSeek 实测。失败例和经验见[交付笔记](docs/local-models/lessons.md)。

## 三、运行时提示词与交付验收

[运行时提示词](docs/local-models/runtime-example.json)由最终模块直接导出，包含真实 system 和合成 Java 补丁的 user 字段。它用于评审待分析代码。开发代理另用 [OpenCode 配置](docs/local-models/config/opencode.json)中的 system 字段和单文件请求。

先从项目根目录运行下列命令。再按 [README](README.md) 启用可用的本地模型。固定回放和两种真实模型分别使用独立数据库。

```sh
python3 -m unittest discover -s tests -v
scratch=$(mktemp -d)
python3 scripts/shadow_smoke.py --out "$scratch/replay"
```

核对 evidence.json 的 requests 和 compare_results。普通记录应为 HOLD，免评记录的 verdict 与 agreement 均为空。人工答案在演练中由脚本提供。真实盲评时由独立评审者执行 human，不能先读库或查看模型结果。若要评价评审质量，需要另收集独立人工样本并复核分歧。

文档与提示词包只含说明、契约、配置样例、请求和验收数据。需直接执行程序时使用完整项目包或私有 GitHub 仓库。
