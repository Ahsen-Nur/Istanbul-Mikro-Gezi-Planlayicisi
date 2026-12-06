import { execFile, spawn, spawnSync } from 'node:child_process'
import { promisify } from 'node:util'
import { resolve } from 'node:path'

const execFileAsync = promisify(execFile)
const port = 5174
const vite = spawn(process.execPath, [
  'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', String(port), '--strictPort', '--bypass-lock',
], { stdio: 'inherit', windowsHide: true })

async function waitForServer() {
  const deadline = Date.now() + 30_000
  while (Date.now() < deadline) {
    try {
      await fetch(`http://127.0.0.1:${port}/`, { signal: AbortSignal.timeout(1_000) })
      return
    } catch {
      await new Promise((resolvePromise) => setTimeout(resolvePromise, 100))
    }
  }
  throw new Error('Vite test sunucusu zamanında başlamadı.')
}

async function stopVite() {
  if (!vite.pid) return
  if (process.platform === 'win32') {
    // Terminate the direct child first. In restricted Windows environments
    // taskkill may be denied even for a process owned by the test runner.
    vite.kill()
    await new Promise((resolvePromise) => {
      if (vite.exitCode !== null) {
        resolvePromise()
        return
      }
      vite.once('exit', resolvePromise)
      setTimeout(resolvePromise, 2_000)
    })
    if (vite.exitCode !== null) return
    // Vite may create child Node processes on Windows. Killing only the
    // direct child leaves those processes alive and can make the test runner
    // appear to hang after Playwright has already finished.
    await execFileAsync('taskkill', ['/PID', String(vite.pid), '/T', '/F']).catch(() => undefined)
  } else {
    vite.kill('SIGTERM')
  }
}

try {
  await waitForServer()
  const result = spawnSync(process.execPath, [
    resolve('node_modules/@playwright/test/cli.js'), 'test', ...process.argv.slice(2),
  ], { stdio: 'inherit' })
  process.exitCode = result.status ?? 1
} finally {
  await stopVite()
}
