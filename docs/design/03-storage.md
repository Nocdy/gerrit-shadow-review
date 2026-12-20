# 03　SQLite 存储与任务恢复

[返回目录](README.md)

本章描述独立 Python 评审平台的数据。业务系统继续使用原数据库。首期只有 `review-server` 可以访问评审库，Worker 通过任务接口领取快照、提交结果，不持有数据库文件或写权限。

## 保存什么

| 范围 | 数据 | 设计目的 |
|---|---|---|
| 仓库 | `review_project`、`review_rule` | 一个 Gerrit 实例与仓库对应一份配置，规则按组织、项目、模块分层版本化 |
| Change | `review_change` | 保存当前版本和人工接管标志。换 Patch Set 后接管继续有效 |
| Patch Set | `review_task` | 固定代码、基线和评审环境。重评复用任务，递增 `generation` |
| 评审轮次 | `review_step`、`review_finding` | 每次尝试分别记账，同轮同一问题只保存一份 |
| 外部操作 | `review_action` | 持久化拟执行的 Gerrit 操作和回执，支持超时核对 |
| 历史 | `review_event` | 追加状态变化、接管、人工结论、审核和配置变更，避免重评覆盖历史 |

默认 `file` 模式将 `review.db` 放在服务专属的持久目录，重启后可以恢复。开发验证可使用 `memory`，由服务保留一个连接，关闭时数据清空，禁用实际回写和合入。[SQLite 内存数据库说明](https://www.sqlite.org/inmemorydb.html)

## 首版建表定义

以下 SQL 可在独立空库中一次执行。时间字段统一为 UTC Unix 秒。配置、计划和结果按约定的 JSON Schema 在服务端校验，存入 TEXT。每次打开连接均在事务外开启并检查 [SQLite 外键约束](https://www.sqlite.org/foreignkeys.html#fk_enable)。数据库迁移由服务启动阶段单独完成，版本不匹配时停止派单。

```sql
PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;

CREATE TABLE review_project (
  id INTEGER PRIMARY KEY,
  gerrit_instance TEXT NOT NULL,
  repository TEXT NOT NULL,
  config_version TEXT NOT NULL,
  config_json TEXT NOT NULL,
  auto_merge INTEGER NOT NULL DEFAULT 0 CHECK (auto_merge IN (0,1)),
  UNIQUE (gerrit_instance, repository)
);

CREATE TABLE review_rule (
  scope_key TEXT NOT NULL,
  rule_id TEXT NOT NULL,
  version TEXT NOT NULL,
  definition_yaml TEXT NOT NULL,
  digest TEXT NOT NULL,
  author TEXT NOT NULL,
  approved_by TEXT,
  approved_at INTEGER,
  CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
  CHECK (approved_by IS NULL OR approved_by <> author),
  PRIMARY KEY (scope_key, rule_id, version)
);

CREATE TABLE review_change (
  project_id INTEGER NOT NULL REFERENCES review_project(id),
  change_no INTEGER NOT NULL CHECK (change_no > 0),
  current_patch_set INTEGER NOT NULL CHECK (current_patch_set > 0),
  current_sha TEXT NOT NULL,
  human_lock INTEGER NOT NULL DEFAULT 0 CHECK (human_lock IN (0,1)),
  control_version INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (project_id, change_no)
);

CREATE TABLE review_task (
  id INTEGER PRIMARY KEY,
  project_id INTEGER NOT NULL,
  change_no INTEGER NOT NULL,
  patch_set INTEGER NOT NULL CHECK (patch_set > 0),
  revision_sha TEXT NOT NULL,
  base_sha TEXT,
  target_branch TEXT NOT NULL,
  uploader_id INTEGER,
  requirement_no TEXT,
  build_branch TEXT,
  route TEXT NOT NULL DEFAULT 'STANDARD' CHECK (route IN ('STANDARD','EXEMPT')),
  status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN (
    'PENDING','PREPARING','REVIEWING','WAITING_MODEL','VERIFYING','RETRYING',
    'DECIDING','APPROVED','WAITING_CI','MERGING','MERGED','HOLD','HUMAN_REVIEW',
    'SUPERSEDED','CLOSED','SHADOW_DONE')),
  verdict TEXT CHECK (verdict IN ('PASS','HOLD','ESCALATE')),
  generation INTEGER NOT NULL DEFAULT 1 CHECK (generation > 0),
  config_version TEXT NOT NULL,
  rule_version TEXT NOT NULL,
  prompt_version TEXT NOT NULL,
  model_version TEXT NOT NULL,
  plan_json TEXT,
  lease_owner TEXT,
  lease_epoch INTEGER NOT NULL DEFAULT 0,
  lease_until INTEGER,
  retry_at INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  deadline_at INTEGER NOT NULL,
  CHECK (deadline_at >= created_at),
  CHECK ((lease_owner IS NULL) = (lease_until IS NULL)),
  CHECK (route <> 'EXEMPT' OR (uploader_id IS NOT NULL AND verdict IS NULL)),
  FOREIGN KEY (project_id, change_no) REFERENCES review_change(project_id, change_no),
  UNIQUE (project_id, change_no, patch_set)
);
CREATE INDEX task_due ON review_task(status, retry_at, lease_until, id);
CREATE INDEX task_expiry ON review_task(deadline_at, status);
CREATE INDEX task_version ON review_task(project_id, revision_sha);

CREATE TABLE review_step (
  task_id INTEGER NOT NULL REFERENCES review_task(id),
  generation INTEGER NOT NULL,
  step_key TEXT NOT NULL,
  attempt INTEGER NOT NULL CHECK (attempt > 0),
  required INTEGER NOT NULL CHECK (required IN (0,1)),
  input_hash TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN (
    'PENDING','RUNNING','SUCCEEDED','FAILED','INTERRUPTED','SKIPPED')),
  reserved_tokens INTEGER NOT NULL DEFAULT 0 CHECK (reserved_tokens >= 0),
  used_tokens INTEGER CHECK (used_tokens >= 0),
  started_at INTEGER,
  finished_at INTEGER,
  result_json TEXT,
  error_code TEXT,
  CHECK (status <> 'SUCCEEDED' OR (result_json IS NOT NULL AND finished_at IS NOT NULL)),
  PRIMARY KEY (task_id, generation, step_key, attempt)
);
CREATE UNIQUE INDEX step_complete ON review_step(task_id, generation, step_key)
  WHERE status = 'SUCCEEDED';

CREATE TABLE review_finding (
  task_id INTEGER NOT NULL REFERENCES review_task(id),
  generation INTEGER NOT NULL,
  fingerprint TEXT NOT NULL,
  rule_id TEXT NOT NULL,
  path TEXT NOT NULL,
  line INTEGER CHECK (line > 0),
  severity TEXT NOT NULL CHECK (severity IN ('P0','P1','P2','P3')),
  verification TEXT NOT NULL CHECK (verification IN ('CONFIRMED','UNCERTAIN','REFUTED')),
  evidence_json TEXT NOT NULL,
  PRIMARY KEY (task_id, generation, fingerprint)
);

CREATE TABLE review_action (
  id INTEGER PRIMARY KEY,
  task_id INTEGER NOT NULL REFERENCES review_task(id),
  generation INTEGER NOT NULL,
  control_version INTEGER NOT NULL,
  kind TEXT NOT NULL,
  effect_key TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'PLANNED' CHECK (status IN (
    'PLANNED','SENDING','UNKNOWN','CONFIRMED','CANCELLED','FAILED')),
  remote_ref TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  UNIQUE (task_id, kind, effect_key)
);
CREATE INDEX action_pending ON review_action(status, updated_at);

CREATE TABLE review_event (
  id INTEGER PRIMARY KEY,
  task_id INTEGER REFERENCES review_task(id),
  generation INTEGER,
  kind TEXT NOT NULL,
  actor TEXT NOT NULL,
  occurred_at INTEGER NOT NULL,
  dedupe_key TEXT UNIQUE,
  detail_json TEXT NOT NULL
);
CREATE INDEX event_history ON review_event(task_id, generation, id);
CREATE TRIGGER event_no_update BEFORE UPDATE ON review_event
  BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER event_no_delete BEFORE DELETE ON review_event
  BEGIN SELECT RAISE(ABORT, 'append only'); END;

PRAGMA user_version = 1;
COMMIT;
```

## 接单与接管

1. **确认版本。** 事件和补偿扫描共用入口。先读取 Gerrit 当前版本，以实例和仓库定位项目。项目、Change 编号和 Patch Set 编号共同唯一，碰到已有记录必须再比较完整 SHA。相同才是重复消息。若同一编号出现不同 SHA，冻结该变更、记异常事件并人工核对，不覆盖原记录。迟到事件不得回退版本。需求编号只用于查询和追溯，构建分支与合入目标分开保存。
2. **选择路径。** 唯一的免评审身份依据是当前 Patch Set 的 `uploader._account_id`。服务将其写入 `uploader_id` 并匹配账号白名单，不比较 Change 所有者或 Git 作者。缺失时回读，仍无法确定则不免评审且不自动合入。命中则记 `EXEMPT`，`verdict` 保持空值，按共同合入条件判断。标准任务的报告 `task_id` 使用主键的十进制字符串，服务校验其与任务上下文一致。
3. **处理新版本。** 在短事务内更新当前版本、递增 `control_version`，旧的未关闭任务转 `SUPERSEDED`，撤销旧租约、取消未发送动作、登记旧票核对事项并建立新任务。新任务重新识别上传者，绝不继承旧结论。已发送但未确认的动作仍需核对。
4. **人工接管。** 系统正式移交、授权人员接管或解除接管均更新 `review_change.human_lock`、递增 `control_version`，并以同一事务追加操作者、原因及旧值和新值。接管期间可继续分析，禁止自动投票及合入，即使新上传者在白名单中。授权释放只允许重新决策，不恢复旧票或直接发送积压动作。

## 领取、检查点与恢复

- **到期扫描。** 服务启动及运行期间独立扫描已过 `deadline_at` 的待办、执行和等待任务，覆盖 `WAITING_MODEL`、`RETRYING`、`WAITING_CI` 和未发出提交的 `APPROVED`。不依赖 Worker 领取过期任务。在同一事务中检查是否仍为当前版，撤销租约、取消未发送的放行动作、保存已有证据和原因。正式模式转 `HUMAN_REVIEW` 并置接管锁、递增控制版本，影子模式只记录拟移交并转 `SHADOW_DONE`。免评审任务仍不写 AI 结论。已在途或结果未知的提交先核对远端，绝不能按超时直接重发。
- **领取。** 服务以 [`BEGIN IMMEDIATE` 短事务](https://www.sqlite.org/lang_transaction.html) 领取到期、未过总时限、无有效租约的待执行任务。条件更新 `lease_owner` 和 `lease_until`，递增 `lease_epoch`，仅更新一行时成功。提交后再调用模型或构建环境。写冲突采用有界退避。等候配额时设置 `retry_at` 并归还租约。
- **隔离迟到结果。** 续期和回传均核对任务、评审轮次、持有者、租约序号、有效期、允许的状态及当前版本。条件更新影响零行时整笔回传作废。租约过期将未结束尝试标为 `INTERRUPTED`，下一次领取使用新序号，旧 Worker 无权覆盖新结果。
- **完成一步。** 一次事务写入通过校验的结果、问题及事件。模型返回的 `COMPLETED` 只有通过独立校验后才映射为 `SUCCEEDED`。按计划逐项核对必查步骤，缺行、跳过、缺报告或输入摘要不符都不能通过。重试增加 `attempt`，保留前次消耗，未返回实际用量时按预留量计费。断流片段不作为检查点。
- **发起重评。** 同版本明确重评或基线失效时，归档旧计划、结论、配置和版本摘要到事件，递增 `generation`，清空结论与租约，重建计划。输入摘要涵盖版本、基线、范围、规则、模型、提示词和工具版本。仅同轮且摘要相同的成功步骤可直接复用。
- **规则和反馈。** `scope_key` 采用组织、项目或模块的稳定标识。规则审批后冻结，修订发布新版本。任务记录实际生效集合的摘要，并在事件中保留可回查的版本清单。人工独立评审、分歧裁决和抽检用事件记录同版结论、身份、时间、问题指纹及证据。修正追加关联原事件的新记录，不覆盖历史。

## 回写与故障核对

决策与 `PLANNED` 动作在同一事务落库，影子期只存模拟事件。动作键按实际效果确定，提交按版本、投票按标签和目标值、评论按问题指纹去重。自动重试和同版重评不得换随机键。跨版本通过前次指纹和未解决评论线程判断是否续写，避免重复发布。确需撤票再授权时保留原回执，由新授权事件标识新的操作周期。

发送前核对当前版本、配置、接管状态、控制版本及所需合入条件，将动作条件更新为 `SENDING`，提交事务后调用 Gerrit。回执明确且核对匹配才记 `CONFIRMED`。本地事务无法涵盖远端执行，唯一键也无法保证远端只执行一次。

| 故障 | 恢复行为 |
|---|---|
| 记录意图后崩溃 | 未发送动作重新检查全部前置条件，失效则取消 |
| 发送后超时或进程退出 | 遗留 `SENDING` 转 `UNKNOWN`。按版本、账号、标签、评论标记或实际合入结果核对。无法证明未执行时禁止重发，交人工处理 |
| 旧任务已投票但未合入 | 仅核对并处理能确认属于平台的旧票。身份混用、归属不明或票已变化时转人工，禁止覆盖人工票 |
| 磁盘已满或写入失败 | 立即停发外部动作。恢复后先核对在途操作、Gerrit 当前版本和接管状态，再恢复任务 |

凭证、私钥、完整仓库和原始模型对话不入库。事件仅保存脱敏摘要及必要定位信息。触发器防止应用误改，文件访问由服务账号控制。使用 [SQLite 在线备份](https://www.sqlite.org/backup.html) 保存一致副本。恢复后先关闭自动合入，补齐备份之后的接管、投票和合入记录，无法还原的 Change 保持人工处理。
