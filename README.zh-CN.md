# AppDeck

**语言：** [Русский](README.md) | [English](README.en.md) | **简体中文**

一款使用 Python 编写的 Windows 实用工具，将已安装的应用程序汇集到一个列表中。勾选需要的程序并按 **启动** — 只会启动所选应用程序。**停止** 只关闭已勾选的正在运行的应用程序。

支持俄语、英语和中文界面，提供深色与浅色主题以及五种强调色。

## 截图

| 深色主题 | 浅色主题 |
| --- | --- |
| ![主窗口，深色主题](docs/screenshots/main-dark.png) | ![主窗口，浅色主题](docs/screenshots/main-light.png) |

![设置](docs/screenshots/settings.png)

![配置编辑器](docs/screenshots/profile-editor.png)

![托盘菜单](docs/screenshots/tray-menu.png)

## 功能

- **应用程序列表。** 自动扫描开始菜单、桌面和任务栏快捷方式、已安装程序注册表、Microsoft Store (UWP) 以及便携式文件夹。支持手动添加 `.exe`，并可从正在运行的进程和打开的窗口导入。
- **搜索和筛选。** 按名称、路径和进程搜索，支持 `is:running`、`is:favorite`、`is:hidden`、`is:system`。标签：全部、正在运行、收藏、系统、受保护、管理员、隐藏。
- **启动和停止。** 只启动已勾选的应用程序，已在运行的程序不会重复启动。停止只关闭已勾选的正在运行应用程序；未勾选的程序不受影响。
- **配置。** 预设的应用程序组合和关闭规则：不关闭任何程序、关闭所选程序、关闭所有其他程序，或关闭除所选外的所有程序。可从窗口第二行或托盘启动配置。
- **撤销和重做。** `Ctrl+Z` / `Ctrl+Y` 最多可撤销 50 次状态和勾选更改。
- **日志和摘要。** 底部面板显示找到和正在运行的应用程序、会话事件以及启动前的操作计划。
- **托盘和启动器。** 关闭到托盘、最小化启动、随 Windows 自动启动、全局 `Ctrl+Alt+Space` 热键。再次启动 AppDeck 会激活已运行的窗口。
- **进程保护。** AppDeck 自身和关键系统进程永远不会被关闭；系统工具和控制台默认受保护。可为单独行启用用户保护。`apps.json` 中的 `never_close_processes` 配置排除列表。
- **保存状态。** 选择、状态、配置、筛选、排序、列宽和对话框大小在两次启动之间保留。
- **性能。** 列表在第一帧之前从缓存预填充，搜索和进程快照在后台运行，设置采用延迟保存。

## 安装

