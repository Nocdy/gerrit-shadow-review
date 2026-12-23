仅修复附带 shadow_review/__main__.py 的 run 参数、凭证读取及目标校验，保留 run/human/compare 和盲评 JSON 契约。

1. _read_api_key_file 先 stat(path) 后 open(path) 存在竞争且会阻塞。用 os.open 一次，以只读、不跟随最终符号链接、非阻塞标志打开；在同一文件描述符 fstat 验证普通文件并限长，再从同一描述符读最多 4099 字节，所有出口关闭。最多 4096 字节密钥加一个可选 LF 或 CRLF。移除单个行尾后严格限制字符 33..126，空格、tab、空值、额外换行等拒绝。避免原始路径/异常出现在错误输出。
2. _validate_run_args 只读文件进行验证、_cmd_run 在 claim 后又打开了一次。把密钥在数据库 claim 及 source 请求前恰好获取并验证一次，有效值直接传给 model.review，不再次打开。--api-key 显式空串、空白、非 ASCII 或过长必须同样在 claim 前用固定错误退出；不可回退。未设置 flag 传 None，交给网关解析环境。保留 replay 互斥、免评无模型请求、CLI 帮助可发现两个选项但无任何密钥示例。argparse 的参数解析错误不得回显原始未知参数，统一固定错误。
3. _validate_model_url 原先在 gerrit_url 存在时才尝试 .port 且 except:pass 放行。模型 URL 的 original 空白、控制字符、反斜杠、无主机、无效/零端口、userinfo（包括空字符串）、query/fragment、错误路径始终拒绝，Gerrit 地址比较解析失败也拒绝；维持同主机有效端口和 /changes/ 拒绝规则。保留老测试错误类别，返回稳定字符串；不要向日志/数据库输出原地址或密钥。
