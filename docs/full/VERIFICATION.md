# 同一补丁的构建验证

## 先接已有 CI

推荐从 `verify_type=ci` 开始。无需在开发虚拟机内安装 Docker。仅授权 CI 发布器写入证据目录，评审进程只读。不要把源码目录、补丁中的 JSON 或模型输出当作可信目录。文件名固定为

```text
<Change编号>-<Patch Set编号>-<完整补丁SHA>-<目标分支HEAD的完整SHA>.json
```

例如对 Change 42 的第 1 版，文件名是 `42-1-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.json`。这两个散列来自 Gerrit。目标分支 HEAD 与补丁父提交是两个独立字段。合并前基线推进，旧报告即不能为新任务授权。

[示例证据](ci.example.json) 中的 `completed_at=0` 故意已过期。实际发布器必须填写可信运行的结束时间，单位为 Unix 秒。先在同一文件系统写好临时文件，再原子重命名。大小限制 1 MiB。禁止符号链接和管道。

| 字段 | 约束 |
|---|---|
| project / revision_sha / base_sha | 与配置仓库和本次版本完全一致 |
| profile | 匹配运维固定的 verify_profile |
| status | PENDING、RUNNING 为等待，成功必须为 SUCCESS |
| completed_at | 不能来自未来，成功时间须在 evidence_ttl_seconds 内 |
| checks | 必须含 required_checks 所有名称，每项 SUCCESS，run 为正整数，failed 和 skipped 均为整数 0 |

可信 CI 需要验证实际将要合并的候选版本和基线。报告只证明配置中的检查项。开发者可编辑的报告、错误的基线、跳过测试、机器忙和模型判断通过都不能代替 CI。没有可信报告时先调通对接，保持自动审批关闭。

## 在隔离虚拟机或 Docker 上编译

`verify_type=vm` 和 `docker` 是面向已有受信执行服务的 HTTP 客户端。服务向完整的 `executor_url` 发送 POST，认证使用独立的 `REVIEW_EXECUTOR_TOKEN`，请求携带 `Idempotency-Key`。执行服务需对相同请求去重，返回与 CI 文件相同的证据结构。典型请求如下。

```json
{
  "project": "demo",
  "revision_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "base_sha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "profile": "default",
  "type": "vm"
}
```

执行器按仓库白名单和固定 profile 选择只读代码源、镜像、依赖缓存和批准的命令。拒绝未知仓库或 SHA。任务工作目录一次一用，限制时间、内存、进程数、磁盘和出口。编译脚本来自待审代码，必须视为不可信。不得挂载服务端 Docker Socket、个人目录、Gerrit 写凭据、模型密钥或生产网络。报告由执行器控制面生成，避免由构建脚本自行签发。阻断失败后不得换另一验证源继续放行。

本包没有你们内网构建平台的服务端、镜像或站点凭据。若暂时没有这样的执行服务，继续从现有 CI 导出报告。直接运行本项目自测不会编译任何实际业务仓库。

## 故障演练

1. 清空测试目录中本次证据，普通绿评应进入等待。再放入同一版合格报告，观察模型计数和状态。
2. 分别注入上一版 SHA、旧基线、跳过一个测试、未来时间、非整数计数和缺少必检项，逐次使用独立试验任务。所有情况都不得投票或提交。
3. 让执行器在同一输入先返回 RUNNING 再返回 SUCCESS，核对请求键稳定。切换基线或 profile 后请求键必须改变。
4. 验证模型网关、执行器和 Gerrit 分别使用各自的凭据。一次跳转不得把认证头带到另一个站点。
