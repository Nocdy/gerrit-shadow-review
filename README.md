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

# Gerrit Shadow Review

先看[内网交接手册](START-HERE.md)和[最终验收记录](docs/verification/final.md)。

这个 Python 项目用命令行评审 Gerrit 当前 Patch Set。它读取补丁，生成可定位到新增行的技术意见，等人工独立判断并锁定结论后，再展示双方的差异。整个流程只在本地 SQLite 中记录结果，对 Gerrit 只发 GET。

## 从零开始跑一笔离线评审

从仓库根目录执行。需要 Python 3.12（以下命令使用 `python3`），运行时只用标准库。同一个数据库一次运行一个评审进程。下面的三个 JSON 文件分别代表变更快照、模型回放和独立 CI 记录，全程无需网络或模型服务。

```sh
demo_dir=$(mktemp -d)
cat >"$demo_dir/change.json" <<'JSON'
{
  "instance": "demo", "project": "billing", "change": 42, "patch_set": 3,
  "revision_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "base_sha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "branch": "develop", "uploader_id": 19,
  "lines": {"db/lookup.sql": {"8": "SELECT id FROM invoice WHERE id = 42;"}}
}
JSON
cat >"$demo_dir/replay.json" <<'JSON'
{"complete": true, "findings": []}
JSON
cat >"$demo_dir/ci.json" <<'JSON'
{
  "revision_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "base_sha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "status": "SUCCESS", "required_passed": true
}
JSON
python3 -m shadow_review run --db "$demo_dir/review.db" \
  --fixture "$demo_dir/change.json" --replay "$demo_dir/replay.json" \
  --ci "$demo_dir/ci.json"
```

`run` 返回任务编号和状态。空数据库的首笔任务编号为 1；使用已有数据库时，取本次返回的 `task_id`。人工先检查这版补丁，独立选择 `PASS`、`HOLD` 或 `ESCALATE`。以下用 `PASS` 演示锁定，锁定后才能对照。

```sh
python3 -m shadow_review human --db "$demo_dir/review.db" --task 1 --verdict PASS
python3 -m shadow_review compare --db "$demo_dir/review.db" --task 1
```

| 对照字段 | 怎样解读 |
|---|---|
| `route`、`verdict` | STANDARD 有技术结论。EXEMPT 跳过模型，结论为空。 |
| `findings`、`reasons` | 查看当前版本的行级证据及决策原因。合并标记、符合规则的单行无过滤 DELETE 可触发 HOLD；Java、SQL 疑点供人工复核。 |
| `human_verdict`、`agreement` | 查看人工锁定的意见和双方是否一致。免审样本的一致性为空。 |
| `ci_ok`、`would_submit` | 在本例中，这只是合成 CI 的模拟信号。CI 对应同一补丁与基线、状态成功且必跑项通过，同时满足技术 PASS 或 EXEMPT 时，`would_submit` 为真。即使为真，实际 Gerrit 提交次数仍为零。 |

同一已完成版本重复运行会复用任务；若进程在任务登记后、结果落库前退出，可用原输入重跑。若要比较回放与在线模型，请分别使用新数据库。

## 单独接入 Gerrit 或本地模型

- **只读 Gerrit**：把离线命令的 `--fixture "$demo_dir/change.json"` 换为 `--gerrit http://127.0.0.1:8080 --change 42`，并提供与该补丁及父提交对应的 CI 文件。适配器按固定 SHA 查询文件列表和 diff。当前 CLI 用于无需鉴权的本地模拟服务，或由受信网关预先完成鉴权的环境。
- **本地模型**：保留合成快照，把 `--replay "$demo_dir/replay.json"` 换为 `--model-url http://127.0.0.1:11434/v1/chat/completions --model-name qwen4:35b-a3b`。这会把补丁内容发送到指定模型端点；离线回放直接读文件。
- **免审名单**：在 `run` 命令追加 `--exempt-instance demo --exempt-project billing --exempt-id 19`。实例、仓库和当前 Patch Set 的上传账号必须全部相符。真实账号来自 `revisions[current_revision].uploader._account_id`。Change 所有者、Git 作者及前一版上传者都不授予本版豁免。

## 合成冒烟入口

脚本启动本地模拟 Gerrit，分别跑普通与免审路径。输出目录使用新的路径；如选择真实模型，先启动相应的本地服务。

```sh
python3 scripts/shadow_smoke.py --out "$demo_dir/smoke-replay"
python3 scripts/shadow_smoke.py --out "$demo_dir/smoke-live" \
  --model-url http://127.0.0.1:11434/v1/chat/completions --model-name qwen4:35b-a3b
```

固定回放、本地 Qwen4 和 Gemma4 各跑一轮。每轮模拟 Gerrit 都记录 9 次 GET，未观察到写请求。三轮普通任务均因 cleanup.sql 第 1 行命中 SQL_DELETE_ALL 得到 HOLD，免评任务的技术结论为空。独立的 Java 空指针样例中，两个真实模型均指出第 13 行的风险并转人工。

输出目录的 evidence.json 记录场景状态、请求清单和锁定后的对照结果。完整意见可从锁定后的数据库读取，例如：

```sh
python3 -m shadow_review compare --db "$demo_dir/smoke-live/smoke1.db" --task 1
```

单元与 CLI 测试可用 `python3 -m unittest discover -s tests -v` 运行。本次 20 项通过。现场 Gerrit 的身份、权限及真实 CI 来源仍待核验，合成样本未测量线上漏检率或误判率。

## Docker 离线复跑

内网虚拟机可直接使用上面的 Python 入口。使用 Docker 时，提前将带 Python 3.12 及 SQLite 的批准镜像导入本地。Dockerfile 默认使用 python:3.12-slim。本次验收通过 BASE_IMAGE 指定了已有的 Python 3.12.12 镜像，未拉取默认镜像。构建仅复制 Python 源文件，不安装依赖。

```sh
docker build --network none --pull=false --build-arg BASE_IMAGE=python:3.12-slim -t gerrit-shadow:local .
docker run --rm --network none --read-only --tmpfs /tmp:rw,mode=1777 --cap-drop ALL gerrit-shadow:local python3 -m unittest discover -s tests -v
docker run --rm --network none --read-only --tmpfs /tmp:rw,mode=1777 --cap-drop ALL gerrit-shadow:local sh -ec 'python3 scripts/shadow_smoke.py --out /tmp/smoke && cat /tmp/smoke/evidence.json'
```

这两条命令只用合成输入和容器内的回环地址。退出后临时库自动消失。需要保留数据时，提供 UID 65532 可写的独立持久目录，并把数据库及输出目录指向其中。接入内网服务时另配端点和隔离策略。

## 设计与开发

当前交付范围是单机影子 CLI。平台服务、页面和正式写回属于长期设计。GPT-6.3 Astra 负责文档与独立审查；产品代码与测试由 OpenCode 2.5.1 调用本地模型 `qwen4:35b-a3b` 和 `gemma4:26b` 编写。

- [影子评审流程 OpenSpec](openspec/changes/run-shadow-review/proposal.md)
- [Java、SQL 技术评审扩展 OpenSpec](openspec/changes/expand-shadow-analysis/proposal.md)
- [本地模型开发说明](docs/local-models/README.md)
- [影子评审验收矩阵](docs/verification/shadow-acceptance.md)
- [长期平台设计](docs/design/README.md)
