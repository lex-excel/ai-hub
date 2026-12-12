// Русский — единственный словарь рабочего офиса.
import type { Locale } from '../i18n';
import { RU } from './ru';

export const DICTIONARIES: Partial<Record<Locale, Readonly<Record<string, string>>>> = { ru: RU };
