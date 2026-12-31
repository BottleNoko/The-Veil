# 帷幕 · BottleNoko 改版

原作出自 [Nobook1121/The-Veil](https://github.com/Nobook1121/The-Veil)，Copyright 2026 NobookStudio。BottleNoko 改版与维护，OpenAI Codex 协作开发。保留仓库根目录的 [Apache 2.0 许可证](../../LICENSE)和[第三方许可说明](../../THIRD-PARTY-LICENSES.md)。

本目录保存独立维护的杭州版增量源码。2026 年 12 月 31 日这一版调整了大厅、回房加载、聊天长消息、主持人剧本导入审核、战桌迷雾与棋子显示。房间权限和底图裁剪仍由服务端控制。主程序与杭州运行环境的历史版本不同，因此在此目录单独构建，根目录的常规构建不包含这批增量。

## 复现构建

需要与 `files.json` 中 `before` 匹配的旧版程序副本，其中包含未经压缩的前端模块。增量源码无法单独启动。只需旧程序的 `backend/trpg_server`、`dist/public` 和所涉及的插件程序，不需要在线环境、密钥、房间、剧本或玩家存档。

在仓库根目录安装锁定的开发依赖后执行构建。构建器使用 esbuild 0.28.1，输出路径必须尚不存在。

```sh
npm ci
node editions/hangzhou/build.cjs /path/to/baseline /path/to/new-output
```

`public` 存放未压缩的界面源码，`lobby` 为大厅资源。构建器按 `bundles.json` 组合模块，逐个校验 51 个程序文件的 SHA-256，校验全部通过才写出目录。它不会连接远程服务或改写基线。请保留原来的旧指纹文件，让已打开的页面仍可使用。

`tests` 为随改版更新的测试。可将输出文件和这些测试按相对路径叠加到具备原有测试依赖的隔离副本中，再在副本根目录运行对应的 pytest 用例。请使用合成账号和测试数据。
