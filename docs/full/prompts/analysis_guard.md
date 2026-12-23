仅修改当前 analysis.py 的 assess 两个模型调用和 _validate_finding 的必要行。
- 两处 except model.GatewayError 中的所有 e.reason 都换成 e.kind；rate、temporary 原样 raise 以保留 retry_after；auth、invalid 走 fallback。
- policy._validate_tech_review(f, scoped_snap) 需要两个参数。两条模型循环调用 _validate_finding(mf, scoped_snap) 而非 snap。技术问题必须匹配单元的原始行；模型提交本地规则只在 _run_local_checks(scoped_snap) 中存在相同 rule_id/path/line/quote/severity 时有效，虚假本地规则整单元转人工。report 必须显式含 findings 列表，不能默默视缺失为空。
- 每个正常 STANDARD 文件必须实际经过 main 及 independent。初始化 needs_independent 为所有 units 的 path，不仅由 findings 触发；独立角色只获得本文件原始行，完成后方可 PASS。all_units_complete 必须同时核对每文件的 independent 单元。健康 Foo.java 期望两次 HTTP 调用、角色依次 main / independent，第二次失败绝不能 PASS。_check_snap_valid 严格只接受不以零开头的 ASCII 正整数字符串作为行号。
