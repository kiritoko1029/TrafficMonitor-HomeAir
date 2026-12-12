# HomeAir · 米家环境监测

把米家传感器的温度、二氧化碳、湿度和 PM2.5 显示在 Windows 任务栏上。这是为 [TrafficMonitor 1.86 x64](https://github.com/zhongyang219/TrafficMonitor/releases/tag/V1.86) 开发的非官方插件，不需要安装 Python 或 Home Assistant。

**[下载安装包](https://github.com/kiritoko1029/TrafficMonitor-HomeAir/releases/latest/download/HomeAir-Setup.exe)** · [手动安装 ZIP](https://github.com/kiritoko1029/TrafficMonitor-HomeAir/releases/latest/download/HomeAir-Portable-x64.zip) · [版本与 SHA-256 校验](https://github.com/kiritoko1029/TrafficMonitor-HomeAir/releases/latest)

> 任务栏示例（模拟数据）：`温度 24.6℃`　`CO₂ 682ppm`　`湿度 51%`　`PM2.5 12μg/m³`

## 快速上手

1. **安装**：如果 TrafficMonitor 位于 `C:\Program Files\TrafficMonitor`，运行 `HomeAir-Setup.exe`，核对路径并确认 Windows 管理员提示。安装器未签名。其他路径请下载 ZIP，把 `HomeAir.dll` 和 `HomeAir.exe` 一起放进 `TrafficMonitor.exe` 同级的 `plugins` 目录。
2. **连接米家**：用普通用户打开 `HomeAir.exe`，选择与手机米家 App 一致的地区，点「获取登录码」。用米家 App 扫码，核对手机提示后自行确认登录。
3. **选择来源**：每个指标可选一台设备，也可停用。点「保存并读取」，在设置窗口核对数值。
4. **显示到任务栏**：从托盘完全退出并重启 TrafficMonitor。右键任务栏上的 TrafficMonitor 数值 →「显示设置」，勾选需要的米家项目。双击一个米家读数可重新打开设置。

完整步骤、故障排查、退出登录和卸载见[使用说明](./使用说明.txt)。升级前请先退出 TrafficMonitor 和设置窗口，备份旧的两个 HomeAir 文件。安装器遇到同名但不同内容的文件会停止，不会覆盖它们。

## 读数与适用范围

- 每 30、60、120 或 300 秒批量查询一次米家云，默认 60 秒。查询间隔不等于设备采样间隔。
- `--` 表示未选择、未获取到有效数据或数据已过期。云端提供上报时间时，超过 30 分钟显示 `*`，超过 6 小时不再显示值。悬停可查看上报状态。
- 依赖设备实际提供的可读 MIoT 属性。部分蓝牙设备需要网关，海外地区和共享设备的兼容性可能不同。只显示设备上报的 CO₂，不根据其他指标推算，不能用作安全报警。

## 登录与隐私

本项目使用社区库 [mijiaAPI](https://github.com/Do1e/mijia-api/tree/v5.0.0) 扫码建立米家会话，**不是小米官方的只读授权**。会话可能具备控制权限；采集程序限定为查询家庭、设备和属性，不调用控制接口。若不接受此权限范围，请不要扫码。

登录和读取请求发往小米账号及米家云；匹配型号或规格标识时访问 `miot-spec.org`。`%LOCALAPPDATA%\TrafficMonitor\HomeAir` 下的 `profile.bin` 使用当前 Windows 用户的 DPAPI 加密，`readings.txt` 包含最近的明文读数。退出登录会删除这两个文件；如需撤销云端登录，请在小米账号管理登录设备。**提交问题时不要附上登录码、配置文件或会话信息。**

## 从源码构建

环境：Windows x64，PowerShell 7，Visual Studio 2022（含 MSVC x64、Windows SDK），.NET Framework 4.8，带 Tk 的 Python 3.14 x64。项目包含经 SHA-256 校验的 TrafficMonitor V1.86 接口头文件。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\build.ps1 -Python (Resolve-Path .\.venv\Scripts\python.exe).Path
```

`build.ps1` 编译原生 DLL 和独立采集程序，再调用 `package.ps1` 构建安装器和 ZIP，并比对两种包内文件与编译产物的哈希。输出位于 `dist`。使用以下命令计算下载文件的校验值，与同版 Release 的 `SHA256SUMS.txt` 比较：

```powershell
Get-FileHash .\HomeAir-Setup.exe -Algorithm SHA256
```

## 组件与许可

- `HomeAir.cpp` 是原生显示插件，使用 [TrafficMonitor V1.86 接口](https://github.com/zhongyang219/TrafficMonitor/blob/V1.86/include/PluginInterface.h)，见 [TrafficMonitor 许可](./TrafficMonitor-LICENSE.txt)。安装包不含 TrafficMonitor 主程序。
- `HomeAir.py`、`sensors.py` 是独立的设置和采集程序，按 [GPL-3.0-or-later](./GPL.txt) 提供。访问凭据不传入显示 DLL。依赖版本见 [requirements.txt](./requirements.txt)，[mijiaAPI 5.0.0 源码](https://pypi.org/project/mijiaAPI/5.0.0/#files) 可在 PyPI 获取。
- `Install.cs` 是 Windows 安装器。各第三方组件保留[各自许可](./licenses)。
