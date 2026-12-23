# 模型接入、恢复与验证审计

## 提示词交付

在 gr-coord 的 /project 下执行下列命令。每项须可读、非空且不超过 1900 个 Unicode 字符。

```sh
python3 -c 'from pathlib import Path; names=("model_key","cli_key","analysis","verify","test_gateway"); counts={n:len((Path("docs/full/prompts")/(n+".md")).read_text()) for n in names}; print(counts); assert all(0<v<1900 for v in counts.values())'
```

实际字符数见下方命令输出。五份原件保存在 docs/full/prompts。运行时行为另以本地模型生成的实现和测试核验。

{'model_key': 1394, 'cli_key': 872, 'analysis': 1775, 'verify': 1470, 'test_gateway': 1142}

## 首轮独立静态复核

在 gr-dev 的 /project 执行 `cat -n shadow_review/model.py shadow_review/__main__.py`、`sed -n '434,565p' shadow_review/model.py` 和 `sha256sum shadow_review/model.py shadow_review/__main__.py`。模型文件摘要为 `78135eedf22e04902b0eb94999646e9b3cf13780dd7a9caf67f00113c04b6f01`，CLI 摘要为 `4dbf7e48c277443c6a7d7106301a116d493aac7bd0de56a2317a03af34ff29e0`。

- model.py 第 136、293 行重复定义函数，旧定义覆盖角色参数。第 95–105 行按主机字符串猜测回环。第 128–133 行在重新序列化的字符串中检查凭证。第 560 行将报告字段校验异常直接暴露给调用者。
- __main__.py 第 154、162 行分开按路径检查和打开文件。第 264–266、350–352 行跨任务领取两次打开密钥。第 183 行允许空格和 tab。第 99–111 行忽略 Gerrit 地址解析异常。
- 在 gr-coord 的 docs/full/prompts/model_fix.md 与 cli_fix.md 交付定向修复提示词，实测长度分别为 999 和 824 个字符。本轮仅核对静态源码，运行结果待代码修复后另行记录。

## 第二轮独立静态复核

在 gr-dev /project 执行 `cat -n shadow_review/analysis.py shadow_review/model.py`、`sha256sum shadow_review/analysis.py shadow_review/model.py` 和 `grep -n -E 'def (_scan_conflict_markers|_scan_sql_delete_all|_validate_tech_review|decide)' shadow_review/policy.py`。所审 analysis.py 摘要为 `1d19feb84ade5b3551b467b998cfb5bdf1c5087ee12bd9fe28bf6dbeeb686277`，model.py 为 `bb5cc261c989512ba337f32271d39a1d5ae704170c23bce3ad88084285b5ae96`。

- analysis.py 第 275 行把布尔值 False 作为 replay，model.py 第 423–426 行会按文件描述符 0 打开。analysis.py 第 219、222、225、231 行引用未定义的 _fallback。
- analysis.py 第 249–253、320–323 行检查点仅保存 True，恢复后未决发现会从最终决策消失。第 295–307 行忽略无效发现后仍允许标成功。第 244–251 行未创建独立复核单元，第 265 行预留忽略原始文本，第 217 行只在循环前检查总次数与截止时间。
- model.py 第 168、474 行已使用带角色的系统提示，第 148–165 行按解码后字符串检查报告。第 98、475–500、512–539、593–596 行仍有 URL 边界、请求体凭证和异常链问题。
- 修复指示见 docs/full/prompts/analysis_rebuild.md 与 model_boundary.md，分别实测 1653 与 927 个字符。本轮未执行产品或测试。

## 重建版分析模块复核

gr-dev 的 /project 中执行 `cat -n shadow_review/analysis.py`、`sed -n '295,392p' shadow_review/analysis.py` 与 `sha256sum shadow_review/analysis.py`。被审版本为 `b3d5592fd573174ec55857d9a3ffa4b5e4cde766d4b88e48777e756287c9a978`。

- 第 386、512 行两个 model.review 调用均把 URL 和快照颠倒。第 108、119 行统一按 main 扣尝试；第 116–117 行扣费时未检查扣费后的总量。
- 第 436–444 行的完成标志和不可恢复的散列、第 557 行的独立复核标志、第 633–655 行的空恢复逻辑，使重启丢失发现。发现校验在第 416、539 行用了全量快照。
- 两个顺序修复提示词为 docs/full/prompts/analysis_fix.md 和 analysis_resume_fix.md。用 Python 3 读取文件并计字符，实测分别为 1105 与 1317。仅静态复核，未运行修正版。

## 恢复补丁落地后的接口复核

在 gr-dev 的 /project 中执行 `sha256sum shadow_review/analysis.py shadow_review/model.py`，并读取两个函数体、两条模型循环及 fallback。analysis.py 为 `5422a425222831ac1ddbbd915cf1515f9f5569fe74afc01a2b476d430bc448aa`，model.py 为 `bb5cc261c989512ba337f32271d39a1d5ae704170c23bce3ad88084285b5ae96`。

- 两处模型调用已按实际接口用关键字传入快照、URL 与角色。第 213 行调用 policy._validate_tech_review 时缺少快照。第 549、681 行读取不存在的 e.reason，GatewayError 只有 kind 和 retry_after。没有发现的普通 Java 文件只进主评审。
- 用 `grep -nE '_store_unit_result\(|_restore_unit_findings\(' shadow_review/analysis.py` 检查新增帮助函数的调用点，只有第 261、281 行两条定义。实际写入和恢复仍走旧路径。成功标记可以在缺少发现记录时单独被采信，导致重启后结论错误。
- 修复提示词为 docs/full/prompts/analysis_guard.md（715 字符）与 docs/full/prompts/analysis_restore_wire.md（1004 字符）。本轮文件清单下尚无 tests/test_gateway.py，仅做静态审计。

## 指定版本终审及运维交接

在 gr-dev /project 执行 `sha256sum shadow_review/analysis.py shadow_review/model.py`，并读取相关条件和 CLI 参数。所审摘要为 `ac3cb982cf0554e10cb3794567fb776b3dc128d7dcc6200d995c175915118bd9` 和 `5ee69a35fb570a598026bf066d7092b772c91e6f5be5291f3042eb1394ef1860`。analysis.py 已实际接入存储与恢复，仍有损坏记录跳过校验、虚假的本地规则被接收、已完成独立复核被跳过时丢失分歧、成功落库失败后仍继续调度等情况。model.py 请求前检查的敏感值集合使用方向错误。对应定向修复提示词为 docs/full/prompts/analysis_final.md 与 model_final.md。

在 gr-coord /project 以 `wc -l -c docs/full/MODEL.md` 和 `head -1 docs/full/MODEL.md` 核对交付，实际为 51 行、5264 字节，标题为“模型网关接入与排错”。本轮没有执行应用或测试。
