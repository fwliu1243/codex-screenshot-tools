const vscode = require('vscode');
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
const { existsSync } = require('node:fs');
const { homedir } = require('node:os');
const path = require('node:path');
const run = promisify(execFile);
let busy = false;

function findPython() {
  const configured = vscode.workspace.getConfiguration('codexScreenshot').get('pythonPath');
  if (configured) return configured;
  return [
    path.join(homedir(), '.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe'),
    path.join(homedir(), 'miniconda3/python.exe'),
  ].find(existsSync) || 'python';
}

async function capture(context, status) {
  if (busy) return;
  if (process.platform !== 'win32') {
    vscode.window.showErrorMessage('当前截图控件支持 Windows 本地桌面。');
    return;
  }
  const codex = vscode.extensions.getExtension('openai.chatgpt');
  if (!codex) {
    vscode.window.showErrorMessage('请先安装 OpenAI Codex 扩展。');
    return;
  }
  busy = true;
  status.text = '$(loading~spin) 框选截图';
  try {
    await codex.activate();
    // Keep the existing chat; opening the sidebar never creates a new chat.
    await vscode.commands.executeCommand('chatgpt.openSidebar');
    const native = path.join(context.extensionPath, 'native');
    const { stdout } = await run(findPython(), [path.join(native, 'selector.py')], {
      windowsHide: true, timeout: 180000, maxBuffer: 48*1024*1024, encoding: 'utf8',
    });
    const result = JSON.parse(stdout.trim());
    if (result.cancelled) return;
    if (result.error) throw new Error(result.error);
    const prefix = 'data:image/png;base64,';
    if (typeof result.dataUrl !== 'string' || !result.dataUrl.startsWith(prefix)) throw new Error('截图工具没有返回图片');
    const bytes = Buffer.from(result.dataUrl.slice(prefix.length), 'base64');
    if (!bytes.subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10]))) throw new Error('图片格式无效');
    const directory = vscode.Uri.joinPath(context.globalStorageUri, 'captures');
    await vscode.workspace.fs.createDirectory(directory);
    const uri = vscode.Uri.joinPath(directory, `screenshot-${Date.now()}.png`);
    await vscode.workspace.fs.writeFile(uri, bytes);
    // Paste a real image into a uniquely identified composer. The helper never
    // presses Enter or changes existing prompt text. Fall back to Codex's
    // contributed file command if accessibility is unavailable.
    let pasted = false;
    if (Number.isSafeInteger(result.targetWindow) && result.targetWindow > 0) {
      try {
        const { stdout: pasteOutput } = await run('powershell.exe', [
          '-NoProfile','-STA','-ExecutionPolicy','Bypass','-File',path.join(native,'paste.ps1'),
          '-TargetWindow', String(result.targetWindow), '-ImagePath', uri.fsPath,
        ], { windowsHide: true, timeout: 20000, encoding: 'utf8' });
        pasted = JSON.parse(pasteOutput.trim()).ok === true;
      } catch { /* the file command below remains available */ }
    }
    if (!pasted) {
      await vscode.commands.executeCommand('chatgpt.addFileToThread', uri);
      vscode.window.setStatusBarMessage('截图已作为图片文件加入 Codex 输入框', 4000);
    } else {
      vscode.window.setStatusBarMessage('截图已粘贴到 Codex 输入框', 4000);
    }
  } catch (error) {
    vscode.window.showErrorMessage(`Codex 截图失败：${error.message}`);
  } finally {
    busy = false;
    status.text = '$(screen-full) 截图 → Codex';
  }
}

function activate(context) {
  const status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 150);
  status.text = '$(screen-full) 截图 → Codex';
  status.tooltip = '框选截图，直接加入当前 Codex 输入框';
  status.command = 'codexScreenshot.capture';
  status.show();
  context.subscriptions.push(status, vscode.commands.registerCommand('codexScreenshot.capture', () => capture(context, status)));
}
module.exports = { activate, findPython };
