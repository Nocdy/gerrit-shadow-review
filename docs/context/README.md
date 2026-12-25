# 0.4 使用手册 · 按变更行追踪调用链

适用入口为 `python3 -m shadow_review.service` 的 slow 档。独立的旧版命令、标准档和未提供上下文配置的慢模型档保持原样。先用[影子配置](config.context.example.json)在单个项目试用。已有 0.3 的内网分支需要自行落地时，直接看[开发任务卡](INTRANET.md)。

## 一个例子

某次修改只涉及 Controller 的返回语句和 Mapper XML 的查询，两者落在不同批次。第一批以返回语句所在方法为起点，沿字段调用查找 Service 接口的实现，再查 Mapper 方法对应的 XML、复用片段和表定义。第二批从 XML 的语句 ID 反向查 Java 调用方。服务和 SQL 即使没有改动，也能出现在相关批次。没有引用关系的同名方法不会仅因名字相似就被选中。

```text
Controller.show                         第一批受审行
  └─ OrderService.load → ServiceImpl.load    其余文件按需读取
       └─ OrderMapper.find → Mapper.xml      第二批受审行
            ├─ include / resultMap
            └─ orders → schema.sql
```

模型收到两种数据。files 中只有当前批次可评审的变更行，context 给出来源文件、行区间、符号、相邻关系键、方向、深度和摘录。方向相对上一步节点，self 为本批起点，callee 为被引用项，caller 为引用方。相同节点只保留第一条访问路径，不能从列表推断完整运行轨迹。模型不能请求任意文件或执行工具。它只能给本批变更行写意见，引用证据仍要通过逐行匹配。没有需求推断，也不会对未改方法发表评论。

## 接入顺序

1. 受信 CI 已经持有待审 Patch Set 的 Git 对象。项目参数由管理员固定映射到本地仓库，revision 由 Gerrit 的当前 revision 字段提供。禁止从提交说明、构建分支 HEAD、工作树或开发者上传的 SQLite 获取可信身份。
2. 在安装了本版本代码的受信构建节点运行下方命令。使用独立的工具安装目录，切勿从待审代码所在目录启动 Python。仅此步骤需要 Git。构建工具不执行项目脚本、不 checkout、不联网。若使用服务镜像，构建器可在另一个有 Git 的 CI 节点运行。
3. 受信 CI 成功后才触发本轮评审。索引未就绪会结束本轮并转人工，后续补齐须从控制台对该版本重试，或按本站流程开启新任务。不要把缺索引当作正常等待模型。
4. 以只读方式向服务暴露同一项目的索引目录。使用专有身份和受控 ACL，确认服务用户可读。示例按相同服务 UID、CI 可写而服务只读挂载设计。不同 UID 需由发布端完成受控权限交接。索引名为完整小写 40 位提交号加 `.sqlite`。

```sh
# 受信 CI，以下变量来自 CI 受控环境
umask 077
python3 -m shadow_review.context_index \
  --repo "$LOCAL_GIT_MIRROR" --project demo \
  --revision "$GERRIT_PATCHSET_REVISION" --out /srv/review/context/demo
```

评审侧从样例复制一份现场配置，替换项目名、目录、允许分支、Gerrit 与模型网关地址和模型 ID。保留原有 CI 证据目录和校验项。Gerrit 凭据按旧版通过 REVIEW_GERRIT_USERNAME、REVIEW_GERRIT_TOKEN 注入。模型优先使用指定的 `--api-key-file` 或 `--api-key`（两者互斥），其后依次为 REVIEW_MODEL_API_KEY、OPENAI_API_KEY、REVIEW_MODEL_TOKEN。生产优先使用受限文件或凭据注入，避免命令行泄露。已有内网代码支持的其他环境变量也应保留。

```sh
# 环境中已经注入密钥，context.json 为现场配置
python3 -m shadow_review.service --config context.json --once --change 42
# 或使用受控密钥文件运行常驻服务
python3 -m shadow_review.service --config context.json --serve --port 8787 \
  --api-key-file /run/secrets/review-model-key
```

## 慢模型预算

