# 把 0.4 接到内网已有的 0.3 分支

先把下方“总控”发给 OpenCode。收到现场差异报告后，每轮只发一张任务卡。让本地 Qwen4 承担实现，DeepSeek V4 Flash 独立检查测试和边界。离线模拟用 Gemma4 代替后者。模型较慢时，每次只让它修改卡片中一个文件，完成后从单测继续。不要向外部服务提交任何现场数据。

[本轮 OpenSpec](../../openspec/changes/add-revision-call-context/proposal.md) · [设计决策](../../openspec/changes/add-revision-call-context/design.md) · [验收规范](../../openspec/changes/add-revision-call-context/specs/call-context/spec.md) · [运行手册](README.md) · [原始请求清单](requests/manifest.json)

## 总控 · 可直接发送

> 你在无互联网的内网维护 Python 3.12 的 Gerrit 评审平台。只实现 add-revision-call-context。先读本轮 proposal、design、specs、tasks 和 docs/context/README.md。给出你实际找到的现有文件、函数签名、评审模式、密钥来源、断点存储、WAITING_CI 复用点、人工接管路径与本设计的差异，并列出基线测试结果。保留现网环境变量、指定 key、文件注入和自定义网关适配。禁止把 key、生产源码、日志和网关返回抄入文档或测试。只用本地仓库与标准库。不要安装外部包、访问公共网络、修改真实 Gerrit、调用真实业务数据或执行待审仓库脚本。实现阶段按一张卡一次的顺序，先编写失败测试再做最小修复。测试用合成临时仓库，只有测试夹具可以写入该临时 Git。评审运行时无 Git 写接口、无 shell、无任意路径读取工具。全部验收在影子模式，既有 CI、人工接管和审批限制不能削弱。每轮只报告改动文件、具体命令、实际结果和未解决问题。

## 卡 1 · 建立可反复运行的样本

> 创建临时 Git 项目 demo，准备 Controller.show 调用 OrderService.load，ServiceImpl 实现该接口并调用 OrderMapper.find，Mapper XML 的 select 连接 schema.sql 中 orders 表。另加一个无关的 Decoy.find。变更只有 Controller 的 return 行和 XML 的 SELECT 行，batch_files 设 1，强制分两批。所有文件位置从真实字符串求行号，保持缩进；快照 lines 为路径到行号字符串再到行原文的双层字典。另准备 @Qualifier、XML property、两个目录同名 SQL、include、resultMap、动态替换及循环依赖。只能替换 model.review 或用回环假网关，不得自行伪造解析结果、上下文、PASS 或调用次数。

## 卡 2 · 分三个文件完成符号解析

> 先实现 java_symbols.scan(path,text)，再实现 data_symbols.scan(path,text)，最后实现 test_context_symbols.py。每个节点返回 symbol、start、end、defs、refs、uncertain，行号为一基闭区间；字符串偏移不能当行号。按完全相同的键连接。type:全限定类名，call:全限定类名.方法，接口抽象声明定义 decl:全限定类名.方法 并引用对应 call，具体实现定义本类及实现接口的 call。识别 package、import、成员、参数、类内调用、Service 和 Qualifier。普通类不自动注册 Bean。掩码字符串和注释，保留位置。未知调用或反射必须保守处理。
>
> XML 用 expat 实际回调，禁用自定义实体和外部加载，允许常规 MyBatis PUBLIC DOCTYPE。按语句收集字符回调再分析 SQL，跨行的 FROM、嵌套 include、resultMap、namespace 及 XML Bean 的 property 和 constructor-arg 都要检查。bean:id、sql:小写表名、resource:类路径相对路径。classpath:db/install.sql 只能匹配相应路径，不能忽略目录。DDL 定义表，DML 引用表。SQL 仅作为文本证据。

## 卡 3 · 受信 CI 索引

> 实现 context_index.build(repo,project,revision,out) 和同名命令行模块。仅从本地受信 Git 对象读取指定 40 位小写 SHA 的 commit。受限环境、固定 argv、禁用替换、网络和可选锁。只用 ls-tree、cat-file。按目标类型及目录筛选后限制文件数和体积。对 --batch 单进程逐个写入、flush、读取头和正文，再读取下一个。严格校验编码、范围、对象及上限。使用两个 scan，禁止内置第二份扫描逻辑。在项目专属目录以同目录临时 SQLite 和原子替换发布 SHA.sqlite。异常不发布。证实脏工作树不会污染结果，大 JAR 不妨碍索引，超大 SQL 则拒绝发布。索引含完整源码，不能进入评审任务库或安装包。

