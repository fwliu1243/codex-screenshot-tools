# Codex 截图按钮（Windows）

给 Codex 桌面端和 VS Code 中的 Codex 加上截图入口，复用同一套本地框选工具。

## 桌面端

双击 **启动Codex截图.vbs**。打开并聚焦 Codex 桌面窗口时，会在窗口右下区域出现一个与 DSH 风格接近的细线截图图标；切到其他软件时自动隐藏。

点击截图图标、拖动框选、松开后在选区旁点“确定”，截图就会通过剪贴板粘贴进当前 Codex 输入框。`Enter` 确定、`Esc` 取消。右键浮动按钮可以退出。窗口移动通过 Windows WinEvent 事件同步，保留低频恢复检查；移动时不依靠定时轮询。

这是独立的浮动控件，不会修改 Codex 安装文件。暂不随 Windows 开机自动启动。

## VS Code

从本仓库生成的 VSIX 安装扩展：

```sh
code --install-extension dist/codex-screenshot-tools-0.1.1.vsix
```

安装后，Codex 面板标题栏会多一个截图图标，VS Code 右下状态栏也有“截图 → Codex”。命令面板中也可运行“Codex: 截图并加入当前输入框”。如果当前 VS Code 窗口未显示新按钮，执行“Developer: Reload Window”。

截图优先作为图片粘贴到输入框；如果 Windows 可访问性接口无法唯一识别输入框，则调用 Codex 的 `chatgpt.addFileToThread` 命令，将截图作为图片文件加入草稿。

## 共同交互

- 框选过程中没有确认按钮；松开后才在选区旁显示“取消／确定”。
- 靠近屏幕底部时，工具栏会自动翻到上方。
- 支持多显示器、负坐标与 DPI 感知。
- 确定只会加入当前草稿，不会按发送或清除已有文字。
- 未能唯一定位输入框时，不会把图片粘贴到其他编辑器；桌面版会显示提示，VS Code 版会尝试文件附件。

## 环境和兼容范围

- Windows 10/11 本地桌面。
- Python + Pillow + Tkinter。优先使用 DSH 自带 Python，其次使用 Miniconda；VS Code 设置 `codexScreenshot.pythonPath` 可指定自己的 Python。
- VS Code 需要安装 `openai.chatgpt`（Codex）。
- 当前输入框名称按本机 Codex 桌面 `26.1201.5006` 与 VS Code 扩展 `26.51201.41126` 适配；插件升级或使用其他界面语言后，输入框名称变化可能导致自动粘贴不可用。
- 桌面端浮动按钮依靠 Codex 窗口进程识别，适配 Windows Store 的 `OpenAI.Codex` 安装。
- 输入框名称只接受明确的 Codex 名称。捕获窗口有约 170 秒的自动关闭保护。

## 图片保存和剪贴板

桌面版截图保存在 `%LOCALAPPDATA%\CodexScreenshot\captures`；VS Code 版保存在扩展自己的 global storage 的 `captures` 目录，供附件读取。图片会保留，便于草稿继续使用，请按需清理。成功粘贴时会把截图放进系统剪贴板，替换原剪贴板内容。所有捕获和保存都在本机进行；发送图片到模型由 Codex 的正常发送流程决定。

## 开发

```sh
npm run check
npm test
npx @vscode/vsce package --no-dependencies --skip-license --out dist/codex-screenshot-tools-0.1.1.vsix
```

`native/selector.py` 是框选工具；`native/paste.ps1` 校验窗口、唯一定位输入框并粘贴；`native/desktop.py` 是浮动控件；`vscode/extension.cjs` 提供 VS Code 按钮和截图命令。未修改 OpenAI 产品的程序文件，也未向 marketplace 发布。
