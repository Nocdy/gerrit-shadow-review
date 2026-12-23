最小修复，do_POST 使用未赋值 action 导致 UnboundLocalError。把在 body = self._read_body() 之前的 if _is_blind(job) and action == "explain" 三行完整挪到 action = body.get("action") 之后。严格仅两处编辑。
