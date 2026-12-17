# 账号与数据隔离

本地书架示例和五页样书均可独立使用。只有部署多用户服务时才需要配置账号网关。

[网关](../accounts/gateway.py)处理注册、邮箱验证、登录、密码重置和会话。账号数据由 [State](../accounts/state.py) 管理。每个账号使用独立的工作目录和后端进程，由[账号服务](../accounts/provision.py)管理。浏览器端按账号分隔本地状态，退出后再进入其他账号时不会复用上一个账号的书架。

## 部署前核对

- 为邮件和模型服务配置单独的凭据。凭据、会话、用户目录、邮件日志和备份均应留在仓库之外。
- 为网关配置 HTTPS 和可信反向代理。仅允许网关连接内部进程。检查会话过期、登录限流和账号切换。
- [隐私政策](../accounts/privacy.html)和[服务条款](../accounts/terms.html)是模板。按实际情况填写运营主体、处理地域、联系方式、日志和备份保留期限。
- 在隔离环境验证邮件、停服、删除账号及失败恢复。使用临时账号检查删除后已有会话和文件的处理结果。

`tools/beta_accounts.py` 和 `tools/email_accounts.py` 是针对已有 Caddy、系统用户与服务单元的迁移工具，示例账号为 `owner` 和 `friend`。它们会更改主机配置，不能直接用来初始化空白服务器。

## 离线测试

从 `course-library-v2` 目录运行。测试使用临时存储和模拟邮件传输。

```sh
.venv/bin/python -m pytest -q tests/test_accounts.py tests/test_account_session.py tests/test_beta_gateway.py tests/test_beta_isolation.py
```