正式版本发布在 [GitHub Releases](https://github.com/cyberpunknora/appdeck/releases)。下载安装程序 `AppDeck-Setup-<version>-win64.exe`（推荐）或便携式压缩包 `AppDeck-<version>-win64-portable.zip`：解压整个文件夹并运行 `AppDeck.exe`。

从源代码运行：

```powershell
git clone https://github.com/cyberpunknora/appdeck.git
Set-Location appdeck
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

要求：Windows 10/11，Python 3.14（3.13 也可），`requirements.txt` 中的包（`PySide6-Essentials`、`psutil`、`pywin32`）。

命令行参数：

| 参数 | 说明 |
| --- | --- |
| `--fresh` | 使用临时数据文件夹和默认设置，如同新用户；不会更改真实文件。 |
| `--profile` | 将启动和操作耗时输出到 `stderr`。 |
| `--elevated-close` | 管理员关闭辅助程序的服务模式。 |

## 用户数据

文件位于 `%APPDATA%\AppDeck`：

- `settings.json` — 设置、配置、选择和应用程序状态；
- `apps.json` — 手动条目、排除规则和 `never_close_processes`；
- `apps_cache.json` — 自动扫描缓存；
- `icons_cache/` — 应用程序图标缓存；
- `app.log` — 日志；
- `strings_override.tsv` — 用户自定义界面字符串。

首次启动时，应用文件夹（或旧版 `%APPDATA%\apps-opener`）中的文件会复制到 `%APPDATA%\AppDeck`；不会覆盖现有文件。

## 热键

| 按键 | 操作 |
| --- | --- |
| `Enter` | 启动当前行 |
| `Space` | 勾选或取消勾选当前行 |
| `Ctrl+A` | 勾选所有可见应用程序 |
| `Ctrl+F` | 聚焦搜索框 |
| `Esc` | 清除搜索或选择；关闭对话框 |
| `F2` | 重命名当前行 |
| `Delete` | 移除手动添加的应用程序 |
| `F5` | 刷新列表 |
| `Ctrl+Z` / `Ctrl+Y` | 撤销 / 重做更改 |
| `Ctrl+L` | 切换当前行的关闭保护 |
| `Ctrl+H` | 隐藏或显示应用程序 |
| `Ctrl+Shift+A` | 切换以管理员身份运行 |
| `F1` | 帮助 |
| `Ctrl+,` | 设置 |
| `Ctrl+Alt+Space` | 从任何应用程序显示或隐藏窗口 |

`Ctrl+Alt+Space` 注册为全局热键，可在设置中禁用。在对话框中 `Enter` 确认，`Esc` 关闭窗口。

## 安全

- 只关闭受管理列表中的应用程序；AppDeck 自身和 `PROTECTED_PROCESSES` 始终受保护。
- 控制台和系统工具（`cmd.exe`、`powershell.exe`、`pwsh.exe`、`windowsterminal.exe` 等）可见且可启动，但默认不会被关闭。
- 只有在“安全”选项卡中明确允许才能关闭它们；需要确认，并向日志和摘要写入警告。
- 相关进程按名称和文件夹匹配；同一个 `.exe` 使用不同参数时会成为同一组中的不同行。
- 配置遵守系统保护，但忽略每行的用户锁定。

## `apps.json`

```json
{
  "manual_apps": [
    {
      "name": "Portable tool",
      "target": "C:\\Tools\\portable.exe",
      "args": [],
      "processes": ["portable.exe"]
    }
  ],
  "never_close_processes": ["opencode.exe"],
  "exclude_name_patterns": [],
  "exclude_target_patterns": [],
  "exclude_aumid_patterns": []
}
```

- `manual_apps` — 手动添加的应用程序；始终保留在列表中。
- `processes` — 可选的进程名称细化。
- `never_close_processes` — 显示在列表中但默认受关闭保护的进程。
- `exclude_*_patterns` — 自动扫描的排除模式。

## 构建

图标和 exe 构建到 `dist\AppDeck`（`--onedir`）：

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\tools\build_exe.ps1
```

脚本会重新构建语言目录、通过 `tools/build_icon.py` 生成图标，然后使用 `AppDeck.spec` 运行 PyInstaller。完整发布产物（exe、Inno Setup 安装程序、便携式压缩包和 `SHA256SUMS.txt`，位于 `dist\release`）由 `.\tools\build_release.ps1 -Clean` 构建；生成安装程序需要 Inno Setup 6。发布产物和检查清单见 [docs/RELEASE.md](docs/RELEASE.md)。

## 开发和测试

```powershell
.\.venv\Scripts\python.exe -m py_compile main.py gui_qt.py discovery.py app_control.py
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

完整 `unittest discover` 较慢；针对小改动可运行所需模块和类，例如 `tests.test_strings`、`tests.test_storage`、`tests.test_launcher`、`tests.test_controller`、`tests.test_perf`。

项目结构：

- `main.py` — 入口点、DPI 感知、单实例；
- `gui_qt.py` — 不含业务逻辑的 Qt 界面；
- `ui/` — 主题、图标、控件；
- `controller.py` — 状态和场景；
- `app_control.py` — 启动、关闭、进程保护；
- `discovery.py` — 应用程序发现、缓存、`apps.json`；
- `storage.py` — 设置和配置；
- `i18n.py`、`locales/`、`docs/strings.tsv` — 本地化（ru/en/zh）；
- `paths.py`、`version.py` — 数据路径和元数据；
- `elevation.py`、`autostart.py`、`hotkey.py`、`shortcut.py`、`single_instance.py`、`window_activation.py` — 系统集成；
- `docs/` — 架构、UI、发布和 GitHub 指南；
- `tools/` — 构建语言文件、图标和 exe。

详情见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) 和 [docs/UI.md](docs/UI.md)。

## 许可证

基于 MIT 许可证发布（见 `LICENSE`）。
