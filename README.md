# Codex 截图按钮 · Windows

[下载 v0.2.1](https://github.com/fwliu1243/codex-screenshot-tools/releases/tag/v0.2.1) · [版本记录](CHANGELOG.md) · [MIT 许可证](LICENSE)

为 Codex 桌面端和 VS Code 提供框选截图入口。拖动选择区域，确认后图片直接加入当前输入框，保留已有文字；消息由用户自行发送。

这是独立的社区工具，未与 OpenAI 关联。

## 功能

- **桌面端入口**：截图图标位于输入框下方的权限按钮（例如 Full access）旁，随窗口移动，在其他应用处于前台时隐藏。
- **VS Code 入口**：Codex 面板标题栏、状态栏和命令面板均可启动截图，新对话无需先发送消息。
- **就近确认**：完成框选后，选区旁显示“取消／确定”；支持 `Enter` 确定和 `Esc` 取消。
- **多屏支持**：支持多显示器、负坐标与 DPI 缩放。
- **操作隔离**：绑定发起截图的窗口，桌面端与 VS Code 分别管理；与 [DSH 截图控件](https://github.com/fwliu1243/dsh-composer-screenshot) 共用捕获互斥锁。
- **进程回收**：捕获超时、宿主退出或扩展释放时回收辅助进程，桌面连接器保持单实例。

## 运行环境

- Windows 10 / 11 本地桌面。
- Python 3.10 或更新版本，包含 Tkinter，并已安装 Pillow。
- VS Code 入口需要安装官方 `openai.chatgpt` 扩展。

使用现有 Python 时，可先检查依赖：

```powershell
python -m pip install Pillow
python -c "import PIL, tkinter; print('依赖就绪')"
```

工具优先查找 DSH 内置 Python 和 `%USERPROFILE%\miniconda3`。VS Code 还会尝试 PATH 中的 `python`，也可通过设置 `codexScreenshot.pythonPath` 指定解释器。桌面快捷启动器识别前两种默认路径；其他 Python 安装方式请使用下文的直接启动命令。

## 安装 VS Code 扩展

1. 从 [GitHub Releases](https://github.com/fwliu1243/codex-screenshot-tools/releases/tag/v0.2.1) 下载 `codex-screenshot-tools-0.2.1.vsix`。
2. 在 VS Code 运行“Extensions: Install from VSIX...”，选择该文件；或在下载目录执行：

```powershell
code --install-extension .\codex-screenshot-tools-0.2.1.vsix --force
```

3. 已运行旧版扩展时，执行“Developer: Reload Window”。打开 Codex 面板，点击标题栏截图图标，或运行“Codex: 截图并加入当前输入框”。

状态栏也提供同一操作。只有未找到可见输入框时，扩展才尝试打开 Codex 侧栏。

## 安装桌面工具

从同一发行页下载 `codex-screenshot-tools-0.2.1-windows.zip`，解压到长期保留的目录。使用默认 Python 路径时，在解压目录执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install-desktop.ps1
```

安装后立即启动连接器，并为当前用户添加登录启动项。双击 `启动Codex截图.vbs` 也可手动启动。打开 Codex 桌面端的聊天输入框，即可看到权限按钮旁的截图图标。

其他 Python 安装方式可直接启动：

```powershell
pythonw .\native\desktop.py
```

此方式不会添加登录启动项。右键截图图标可退出连接器。移除默认安装的登录启动项：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install-desktop.ps1 -Uninstall
```

连接器使用 Windows 可访问性接口定位输入框，不修改 Codex 安装文件。窗口移动通过原生窗口事件同步；定位结果会缓存，避免持续遍历聊天记录。Codex 关闭后连接器可等待其重新打开；离开 Codex 15 秒后回收可访问性检测子进程。

## 使用说明与限制

- 点击截图图标，拖动框选，松开鼠标后点击选区旁的“确定”。再次拖动可重新选择区域。
- 截图加入当前草稿后不会自动发送，也不会弹出成功通知。
- 切换窗口、关闭原窗口或检测到输入框更换时，自动插入会停止；已生成的截图保留在本机。
- 多个客户端同时发起截图时，只接受一个捕获操作。
- VS Code 中点击到出现截图界面可能有约半秒等待，实际耗时取决于辅助进程启动及设备性能。
- 本版验证环境为 Codex 桌面端 `26.1201.5006`、VS Code `1.149.0`、Codex 扩展 `26.51201.41126`。上游界面变化后，控件定位可能需要适配。
- “完成 Windows 设置以继续”属于官方 Codex 扩展的环境配置提示；本工具不会代替该配置或更改其权限设置。

## 本地数据

截图保存在本机，需按需自行清理：

| 客户端 | 截图目录 |
| --- | --- |
| Codex 桌面端 | `%LOCALAPPDATA%\CodexScreenshot\captures` |
| VS Code | 扩展 global storage 下的 `captures` 目录，常见路径为 `%APPDATA%\Code\User\globalStorage\fwliu1243.codex-screenshot-tools\captures` |

插入图片时会替换系统剪贴板内容。工具不自行上传截图或发送聊天消息；用户发送后，由 Codex 按其自身流程处理附件。

桌面诊断日志位于 `%LOCALAPPDATA%\CodexScreenshot\desktop.log`，最多保留两份各 128 KiB 的日志，不记录聊天正文或截图内容。发行包不包含截图、聊天记录、个人配置或本地测试资料。

## 开发

```powershell
npm run check
npm test
npx @vscode/vsce package --no-dependencies --out dist/codex-screenshot-tools-0.2.1.vsix
```

测试覆盖新对话、侧栏未显示、多输入框、焦点切换、并发、取消、无效输出、超时、释放，以及 Windows 强制终止后的子进程回收。原生选择器另有选区和工具栏边界检查。升级 Codex 后仍需复查实际加图兼容性。

## 许可证

[MIT](LICENSE) © 2026 fwliu1243。
