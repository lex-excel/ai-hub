// Раскладка клавиатуры: физическая клавиша важнее символа.
// В русской раскладке e.key приходит как «щ», «е», «а», а e.code остаётся KeyO,
// KeyT, KeyW — по нему и определяем команду. Для цифр и знаков — свои правила.
export function eventKey(e: Pick<KeyboardEvent, 'key' | 'code' | 'shiftKey'>): string {
  const code = e.code || '';
  const shift = !!e.shiftKey;
  const letter = /^Key([A-Z])$/.exec(code);
  if (letter) return letter[1].toLowerCase();
  const digit = /^Digit([0-9])$/.exec(code);
  if (digit) return shift && digit[1] === '7' ? '?' : digit[1];
  if (code === 'Slash') return shift ? '?' : '/';
  if (code === 'BracketLeft') return '[';
  if (code === 'BracketRight') return ']';
  if (code === 'Equal') return shift ? '+' : '=';
  if (code === 'Minus') return shift ? '_' : '-';
  return e.key;
}
