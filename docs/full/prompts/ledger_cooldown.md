test_cooldown_persist 中仅将第一处 self.db.cooldown() 改为 self.db.cooldown(until)，第二处 db2.cooldown() 无参数读取，断言重启持久性不能删。用 addCleanup 关闭 Ledger 及清理测试专属临时目录（临时目录只能由 TemporaryDirectory 管理），不得清理项目其它目录。
