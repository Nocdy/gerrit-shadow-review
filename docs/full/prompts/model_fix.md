仅修复附带 shadow_review/model.py。替换以下有缺陷的实现，保留 review 参数及 replay 原有契约。

1. 第 293 行旧版无参数 _build_system_prompt 覆盖第 136 行新版。删除旧定义或提取单个共用实现，全文件只能有一个 _build_system_prompt，能接受 None 或五种角色，默认及各角色都含原规则和禁止执行指令；保持 max_tokens。
2. _is_loopback 不得用字符串前后缀猜 IP。只允许精确 localhost 或标准库 ipaddress.ip_address 对完整主机成功解析且 is_loopback 为真，拒绝 zone id。无需 DNS。提前拒绝含空白、控制符、反斜杠的原始 URL；urlsplit、hostname、port 的异常统一变成固定 invalid，拒空主机、0/非法端口、空 userinfo 也要拒。浏览器语义不作为解释。校验显式金钥类型为 str 再校验长度/ASCII，异常为 auth；review_role 非 str 或未注册须 invalid。
3. _contains_credential 深度遍历已解码 dict 的键和值、list、str，直接在原字符串查找，不能先 json.dumps 导致引号或反斜杠被转义。失败绝不带原始片段。发送前同样避免凭证已经存在于模型名或提供给模型的用户片段时被发往 body。
4. live 尾部 _validate_report 可能向外漏出带模型字段的 ValueError。live 内将 URL、请求构造、HTTP/JSON/编码/深度/报告校验错误归类成既有四类 GatewayError。已有 GatewayError 要保留 kind/retry_after；HTTPError 先单独分类并关闭；连接断开、读取中断和超时为 temporary。隔离原始异常上下文，最终抛出的固定错误在 except 外产生，防止异常链出现原始 URL、正文或字段。其他 live 解析异常统一 invalid。严格 JSON 拒非有限常量。不要放宽大小、工具调用、URL、重定向或单请求限制。有效 Retry-After 秒数与带时区 HTTP 日期保留，非法为 0，禁止将大于 300 秒的有效值缩短。