| 表 | 列与含义 |
|---|---|
| meta | key 主键和 value，格式 ctx1、project 和 revision |
| files | path 主键、body 和原文 UTF-8 的 SHA-256 digest |
| nodes | id 整数主键、path、start、end、symbol、uncertain |
| defs 和 refs | name、node。建立两方向复合索引，并给 nodes 的 path、start、end 加索引 |

## 卡 4 · 图检索与预算

> 先实现 context_walk.walk(conn,seeds,depth_limit,nodes_limit)，后实现 context_graph.resolve(cfg,snap,groups)。walk 以整数 ID 作种子，返回按队列访问的四元组列表和原因列表。每个四元组含 id、via、direction、depth。正向 refs 到 defs，反向 defs 到 refs，保留前缀。只有同一引用存在多个定义才叫歧义；叶节点没有引用很正常。限制扇出，防环，跳过本类 type 反查的同文件兄弟方法。发现遗漏必须标记。
>
> resolve 只读一次该提交的受信 SQLite，核对项目、revision、文件 digest 和全部改动行。不能跟随索引符号链接。逐组按每行查覆盖节点，优先最小范围和方法。图覆盖范围是整个 revision。使用 visits 加载相关文件，缓存已读文件。提取最多 12 行，附 path、start、end、symbol、via、direction、depth、text。敏感片段整体丢弃并转人工。每个候选用紧凑 UTF-8 JSON 的累计长度和真实 compact.user 长度双重校验。返回与 groups 等长的片段数组列表及去重原因。确认无整表加载和逐跳 LLM 查询。

## 卡 5 · 接入慢模型、断点和控制台

> 先在 service 校验四个 context 参数。gerrit 的增删总数保持原义，另计 removed_lines。analysis 仅在 slow 且启用目录时走 context_review。先执行本地阻断检查，再校验增加侧、上限与完整性。风险命中、XML 变更和含删除的替换可出意见但始终转人工。efficient 保持分组算法，将同一组的上下文独立交给两个角色。compact.user 保持 required_ids 原义。保留原 API key 来源、超时、限流和重试。把上下文、原因、已选版本、配置和原策略纳入指纹，重算每次尝试的预算，不保存源码。engine 在 WAITING_CI 恢复时重新验证；能命中同一断点就不发新请求。影子结果解盲后才展示批数、节点、字节及白名单原因，屏蔽原文、任意字段和未识别原因。

## 卡 6 · 给第二个模型独立验收

> 独立读实现和用例，拒绝只看开发者总结。审查是否存在静默丢边、同名误绑、漏审删除、上下文泄露、断点跨版本复用、截断后通过。换一组名字和目录再实验。至少证明两批首轮 4 次，相同断点重放 0 次；上下文少 1 字节时不超预算；改动未变更的关联文件并同步修改 digest 后，不能沿用旧 PASS。确认缺索引零请求，CI 等待期间移除索引不会投票。确认旧档不要求索引，影子期间 Gerrit POST 为 0。逐项保留真实输出，发现问题时给最小可复现输入和失败断言，禁止削弱断言。

## 验证入口

```sh
python3 -m unittest discover -s tests -p 'test_context*.py' -v
python3 -m unittest discover -s tests -v
openspec validate --all --strict --no-interactive
```

测试构建器的机器要有本地 Git，检查输出是否有 skip。未安装 OpenSpec CLI 时可在受信工具机离线复核文档。

### 如何使用原始请求

requests/manifest.json 按文件记录每一步的模型、版本、请求文件与输入输出哈希。file_author 是新文件任务，patch_author 是以旧源码为输入的精确替换任务。请求文件含生成过程中的旧版本或被退回的参考文本，完整保留以便重放和复盘。不要将这些旧源码覆盖内网分支。优先执行上面的最终契约和测试，仅在需要复盘某个文件时逐份打开对应原始请求。现场基线不同就重新提供本地文件的最新内容。模型可替换，逐字复现输出不是验收目标。
