## Why

内网试点需要先回答两个问题：同一补丁能否得到可复核的技术意见，人工独立判断与规则结论是否一致。通过单机只读流程验证这两点，避免在验证期改变 Gerrit 状态。

## What Changes

新增命令行流程，读取一个已知 Change 或合成快照，按当前上传账号分流，将模型候选与补丁证据核对，在本地 SQLite 留存技术结果、CI 核验结果及独立人工意见。仅实现一个可机械验证的试点规则。

## Capabilities

### New Capabilities

- `shadow-review` 涵盖单个补丁的采集、评审、恢复及人工对照。

### Modified Capabilities

无。

## Impact

新增 Python 标准库程序、离线用例和操作说明。运行需要可写的 SQLite 目录。外部交互限于操作员指定的只读 Gerrit 服务及内网模型网关。现有设计文档继续描述长期平台。
