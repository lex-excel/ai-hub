// Confere as traduções: lista os textos passados a tr() sem tradução e as traduções que sobraram
// (o texto em PT mudou ou saiu do código). Uso: npm run i18n:check [-- en|es|fr|ru]
// Não falha o build: um texto sem tradução simplesmente aparece em PT.
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { RU } from '../shared/locales/ru';

const ROOT = join(import.meta.dirname, '..');
const DIRS = ['client/src', 'shared', 'server', 'scripts'];
const DICTS: Record<string, Readonly<Record<string, string>>> = { ru: RU };

/** Primeiro argumento literal de cada tr('...') do código (sem os testes). */
export function collectKeys(root = ROOT): Map<string, string[]> {
  const keys = new Map<string, string[]>();
  const re = /\btr\(\s*(['"`])((?:\\.|(?!\1)[^\\])*)\1/g;
  const walk = (dir: string) => {
    for (const name of readdirSync(dir)) {
      const p = join(dir, name);
      if (statSync(p).isDirectory()) {
        if (name !== 'node_modules' && name !== 'dist' && name !== 'locales') walk(p);
      } else if (p.endsWith('.ts') && !p.endsWith('.test.ts') && name !== 'i18n-check.ts') {
        const src = readFileSync(p, 'utf8');
        for (const m of src.matchAll(re)) {
          const key = unescapeJs(m[2]);
          const line = src.slice(0, m.index).split('\n').length;
          keys.set(key, [...(keys.get(key) ?? []), `${relative(root, p)}:${line}`]);
        }
      }
    }
  };
  for (const d of DIRS) walk(join(root, d));
  return keys;
}

function unescapeJs(s: string): string {
  return s.replace(/\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)/g, (_, e: string) => {
    if (e === 'n') return '\n';
    if (e === 't') return '\t';
    if (e.startsWith('u{')) return String.fromCodePoint(parseInt(e.slice(2, -1), 16));
    if (e[0] === 'u' && e.length === 5) return String.fromCharCode(parseInt(e.slice(1), 16));
    if (e[0] === 'x' && e.length === 3) return String.fromCharCode(parseInt(e.slice(1), 16));
    return e;
  });
}

/**
 * Ключи, которые приходят в tr() не литералом, а из таблицы или переменной:
 * подписи KINDS (gathering.ts), MATCH_WHAT и PLACES (social.ts), тексты
 * WINDOWS_COMMANDS (activity.ts). collectKeys() их не видит, поэтому без этого
 * списка проверка считала бы их лишними и подталкивала удалить рабочие строки.
 * Список проверен вручную в T-0192; ключ из него, пропавший из кода, здесь не
 * заметить — такие правки смотрим глазами.
 */
export const DYNAMIC_KEYS: ReadonlySet<string> = new Set([
  'Vendo TV', 'Jogando videogame', 'Duelo no fliperama', 'Jogando pingue-pongue',
  'Papo na copa', 'Conversando', 'Jokenpô', 'Se arrumando no espelho',
  'no jokenpô', 'no pingue-pongue', 'no videogame', 'no fliperama', 'na aposta',
  'Consultando um serviço', 'Iniciando um processo',
]);

if (import.meta.url === `file://${process.argv[1]}` || process.argv[1]?.endsWith('i18n-check.ts')) {
  const only = process.argv[2];
  // Строки, которые уже написаны по-русски, переводить не нужно: tr() вернёт их как есть.
  const CYRILLIC = /[А-Яа-яЁё]/;
  const keys = collectKeys();
  for (const [lang, dict] of Object.entries(DICTS)) {
    if (only && only !== lang) continue;
    const wanted = [...keys.keys()].filter((k) => !CYRILLIC.test(k));
    const missing = wanted.filter((k) => !(k in dict));
    const stale = Object.keys(dict).filter((k) => !keys.has(k) && !DYNAMIC_KEYS.has(k));
    console.log(`${lang}: ${wanted.length - missing.length}/${wanted.length} textos traduzidos`);
    for (const k of missing) console.log(`  sem tradução: ${JSON.stringify(k)}  (${keys.get(k)![0]})`);
    for (const k of stale) console.log(`  sobrando:     ${JSON.stringify(k)}`);
  }
}
