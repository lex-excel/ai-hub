// Опорный остаток OpenAI для карточки «Codex API» (united).
// OpenAI не отдаёт остаток по API-ключу: старый /v1/dashboard/billing/credit_grants принимает только ключ
// браузерной сессии, а Admin API (/v1/organization/costs) отдаёт лишь расход. Поэтому владелец один раз
// указывает остаток на карточке, офис хранит его в data/api-credit.json и вычитает расход по Admin API.
// В файле только сумма и дата — это не секрет; ключи сюда не попадают.
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import { dirname } from 'node:path';
import type { ApiCreditAnchor, ApiCreditState } from '../../shared/types';

/** Верхняя граница разумного остатка (защита от опечатки в форме). */
export const MAX_CREDIT_USD = 1_000_000;

function num(v: unknown): number | undefined {
  if (typeof v === 'number' && Number.isFinite(v)) return v;
  if (typeof v === 'string' && v.trim() && Number.isFinite(Number(v))) return Number(v);
  return undefined;
}

/** В файле и в ответе API время — epoch ms; строки — ISO. Секунды не принимаем, чтобы не угадывать. */
function ms(v: unknown): number | undefined {
  const n = num(v);
  if (n !== undefined) return Number.isFinite(n) ? Math.round(n) : undefined;
  if (typeof v === 'string' && v.trim()) {
    const t = Date.parse(v);
    return Number.isNaN(t) ? undefined : t;
  }
  return undefined;
}

/** Остаток с датой; округляем до центов. Неверные значения — undefined. */
export function parseCreditAnchor(raw: unknown): ApiCreditAnchor | undefined {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return undefined;
  const o = raw as Record<string, unknown>;
  const balance = num(o.balanceUSD);
  if (balance === undefined || balance < 0 || balance > MAX_CREDIT_USD) return undefined;
  const asOf = ms(o.asOf);
  if (asOf === undefined || asOf <= 0) return undefined;
  return { balanceUSD: Math.round(balance * 100) / 100, asOf };
}

/** Состояние файла: сейчас там только OpenAI; мусор и неизвестные поля игнорируются. */
export function parseCreditState(raw: unknown): ApiCreditState {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  const openai = parseCreditAnchor((raw as Record<string, unknown>).openai);
  return openai ? { openai } : {};
}

/** Чтение и атомарная запись data/api-credit.json. */
export class CreditStore {
  constructor(
    private readonly path: string | undefined,
    private readonly now: () => number = Date.now,
  ) {}

  async read(): Promise<ApiCreditState> {
    if (!this.path) return {};
    try {
      return parseCreditState(JSON.parse(await readFile(this.path, 'utf8')));
    } catch {
      return {};
    }
  }

  /** Запомнить остаток OpenAI; `asOf` по умолчанию — сейчас. */
  async setOpenAi(balanceUSD: number, asOf?: number): Promise<ApiCreditState> {
    if (!this.path) throw new Error('credit file is not configured');
    const anchor = parseCreditAnchor({ balanceUSD, asOf: asOf ?? this.now() });
    if (!anchor) throw new Error('invalid credit anchor');
    const next: ApiCreditState = { ...(await this.read()), openai: anchor };
    await mkdir(dirname(this.path), { recursive: true });
    const tmp = `${this.path}.tmp`;
    await writeFile(tmp, `${JSON.stringify(next, null, 2)}\n`, 'utf8');
    await rename(tmp, this.path);
    return next;
  }
}
