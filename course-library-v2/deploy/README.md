# 部署配置

在自己的电脑上试用，请先按[应用说明](../README.md)启动仅监听回环地址的服务。多人部署还需要独立的[账号网关](../docs/EMAIL_ACCOUNTS.md)、HTTPS、进程隔离和反向代理。

## 目录与环境变量

| 配置 | 用途 |
| --- | --- |
| `CLASSROOM_DATA_DIR` | 指定独立的数据目录，保存用户文件、批注、索引和数据库。 |
| `CLASSROOM_ALLOWED_HOSTS` | 配置允许访问的主机名，多项用逗号分隔。 |
| `CLASSROOM_TAILSCALE_LOGIN` | 仅在受信任的身份代理后使用。代理需要覆盖外部请求传入的身份头。 |
| `CLASSROOM_SPARK_HOST` | 需要 SSH 转发时，指定本机 SSH 配置中的主机别名。 |
| `BOOK_SYSTEM_HOME` | `start.sh` 使用的安装目录，示例值为 `/srv/knotera/web`。 |

配置项按需设置。参考[环境变量模板](../../.env.example)，只在本地保存密钥。日志、Supervisor socket、数据库及备份均应留在版本控制之外。

## Supervisor 示例

[进程配置模板](supervisord.conf.example)仅包含阅读服务。先安装应用依赖和 Supervisor，再把模板复制到安装目录下的 `deploy-runtime/supervisord.conf`。根据实际安装目录替换模板中的绝对路径，单独设置 `BOOK_SYSTEM_HOME` 不会更改这些路径。

模板调用的 `serve.py` 会监听所有网络接口。使用前通过主机或容器网络限制访问，确保外部请求只能经过可信代理。仅供本机使用时，请选用[回环地址启动命令](../README.md#使用自己的资料)。

上线前使用独立测试资料检查访问隔离、持久化与备份恢复。通过临时目录试用的两个演示脚本会重建数据目录，请勿将其用于生产数据。
