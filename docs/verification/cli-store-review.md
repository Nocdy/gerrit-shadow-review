# CLI 与持久化契约复核

> 这是开发阶段的审查快照。请以[最终验收及证据](final.md)为准。文中的临时路径指当时的隔离容器。

本轮于 gsr-dev 的 /project 使用 `nl -ba` 逐行读取三个模块，并核对 run-shadow-review/design.md。版本摘要由 `sha256sum shadow_review/__main__.py shadow_review/store.py shadow_review/model.py` 取得，依次为 320a996e2cdd886ed166700fbc8227ddefb5c74e80c294b16769d26dc261d99f、2335ac2579b7e7e9f2d6fd791bb717aaa84f34508cb058d4092f0c89ffb0049d、da6a51bfbb31a5a07c9b09c896164f73196930829b66c9f0b9b86e79ac4e1856。本轮仅静态检查，未执行 CLI 或模型调用。

| 优先级 | 场景 | 发现及修复验收点 |
|---|---|---|
| P1 | 待处理任务重启，同 Change 的旧版迟到 | store.py 63–103 仅查本补丁号，pending 返回不运行；CLI 随即打印 done。同补丁不同 SHA 在 done 后会尝试重复插入。要求待处理任务能继续，过期任务不能取代最新版，冲突输入不能改动原记录。 |
| P1 | 模型失败且补丁已有确定性阻断 | __main__.py 100–114 绕过策略，固定写 ESCALATE 和空 findings。应保留已确认的 HOLD 及模型检查缺口。 |
| P1 | Gerrit、模型端点重合，或互斥参数同时出现 | CLI 独立接收各参数，没有拒绝指向 Gerrit 的模型 POST，也会静默优先使用 fixture、replay。矛盾参数应在联网与建库前失败。 |
| P1 | 两个操作员同时写人工意见，旧任务在新版后完成 | store.py 127–159、178–204 将读取和无条件更新拆开。要求首次人工结论不可改写，迟到终态不能覆盖新状态；试点不需要多调度者租约。 |
| P2 | 核对豁免与模型来源 | __main__.py 30–38 普通相等比较单独不能排除布尔值或浮点数，须由输入边界保证账号为正整数。两处普通终态写 NORMAL，与 STANDARD 不同。store.py 216–220 未将保存的 model_source、model_name 带入 compare。 |
| 静态已改 | 首轮的重定向、异常结束、超限及结构问题 | model.py 已使用自定义禁止重定向打开器、双路径限长、finish_reason=stop、共享结构校验和重复键检查。真实行为需在执行验收时确认。 |
