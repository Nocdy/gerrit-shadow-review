本轮只写 tests/test_model_policy.py。通过标准库 unittest 测已交付的 shadow_review.model.review 与 policy.decide，读取规范确认参数。构造小型内存快照与临时回放 JSON；HTTP 用本机回环临时端口或模拟传输。测试不得访问外网、依赖真实模型或修改产品文件。

分别断言回放完全不发请求；本地模型请求使用给定模型名；合法、非法 JSON、截断与异常 HTTP 响应能区分。针对 CONFLICT_MARKER 建立真阳性及反例：固定新增行、精确引文、规则严重度相符才能确认；错行、旧行、未知规则或上下文不足都不能证成 HOLD/PASS。分开断言技术 verdict 和 ci_ok：完整无问题报告可得技术 PASS，只有 SHA 与基线同时匹配、CI 成功且 required_passed 为真时 ci_ok 才为真。HOLD 与不完整并存时保留已确认发现；严禁把技术 PASS 推断为实际合入。对照 OpenSpec 检查不完整报告、漏报真实标记和无效 CI。运行 python -m unittest discover -s tests -p test_model_policy.py -v，报告实际用例数与退出码；失败就保留能复现的用例并说明产品差异。
