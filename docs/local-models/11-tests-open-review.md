只写 tests/test_open_review.py。依据 openspec/changes/expand-shadow-analysis 和现有公开接口，用标准库 unittest、合成输入与临时库验证增量行为。测试输入独立于实现。不改产品或既有测试，无需外网。

固定 .sql 新增行，混合大小写 DELETE FROM、水平空白、分号前空白、简单表名均应正确识别 SQL_DELETE_ALL/P1。分别构造带 WHERE、引号/点号表名、尾随注释、缺少分号、非 ASCII 空白、.SQL 后缀、仅出现在旧行的反例；断言不会确认此规则。覆盖模型漏报、错误引文以及与 CONFLICT_MARKER 同时出现的情形，按规范观察已确认发现及剩余范围。

对 .java、.sql 两种后缀各用一条 TECH_REVIEW，核对精确路径、新侧行号、原文、非空白 explanation 与 suggestion。有效案例仅 ESCALATE；缺字段、空白字段或错行不得成为确认结论。另设确定性 HOLD 与候选并存，断言 HOLD 优先、候选与建议仍可追溯。用公开 CLI 与临时回放验证锁定前不可见、锁后同版保留人工复核信息。旧回放仍兼容。运行 python -m unittest discover -s tests -p test_open_review.py -v，再跑完整 discover；回报命令、实际用例计数、退出码及未通过场景。
