const vscode = require('vscode');
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
const { existsSync } = require('node:fs');
const { homedir } = require('node:os');
const path = require('node:path');
const run = promisify(execFile);
let busy = false, disposed = false, activeChild;

function findPython() {
  const configured = vscode.workspace.getConfiguration('codexScreenshot').get('pythonPath');
  if (configured) return configured;
  return [
    path.join(homedir(), '.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe'),
    path.join(homedir(), 'miniconda3/python.exe'),
  ].find(existsSync) || 'python';
}

async function capture(context, status) {
  if (busy || disposed) return;
  if (process.platform !== 'win32') {
    vscode.window.showErrorMessage('当前截图控件支持 Windows 本地桌面。');
    return;
  }
  const codex = vscode.extensions.getExtension('openai.chatgpt');
  if (!codex) {
    vscode.window.showErrorMessage('请先安装 OpenAI Codex 扩展。');
    return;
  }
  // A background extension host must never target another VS Code window.
  if (!vscode.window.state.focused) return;
  busy = true;
  status.text = '$(loading~spin)';
  try {
    await codex.activate();
    if (disposed || !vscode.window.state.focused) return;
    const directory = vscode.Uri.joinPath(context.globalStorageUri, 'captures');
    await vscode.workspace.fs.createDirectory(directory);
    if (disposed || !vscode.window.state.focused) return;
    async function bridge(args) {
      const task = run(findPython(), [
        path.join(context.extensionPath, 'native', 'bridge.py'),
        '--surface', 'vscode', '--owner-pid', String(process.pid), ...args,
      ], { windowsHide: true, timeout: 200000, maxBuffer: 1024*1024, encoding: 'utf8' });
      activeChild = task.child;
      const { stdout } = await task;
      return JSON.parse(stdout.replace(/^\uFEFF/, '').trim());
    }
    // A new draft has no session ID yet. Locate its live composer directly.
    // Opening the sidebar unconditionally can switch away from a chat editor.
    let target = await bridge(['--probe', '--wait', '1']);
    if (disposed || !vscode.window.state.focused || target.cancelled || target.busy) return;
    if (!target.ok && target.code === 'composer_missing') {
      await vscode.commands.executeCommand('chatgpt.openSidebar');
      if (disposed || !vscode.window.state.focused) return;
      target = await bridge(['--probe']);
    }
    if (disposed || !vscode.window.state.focused || target.cancelled || target.busy) return;
    if (!target.ok) throw new Error(target.error || '无法定位当前 Codex 输入框');
    const result = await bridge(['--target', String(target.target), '--snapshot', JSON.stringify(target), '--store', directory.fsPath]);
    if (disposed || result.cancelled || result.busy) return;
    if (!result.ok || !result.pasted) {
      const saved = result.imagePath ? `\n图片保存在：${result.imagePath}` : '';
      throw new Error((result.error || '图片未能加入输入框') + saved);
    }
  } catch (error) {
    if (!disposed) vscode.window.showErrorMessage(`Codex 截图：${error.message}`);
  } finally {
    activeChild = undefined;
    busy = false;
    if (!disposed) status.text = '$(screen-full)';
  }
}

function deactivate() {
  disposed = true;
  // The broker's kill-on-close job also reaps the selector and UIA worker.
  if (activeChild && !activeChild.killed) activeChild.kill();
}

function activate(context) {
  disposed = false;
  const status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 150);
  status.text = '$(screen-full)';
  status.name = 'Codex 截图';
  status.tooltip = '框选截图，加入此窗口的 Codex 输入框';
  status.command = 'codexScreenshot.capture';
  status.show();
  context.subscriptions.push(status, { dispose: deactivate },
    vscode.commands.registerCommand('codexScreenshot.capture', () => capture(context, status)));
}
module.exports = { activate, deactivate, findPython };
