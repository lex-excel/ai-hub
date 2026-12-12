// Название продукта и его знак в интерфейсе (united). Сервер подставляет имя и знак из
// <hub>/config/branding.json в index.html (window.__AI_HUB_BRAND__ / __AI_HUB_MARK__); без
// подстановки — режим разработки, ?mock=1, старая сборка — работают значения по умолчанию,
// поэтому офис не зависит от сервера на старте.
const rawName = (globalThis as { __AI_HUB_BRAND__?: unknown }).__AI_HUB_BRAND__;
export const BRAND: string = typeof rawName === 'string' && rawName.trim() ? rawName.trim() : 'AI-Hub';

/**
 * Имя знака бренда (`mark` из config/branding.json): aihub — гайка и логотип AI-Hub,
 * metiz — знак рабочего экземпляра (стенд «СМ» и своя надпись на вывеске).
 */
const MARK = /^[a-z0-9-]{1,24}$/;
const rawMark = (globalThis as { __AI_HUB_MARK__?: unknown }).__AI_HUB_MARK__;
export const BRAND_MARK: string = typeof rawMark === 'string' && MARK.test(rawMark.trim().toLowerCase())
  ? rawMark.trim().toLowerCase()
  : 'aihub';
