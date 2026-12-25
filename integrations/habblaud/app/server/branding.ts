// Бренд офиса (united): владелец экземпляра задаёт имя продукта и его знак в <hub>/config/branding.json,
// по умолчанию — AI-Hub и знак aihub. Файл читается с диска только когда меняется (кэш по mtime),
// поэтому переименование подхватывается без перезапуска офиса и не стоит чтения на каждый запрос.
import { readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

/** Имя бренда, если экземпляр его не задал: продукт называется AI-Hub. */
export const DEFAULT_BRAND = 'AI-Hub';

/** Знак бренда, если экземпляр его не задал: гайка и логотип AI-Hub. */
export const DEFAULT_MARK = 'aihub';

/** Предел длины названия: подписи в интерфейсе рассчитаны на короткое имя. */
const MAX_BRAND = 40;

/** Имя знака бренда: короткий слаг, из которого клиент выбирает растровый логотип. */
const MARK = /^[a-z0-9-]{1,24}$/;

/** Имя бренда без разметки и управляющих символов; пустое или слишком длинное — не годится. */
export function sanitizeBrand(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const name = value
    .replace(/[\u0000-\u001f\u007f<>]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  return name && name.length <= MAX_BRAND ? name : undefined;
}

/** Имя знака бренда: только строчная латиница, цифры и дефис — иначе знак неизвестен. */
export function sanitizeMark(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const mark = value.trim().toLowerCase();
  return MARK.test(mark) ? mark : undefined;
}

/** Экранирование для HTML-атрибута (название приходит из файла, а не из кода). */
export function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// Read only the six display labels. This profile never enters the client bundle.
export function readOfficeCast(dataDir: string): Record<string, string> {
  try {
    const profile: unknown = JSON.parse(readFileSync(join(dataDir, 'office-cast.json'), 'utf8'));
    if (!profile || typeof profile !== 'object') return {};
    return Object.fromEntries(['lead', 'director', 'reception', 'leadRole', 'directorRole', 'receptionRole']
      .flatMap((key) => {
        const value = (profile as Record<string, unknown>)[key];
        if (typeof value !== 'string') return [];
        const label = value.replace(/[\u0000-\u001f\u007f]/g, '').trim();
        return label && label.length <= 60 ? [[key, label]] : [];
      }));
  } catch {
    return {};
  }
}

interface BrandFile {
  name?: string;
  mark?: string;
}

/** Кэш разобранных файлов по mtime: переименование подхватывается без перезапуска офиса. */
const cache = new Map<string, { mtimeMs: number; brand: BrandFile }>();

/**
 * Содержимое `<hubDir>/config/branding.json`: имя и знак бренда. Нет файла, битый JSON, пустые
 * или недопустимые значения — пустой объект, вызывающий подставит значения по умолчанию.
 */
function readBrandFile(hubDir: string | undefined): BrandFile {
  if (!hubDir) return {};
  const file = join(hubDir, 'config', 'branding.json');
  let mtimeMs: number;
  try {
    mtimeMs = statSync(file).mtimeMs;
  } catch {
    return {};
  }
  const hit = cache.get(file);
  if (hit && hit.mtimeMs === mtimeMs) return hit.brand;
  let brand: BrandFile = {};
  try {
    const payload = JSON.parse(readFileSync(file, 'utf8')) as { name?: unknown; mark?: unknown } | null;
    brand = { name: sanitizeBrand(payload?.name), mark: sanitizeMark(payload?.mark) };
  } catch {
    // Битый или нечитаемый файл: работаем под значениями по умолчанию, офис не падает.
  }
  cache.set(file, { mtimeMs, brand });
  return brand;
}

/**
 * Название бренда из `<hubDir>/config/branding.json`; при отсутствии, битом файле или пустом
 * имени — DEFAULT_BRAND. `hubDir` по умолчанию — HABBLAUD_AI_HUB (его выставляет start.ps1).
 */
export function brandName(hubDir: string | undefined = process.env.HABBLAUD_AI_HUB, fallback = DEFAULT_BRAND): string {
  return readBrandFile(hubDir).name ?? fallback;
}

/**
 * Знак бренда (`mark`) из `<hubDir>/config/branding.json`: aihub, metiz или свой слаг.
 * При отсутствии, битом файле или недопустимом значении — DEFAULT_MARK.
 */
export function brandMark(hubDir: string | undefined = process.env.HABBLAUD_AI_HUB, fallback = DEFAULT_MARK): string {
  return readBrandFile(hubDir).mark ?? fallback;
}

/**
 * Подстановка бренда в index.html (united): имя продукта в мета-описании, `application-name`
 * и глобальные переменные для интерфейса (имя и знак). Заголовок вкладки остаётся «Agents»:
 * по нему локальный офисный лаунчер находит окно.
 */
export function injectBrand(html: string, name: string, mark: string = DEFAULT_MARK, productName = name): string {
  const safe = escapeHtml(productName);
  const markJson = JSON.stringify(sanitizeMark(mark) ?? DEFAULT_MARK);
  const script = `<script>window.__AI_HUB_BRAND__=${JSON.stringify(name)};window.__AI_HUB_MARK__=${markJson};</script>`;
  let out = html.replace(/AI-Hub/g, safe);
  if (!/name="application-name"/i.test(out)) {
    out = out.replace(
      /<meta charset="UTF-8"\s*\/?>/i,
      (tag) => `${tag}\n    <meta name="application-name" content="${safe}" />`,
    );
  }
  if (!/__AI_HUB_BRAND__/.test(out)) {
    out = out.replace(/<\/head>/i, `    ${script}\n  </head>`);
  }
  return out;
}
