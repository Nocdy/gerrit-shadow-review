# Gerrit 只读 REST 样例与修复要求

输入为实例 `http://gerrit.local` 和 Change 42。下列三个请求均为 GET，无请求体。每个 JSON 响应的正文以四个 ASCII 字符 `)]}'` 加换行（LF）开头。样例仅列出此前缀之后的 JSON。

**1. 读取当前补丁**　`/changes/42/detail?o=CURRENT_REVISION&o=CURRENT_COMMIT`

```json
{"_number":42,"project":"demo","branch":"main","owner":{"_account_id":7},"current_revision":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","revisions":{"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa":{"_number":3,"uploader":{"_account_id":19},"commit":{"parents":[{"commit":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}]}}}}
```

以 `current_revision` 为键选择版本。该版本的 `_number` 为补丁编号，`uploader._account_id` 为上传者。上传者缺失或非法时保留未知，忽略 owner。本例基线取当前版本的 `commit.parents[0].commit` 字符串；仅接受单父提交。直接从 revision 读取 `_account_id` 或从顶层读 `current_commit` 都会取错字段。

**2. 列出该版文件**　`/changes/42/revisions/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/files/`

```json
{"/COMMIT_MSG":{},"src/Foo.java":{"lines_inserted":3,"lines_deleted":2}}
```

跳过虚拟文件。后续请求沿用完整 SHA；文件名作为一个 URL 路径段编码，包括其中的斜杠。

**3. 读取文件差异**　`/changes/42/revisions/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/files/src%2FFoo.java/diff`

```json
{"content":[{"ab":["class Foo {"]},{"a":["  old();","  old2();"],"b":["  first();","  second();"]},{"ab":["}"]},{"b":["// end"]}]}
```

新版从第 1 行计数。`ab` 为共同原文数组，仅推进新版行号；`a` 为旧侧原文数组，不推进新版；`b` 为新增原文数组，逐行记录并推进。替换块可同时含 `a` 与 `b`，必须处理其中的 `b`。空侧可缺失、为 null 或为空数组；非空数组必须逐项为字符串。保留行首空格及空字符串行。

**预期归一化快照**

```json
{"instance":"http://gerrit.local","project":"demo","change":42,"patch_set":3,"revision_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","base_sha":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","branch":"main","uploader_id":19,"lines":{"src/Foo.java":{"2":"  first();","3":"  second();","5":"// end"}}}
```

**本地模型修复指令**　只重写 `shadow_review/source.py`，保留 `load_fixture(path)` 与 `load_gerrit(base_url,change)`。以上述 wire JSON 和预期快照为输入输出对照，同时遵守 02-source.md 的校验、读取上限、超时及禁止重定向约束。fixture 已是归一化快照。遇到版本不明、二进制、截断或无法解析的 diff 应报错，不能视作无新增行。不要改测试或其他文件。
