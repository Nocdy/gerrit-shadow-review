只改 Wire.post 一个判断。当前误将反馈也置于 auto_merge+server_guard 限制下。仅对 is_submit 或 body 是 dict 且含 'labels' 键时才要求 auto_merge 和 server_guard 均 is True。仅评论或 reviewers 指派只要求已有的 live、文件库与 writeback 保护。保留所有路径、版本和字段验证。
