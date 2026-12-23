仅对当前 shadow_review/model.py 做定向修复。保留现有 review 的四个位置参数/角色接口与回放兼容。旧重复定义已被改名为无人引用的 _legacy_system_prompt，删除这个副本，保留实际调用的 _build_system_prompt(review_role)。

1. 当前 live 尽管对外抛 GatewayError，仍然在 except 中 raise，HTTPError、重复字段等敏感原异常仍在 __context__。引入一个小的 live 边界，将实际工作交给内部函数；捕获后仅提取 kind/retry_after，在所有 except 结束后才用这两个安全字段构造并抛全新 GatewayError。不把 exc、req、原文、URL、响应等挂到最终异常；不能只用 from None。连接中断/IncompleteRead 等归 temporary，其他编码、构造或协议错误 invalid。确保显式 GatewayError 的分类不被覆盖。
2. _validate_model_url 98 行 truthiness 漏空 userinfo，校验 username/password is not None；拒 host 包含 % 的区域标识以及非 ASCII 控制/空白，不应默许空端口。_parse_retry_after 的数字仅接收 HTTP 规范 ASCII 数字；日期处理维持现有向上取整。JSON 解析严格拒绝非有限常量，重复字段仍拒绝。
3. 在 req 构造前，凭证与 model_name/原始 snap 用户数据（含未转义字符串及键）有重合即固定 invalid，任何敏感内容不进入模型请求体；不只检查序列化文本。保留当前针对解码后的报告进行逐字符串检查。限制深度异常分类为 invalid。live 只接受非空字符串 model_name。replay 若不是路径字符串/PathLike 则 ValueError，特别排除 bool/int 防止意外把 fd 0 当回放文件。保持仅一次 POST、无跳转/无代理/验证 TLS、凭证先后顺序及空键失败规则。
