# Gerrit 独立核查

**历史源码核查记录。** 每轮结论只适用于该节列出的源文件 SHA-256；行号对应当时文件。下文各轮的失败不推断后续构建状态。当前现场验收状态见 [Gerrit 现场验收与停用手册](../GERRIT.md)，真实站点测试待验证。

## 开发提示交付

检查在 gr-coord 的 /project 执行。逐个用 Python Path.read_text 读取 UTF-8，断言下表列出的所有标记存在，字符数小于 2200，并对原始字节计算 SHA-256。

| 场景与文件 | 实测字符数 | 必需标记（全部命中才通过） | SHA-256 |
|---|---:|---|---|
| docs/full/prompts/gerrit.md | 1910 | NON_VISIBLE_CHANGES, permitted_labels, /accounts/self, only_ai_missing, Code-Review, AI-Review, can_submit_attested, base_sha, parent_sha, reviewers | 6c99c8085b5523b8bafc5ecba7f376861276e6cff807d6adce860edc38387887 |
| docs/full/prompts/actions.md | 1614 | db.current, only_ai_missing, submit_after_vote, Code-Review +2, AI-Review +1, UNKNOWN, verify.verify, ReviewInput.reviewers, MERGED | 757a300107155f2caec5c78cd000c9794f5db0d7551cbc19a0937c2f2ec19dce |
| docs/full/prompts/test_gerrit.md | 1553 | ThreadingHTTPServer, Code-Review +2, AI-Review +1, UNKNOWN, NON_VISIBLE_CHANGES, submit_after_vote, SQLite, WIP | c36123e48fd77fe9d48e3879cddf4c17043f5a5a7d7f3dac24be53541399ff7e |

本次检查只覆盖提示词内容。生成实现、测试结果及模拟 HTTP 日志的独立核查另行记录。

## 客户端生成后的首次源码复核

在 gr-dev 只读运行 `cd /project && nl -ba shadow_review/gerrit.py`、`sha256sum shadow_review/gerrit.py` 与 `wc -l shadow_review/gerrit.py`。受检文件为 418 行，SHA-256 为 `11e291141aa5fc10207b69ab7171204fa0b3fa2a5a3acbb7c4a9688ac30c4d6e`。本轮为静态核查，结论为未通过，没有对该版本执行代码或使用现场数据。

| 场景 | 可直接判定的源码证据 |
|---|---|
| 精确版本写入及载荷 | 第 17–20、166–184 行的允许表含 current 和 change 级动作，没有具体 SHA；载荷只验 dict，允许未批准字段。第 157–164 行 GET 只检查字符串前缀。 |
| 真实 Gerrit 查询与认证 | 第 122–125、192–194 行构造第二个问号，第 213 行按请求数而非实收条数推进，第 220–224 行只发送一个逗号连写的选项。第 110–115 行凭据依赖固定 realm。 |
| 协议解析与长期轮询 | 第 146–155 行接受缺少换行并使用原始字节自动探测编码。第 116、141–143 行的总字节计数不会随轮次清零。 |
| 变更组与提交门槛 | 第 317–322 行将缺少成员数组及任意单个成员视为独立。第 325–347 行读错未解决意见字段，以 OK 而非原生 Gerrit 审批状态为准，submittable 使用真值转换。 |
| 权限与投票 | 第 348–362 行未处理已证明的部署权限，未计算唯一缺票的条件，把本地 cfg.permitted_labels 当作投票授权。 |
| 版本与评审覆盖 | 第 232、249–265 行不核对必需状态、未知父提交和返回的分支 ref。第 267–311 行忽略配置上限、删除行、空清单，仅查看 rev.mergeable。 |

定位后在 gr-coord 写入 `docs/full/prompts/gerrit_fix.md`。校验标记包含 _RP、changes()、submittability_expression_result、max_lines、non_visible_changes、can_submit_attested；Unicode 长度实测 1780。提示词完成不表示源码修复已完成。

## 客户端拆分后的第二次源码复核

在 gr-dev 执行只读命令 `cd /project && nl -ba shadow_review/gerrit.py`、`nl -ba shadow_review/wire.py`、`sha256sum shadow_review/gerrit.py shadow_review/wire.py`。Gerrit 摘要为 f2b55d4f612a886be744da9a1c5464f2db8b31e4e664b48d011d4ec6e8e651bc，Wire 摘要为 f9a16c972ba0f26ad525d46c21eb8c545a08ce0cd1e54463476f9fa7077db7a1。静态核查仍未通过，未运行代码或接触真实站点。

