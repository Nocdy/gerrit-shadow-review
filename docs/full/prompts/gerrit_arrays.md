仅对 bae5915b9683 的 shadow_review/gerrit.py 做局部编辑，逐条落实。不要重写其他函数或更改现有正确的 uploader、基线和 self_account_id。

1. 第439–445行的 a_text/b_text 检查和计数必须整体替换：diff content 中 a 和 b 都是“字符串数组”，缺项或 null 是空数组；不存在字符串形式。用数组元素个数，不用字符个数。[{"ab":["ctx"]},{"a":["old","old2"],"b":["new"]}] 应计 changed_lines=3，映射第2行 "new"，complete=true。即便某文件无新行也统计删除行，但该文件 parsed 为空或 diff 标为 binary/truncated/skip，则整体 complete=false。Ready 缺 base_sha 绝不能 complete=true。GET 文件清单路径以 /files/（末尾一个斜杠）结尾。
2. 第332–335行把 accepted simple atoms 限为配置标签下对应的精确 =2 或 =+2（AI-Review 为 =1/=+1）；=MAX 只在当前 label_info.values 的所有键都可完整解析为有符号整数且最大恰等于配置分数时允许。仍要 expression 与唯一 failing_atoms 的字符串精确相同，不允许复合条件。
3. 第372–381行只在 actions 对象里根本没有 submit 键时才应用 can_submit_attested。若存在 submit 项但 enabled 省略、类型错或 false，can_submit=false。第284–288行 unresolved_comment_count 缺失/类型错/负数均 blocked，不再比较不合法值和零。labels 或详细 all 结构损坏标 blocked，不能 continue 后变成「无否决」。第24行 SHA 用 fullmatch；135/262/357行 ID 比较前先排除 bool。
