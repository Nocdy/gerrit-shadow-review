# 0.3.0 验收记录

**123 项 Python 测试通过。** [完整输出](evidence/final-suite.txt) 中包含原有 86 项和 37 项新增测试。全部使用合成数据、本机回环或模拟站点。额外执行了两个本地模型的真实推理。

## 请求次数对照

相同补丁、最多 10 次请求、每次由桩固定等待 100 ms 后返回合规的空报告。该试验隔离请求开销，不代表实际模型端速度。三个 Java 样例未开启额外路径风险拦截。详情见[测量输出](evidence/batch-cost.txt)。

| 合成补丁 | standard 次数、结论 | slow 次数、结论 | 本次耗时对照 |
|---|---|---|---|
| 3 个普通 Java 小文件 | 6，PASS | 2，PASS | 640 → 224 ms |
| 6 个普通 Java 小文件 | 10，预算不足转人工 | 4，PASS | 1060 → 425 ms |
| Controller 中出现权限与数据库关键词 | 5，PASS | 2，PASS | 516 → 211 ms |
| 可确定的整表删除 | 3，HOLD | 0，HOLD | 315 → 少于 1 ms |

六文件样例按每组三个文件分成两组。两轮必须覆盖每组所有文件，第三方网关若漏回一个编号，该组不能通过。组内覆盖声明和证据片段可校验，无法证明模型读懂了每一行。测试通过不等于放行生产变更。

## 真实本机推理

[逐次结果](evidence/models-final.txt) 记录 Qwen4 35B-A3B 和 Gemma4 26B 各两轮，每轮包括两笔相同样例。走 slow 档、SSE、384 输出 token 上限、显式测试 key、180 秒请求等待与 400 秒任务预算。经受限推理中继访问本机 Ollama，模型服务不接收真实内网密钥。

- 三个文件各增加一条简单常量声明。两模型合计 4 笔，均调用两次并判 PASS。
- Java 源码第 20 行将 String 赋为 null，第 21 行直接求长度。合计 4 笔，均在第 21 行报告 NULL，裁决 ESCALATE。模型估计的严重度保留供人工核实。
- 早期试验中，Qwen4 曾引用上一行的赋值作为下一行的证据。校验拒绝了该结果。后续明确要求证据来自目标行、提供实际文件编号并固定生成温度。未放松校验。

这是两种输入重复运行，不能估计真实漏检率、准确率或高峰吞吐。鉴权、限流与写入测试在独立模拟服务执行。参阅[网关边界](transport-qa.md)与[严重度、恢复及风险检查](evidence-qa.md)。

## 如何复核

在完整包根目录用 Python 3.12 运行以下命令。OpenSpec 校验需要已备好的命令，Python 测试不依赖外部运行库。

```sh
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s tests -p 'test_slow_path.py' -v
OPENSPEC_TELEMETRY=0 openspec validate --all --strict --no-interactive
```

基线为 4d5d38f。OpenCode 2.5.1 在断网容器中使用本地模型生成代码及测试，Codex GPT 负责设计、提示、独立审查和验证。最终 14 个变更文件、35 步有效生成输入可查[请求清单](requests/manifest.json)，其中 Qwen4 34 步，Gemma4 1 步。历史未采用的草稿与密钥不在交付清单中。

现场仍需由内网团队对照真实网关、DeepSeek V4 Flash、站点 ACL、CI 和自己修改的鉴权版本。未向真实 Gerrit 写入。关闭流式时仍可单独使用批量双审。已有服务是单进程串行处理，跨批次或跨仓语义、实际首字节等待及大面积排队必须现场测量。