| 场景 | 实际源码及判定 |
|---|---|
| 详情请求与身份 | gerrit 第 107–112 行传嵌套列表，wire 第 83–85 行要求参数值是字符串，阻断全部详情请求。gerrit 第 145–155 行将 uploader 放在 commit 下、把父提交对象当字符串；第 193–204 行把当前上传者冒充服务账号。 |
| 状态、范围和权限 | gerrit 第 125–130、172–180 行伪造 NEW 或版本 1、做不严谨的真值转换。第 207–213 行不认原生 +2 字符串。第 216–270 行对缺失规则和未决意见默认放行，用错误字段名、子串及数字猜测缺票；第 279 行把缺成员数组当作已证实空组。 |
| 快照覆盖 | gerrit 第 10–13、328 行丢弃点文件及 README；第 315、346–363 行对原生 DiffInfo 对象既未解析又未设 incomplete，lines 的返回类型与契约相反。第 383 行使用契约不存在的 instance 配置。 |
| 轮询完整性 | gerrit 第 66–97 行在失败、超页或收到重复页时返回部分结果，跳过错误条目。 |
| 传输层 | wire 第 97–106 行的解析钩子错误地拒绝空对象和多属性对象，单属性转换为 tuple；第 121 行使用默认跟随重定向的 opener，第 130、179 行显式添加认证头；第 246–250 行未默认选择标签且未排除浮点值。已告知负责人分开修复。 |
| 调用方 | engine 第 44–47 行在设置对账状态前保存；第 59 行重新延长每轮截止时间；第 129–132 行用旧结果判断资格；第 147–151 行跳过了 HOLD/ESCALATE 的正式反馈。首次和再次检视均未见 actions.py，尚待与最终实现核对。 |

在 gr-coord 复核 `docs/full/prompts/gerrit_guard.md` 的字符数及 _parse_diff_content、self.base、failing_atoms、/accounts/self、non_visible_changes、_more_changes 六项标记，全数满足，实测 1868 字符。

### 第三版的剩余问题

只读检视 d29ae974576a77a1db77900676c73fc0061334a9474229de288b052797bb6612 的 `nl -ba shadow_review/gerrit.py`，同时读取仓库既有 `docs/local-models/13-gerrit-wire.md` 中三个离线输入样例。该版已改用独立 o 参数、/accounts/self、签名分值和显式可见组，但第 171 行仍从 commit 而非 revision 读取 uploader，第 421 行仍把 DiffInfo 对象判坏，第 439–445 行读取非原生 a_line_count/b_line_count，第 466 行仍可能返回空实例。第 332–339 行要求 failing_atoms 数组成员是对象，无法匹配原生字符串原子。第 284–286 行将不明未解决意见数归零，第 383 行使缺少 enabled 的已有 submit 动作得以凭部署参数放行。静态判定未通过。定向提示 `docs/full/prompts/gerrit_native.md` 共 1211 个 Unicode 字符，包含 rev.get('uploader')、changed_lines=5、failing_atoms、self.base 和 /files/ 的例证与约束。此时尚无动作文件可供对照。

### 第四版快照与动作接口

用 `nl -ba shadow_review/actions.py`、`nl -ba shadow_review/gerrit.py`、`sha256sum shadow_review/actions.py shadow_review/gerrit.py shadow_review/wire.py` 确认正在交叉检查的两个文件为 955fad08fc2b7a10b5a988daa8ac0c64fd29175452344a45483f10d994aaa015 与 bae5915b9683f0ace879db29691dbaea21e8e19c29fbddd5c83df6530031a749。仅独立静态检查，无运行结果。Gerrit 第 171、417、466 行已处理 revision.uploader、原生 DiffInfo 对象和实例名；但第 439–445 行把原生 a/b 两个“字符串列表”当作字符串，导致正常修改被标记不完整。第 332–335 行未处理经过值域验证的单项 =MAX，第 372–381 行仍可能把存在却未启用的 submit 动作视为有权。actions 第 125–128 行使用权限组合代替 Gerrit 的 only_ai_missing，未将 complete、ai_vote 作为证据。第 326–330、383–385、453 行使用非协议 tag 或 reviewer 形状，和传输层会发生冲突；按 SHA 的 /review 和 /submit 路径形状一致。第 468–473 行未将投后合入或后续 submit 绑定原始 job SHA。当前组合未通过。定向修复提示 `docs/full/prompts/gerrit_arrays.md` 实测 919 字符，包含原生数组、审批值域和缺失权限字段的最小验收样例。

## 手册交付核对

`docs/full/GERRIT.md` 的 SHA-256 为 02904ad4e4c697e2fe8a264ff2af203c92982edf06d723579f384bec164d7acd，Unicode 字符数 3638。在 gr-coord 的 /project 读取该文件，用 Python 正则 `^\| G\d{2} \|.*\| 待验证 \|$` 按行匹配，实测 9 行。核对 Code-Review、+2、Relation chain、Submitted together、NON_VISIBLE_CHANGES、submit_after_vote=false、server_guard=false、UNKNOWN、P0/P1、/revisions/{sha}/submit、accounts/self 全部出现。检查未含完整 HTTP(S) URL、认证头或 Bearer 值。现场执行数为 0，此核对仅验证手册内容。
