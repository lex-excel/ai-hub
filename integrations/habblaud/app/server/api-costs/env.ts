// Ключи API для карточек балансов (united): читаются из .env рабочего хаба, только три нужных имени.
// Значения никогда не логируются и не попадают в снимок офиса — наружу уходят только суммы балансов.
import { readFile } from 'node:fs/promises';

/** Ключи API-провайдеров, чьи балансы показывает офис. */
export interface ApiKeys {
  deepseek?: string;
  openai?: string;
  /** Admin-ключ OpenAI (sk-admin-…): только он читает расход организации. Необязателен. */
  openaiAdmin?: string;
  zai?: string;
}

const NAMES: Record<keyof ApiKeys, string> = {
  deepseek: 'DEEPSEEK_API_KEY',
  openai: 'OPENAI_API_KEY',
  openaiAdmin: 'OPENAI_ADMIN_KEY',
  zai: 'ZAI_API_KEY',
};

/** Значение из строки KEY=VALUE: кавычки снимаются, пустое значение = ключа нет. */
function valueOf(line: string): string | undefined {
  const raw = line.slice(line.indexOf('=') + 1).trim();
  const unquoted = raw.replace(/^(['"])(.*)\1$/, '$2').trim();
  return unquoted || undefined;
}

/** Разбор .env в память: только три известных ключа, комментарии и прочее игнорируются. */
export function parseApiKeys(text: string): ApiKeys {
  const keys: ApiKeys = {};
  for (const raw of text.split(/\r?\n/)) {
    // В .env иногда пишут `export KEY=...` — как в обычном shell-файле.
    const line = raw.trim().replace(/^export\s+/, '');
    if (!line || line.startsWith('#')) continue;
    const equals = line.indexOf('=');
    if (equals < 0) continue;
    const fieldName = line.slice(0, equals).trim();
    for (const [name, field] of Object.entries(NAMES) as Array<[keyof ApiKeys, string]>) {
      if (fieldName !== field) continue;
      const value = valueOf(line);
      if (value) keys[name] = value;
    }
  }
  return keys;
}

/** Читает ключи по пути .env; отсутствующий файл или ошибка чтения = ключей нет. */
export async function readApiKeys(path: string | undefined): Promise<ApiKeys> {
  if (!path) return {};
  try {
    return parseApiKeys(await readFile(path, 'utf8'));
  } catch {
    return {};
  }
}
