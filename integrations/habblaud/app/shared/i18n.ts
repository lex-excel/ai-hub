// Интерфейс офиса работает только по-русски. Исходные строки пока остаются
// португальскими ключами, а словарь RU переводит их при каждом вызове tr().
// Серверные сообщения следуют тому же правилу — это исключает смешение языков.
import { DICTIONARIES } from './locales/all';

// Сохраняем полный тип для формата сетевых данных и старых сохранений;
// интерфейс при этом всегда отображается на русском.
export type Locale = 'pt-BR' | 'en' | 'es' | 'fr' | 'ru';

/** Единственный язык интерфейса. */
export const LOCALES: { id: Locale; name: string }[] = [{ id: 'ru', name: 'Русский' }];

/** Ключ сохранён для совместимости с уже открытыми вкладками. */
export const LOCALE_STORAGE_KEY = 'habblaud:locale';

/** В браузере словарь загружается до построения интерфейса. */
const DICTS: Partial<Record<Locale, Readonly<Record<string, string>>>> = { ...DICTIONARIES };

/** O navegador carrega só o dicionário do idioma ativo e o registra aqui antes de montar a interface. */
export function registerDictionary(l: Locale, dict: Readonly<Record<string, string>>): void {
  DICTS[l] = dict;
}

/** Принимает прежнее русское значение, остальные варианты больше не поддерживаются. */
export function normalizeLocale(v: string | null | undefined): Locale | undefined {
  const s = (v ?? '').trim().toLowerCase().replace('_', '-');
  return s === 'ru' || s.startsWith('ru-') ? 'ru' : undefined;
}

/** Интерфейс и сервер всегда используют русский словарь. */
export function serverLocale(_env: Record<string, string | undefined>, _intl?: string): Locale {
  return 'ru';
}

function detect(): Locale {
  return 'ru';
}

let current: Locale = detect();

export function getLocale(): Locale {
  return current;
}

/** Troca o idioma ativo (testes; no navegador, a troca pela interface recarrega a página). */
export function setLocale(l: Locale): void {
  current = l;
}

/**
 * Traduz um texto escrito em PT. Lacunas numeradas ({0}, {1}...) recebem `args` na ordem; a tradução pode
 * reordená-las. Sem tradução para o idioma ativo, devolve o texto original.
 */
export function tr(src: string, args?: readonly unknown[]): string {
  const dict = DICTS[current];
  const s = (dict && dict[src]) || src;
  if (!args || args.length === 0) return s;
  return s.replace(/\{(\d+)\}/g, (m, i: string) => (Number(i) < args.length ? String(args[Number(i)]) : m));
}

/** Локаль Intl для дат и чисел. */
export function intlLocale(): string {
  return 'ru-RU';
}

