import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdir, rename, rm, writeFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const defaultDir = fileURLToPath(new URL('../../data/api-runs/', import.meta.url));
const providers = new Set(['deepseek', 'openai', 'zai']);

/** Report a local API job without recording prompts, output, environment or credentials. */
export async function withOfficeApiRun({ provider, project, model, dir = defaultDir }, work) {
  if (!providers.has(provider) || !/^[\p{L}\p{N}_-][\p{L}\p{N}_. ()-]{0,79}$/u.test(project)
    || (model !== undefined && !/^[a-z0-9][-a-z0-9_.]{0,63}$/i.test(model))) {
    throw new TypeError('Недопустимый провайдер, имя папки проекта или модель');
  }
  const path = join(dir, randomUUID() + '.json');
  const temp = path + '.tmp';
  const startedAt = Date.now();
  let reported = false;
  let pending = Promise.resolve();
  function publish(phase) {
    pending = pending.then(async () => {
      try {
        await mkdir(dirname(path), { recursive: true });
        await writeFile(temp, JSON.stringify({ provider, project, model, startedAt, at: Date.now(), phase }));
        await rename(temp, path);
        reported = false;
      } catch {
        if (!reported) console.error('Agents: не удалось обновить статус API-запуска.');
        reported = true;
        await rm(temp, { force: true }).catch(() => {});
      }
    });
    return pending;
  }
  await publish('running');
  const heartbeat = setInterval(() => void publish('running'), 15_000).unref();
  let phase = 'error';
  try {
    const result = await work();
    phase = 'done';
    return result;
  } finally {
    clearInterval(heartbeat);
    await publish(phase);
  }
}

async function main() {
  const args = process.argv.slice(2);
  const separator = args.indexOf('--');
  if ((separator !== 2 && separator !== 3) || !args[separator + 1]) {
    console.error('node office-api-run.mjs <deepseek|openai|zai> <проект> [модель] -- <команда> [аргументы]');
    process.exitCode = 2;
    return;
  }
  const [provider, project, model] = args.slice(0, separator);
  const [command, ...commandArgs] = args.slice(separator + 1);
  try {
    await withOfficeApiRun({ provider, project, model }, () => new Promise((resolveRun, rejectRun) => {
      const child = spawn(command, commandArgs, { stdio: 'inherit' });
      child.once('error', rejectRun);
      child.once('exit', (code) => {
        if (code === 0) resolveRun();
        else rejectRun(Object.assign(new Error('API-задача завершилась с ошибкой'), { exitCode: code ?? 1 }));
      });
    }));
  } catch (error) {
    console.error(error.message);
    process.exitCode = error.exitCode ?? 1;
  }
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) await main();