| 参数 | 未指定时 | 影子样例 | 约束 |
|---|---:|---:|---|
| context_dir | 关闭 | 项目专有绝对路径 | 提供任何上下文参数均要求 slow 与该路径 |
| context_depth | 4 | 5 | 1–8 跳 |
| context_nodes | 8 | 12 | 每批 1–24 个节点，含起点 |
| context_bytes | 4096 | 4096 | 每批 256–32768 个 UTF-8 字节，含元数据 |
| batch_files | 3 | 3 | 1–6 个变更文件 |
| batch_bytes | 8192 | 8192 | 每批 1024–32768 个 UTF-8 字节，含提示中的变更行与附加证据 |

- 一条摘录最多 12 行，各级关系查询每方向每键最多处理 32 项。按队列就近查询。超限丢弃候选或截短窗口并记录原因，保留原变更行。单批原始输入仍超限则转人工。
- 每批主审和独立复核各一次，成功首轮为 2 × 批数。检索过程无额外推理请求。样例 max_calls 为 10，未重试时最多完成 5 批。网关限流、临时失败沿用受限重试和断点。过期、超预算、缺覆盖或结论冲突一律不放行。
- 每次尝试按系统和用户提示的 UTF-8 字节数、256 额外余量、预留输出上限计入 max_tokens。该数为保守预算单位，不能用作账单 token。model_output_tokens 仍为 384。batch_bytes 不含系统提示和 HTTP 外壳。慢网关可先测 2048 与 4096 两个 context_bytes 档，记录截断率、首字时间及端到端 P95，再决定是否扩大。
- 指纹覆盖变更内容、当前提交、角色、模型、关键策略、上下文片段和不确定原因。相同请求复用合法断点，等待 CI 后也要复查索引。发现证据变化时转人工。任务库保留定位信息与预算，源码索引另存。控制台在解除盲审后仅显示统计与固定原因，不展示原始片段。

## 何时转人工

| 原因 | 处理 |
|---|---|
| context unavailable | 检查索引目录、版本、项目、权限、摘要及逐行匹配。没有有效索引时不调用模型 |
| no_anchor、unresolved | 无对应语法节点，或找不到目标定义。检查跨模块包名、Mapper namespace、资源路径和表定义 |
| ambiguous、dynamic | 多个候选、反射、部分未知调用或动态替换。查明真实运行时绑定 |
| truncated、depth_limit | 窗口、节点、扇出、字节或深度上限。用相同样本调整预算，避免凭不全证据放行 |
| sensitive | 附加上下文命中敏感标识，片段被排除。拒绝放宽凭据规则来换取通过 |
| xml_change、risk_pattern、removed_lines | 可分析新增侧，保留人工判断。纯删除、无法验证的差异和不支持的文件仍按不完整处理 |

技术缺陷沿用现有 HOLD 或 ESCALATE 路径。Code-Review +2 和 Submit 仍是两个权限与动作。此次没有修改豁免账号、关联变更限制和 CI，示例豁免列表为空、自动合入和写回关闭。影子模式不投票、不评论、不合并。

## 现场边界与运维

- 静态启发式解析覆盖常用 Java 字段、参数、接口与实现、常见 Spring 注解和 XML Bean、MyBatis statement、include、resultMap、常见 SQL 表引用和 DDL。按名称匹配，无法证明重载选择、运行时代理、复杂泛型、动态 SQL 或全部跨模块依赖。只检索该项目该提交，未识别的边仍可能漏检。敏感词过滤也无法替代数据分级和内网隔离。
- 每次构建扫描当前提交中符合条件的 UTF-8 普通文件，单文件上限 1 MiB，总量 256 MiB，最多 50,000 个目标文件。忽略构建目录及符号链接。包含非 UTF-8 文件名、不合法 XML、超限可审文件的仓库应先评估兼容性。大项目分项目启用，并给构建步骤配置资源与时间上限。当前实现未做跨版本增量索引。
- 索引包含文件全文。只放在与原仓库同等保护的加密存储中，拒绝补丁作者写入。摘要用于识别不一致，不能代替受信发布。保留当前及在途 Patch Set，终态且不再需要排查的旧索引由内网保留策略定期回收。不得上传索引、生产请求、令牌、源码或控制台截图。
- 回退时停新任务，保留评审库与在途证据，移除四个 context_* 配置项后按原 slow 配置启用新任务。不要对缺证据的旧任务自动重评并放行。现场测试前保持影子模式。
