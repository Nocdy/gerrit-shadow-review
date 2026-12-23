修复模拟 Gerrit 的单文件 diff 响应：路径 /files/{file}/diff 应当直接返回含顶级 content 的 DiffInfo，唯一块 b 为 [s.line]，不是文件名到对象的映射。测试 HTTPServer 关闭较慢，在 _srv 中给 serve_forever 加 poll_interval=0.02 的关键字参数。仅改这两处。
