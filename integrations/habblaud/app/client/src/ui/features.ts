// Quais controles de recurso aparecem nesta página: o servidor desliga alguns por variável de ambiente
// (HABBLAUD_DEMO=0 e HABBLAUD_TIMELINE=0, ver GET /api/access) e o modo ?mock=1 não fala com servidor nenhum.
// Campos ausentes (servidor antigo) mantêm o controle visível: é o comportamento de antes.
import type { AccessInfo } from '../../../shared/types';

/** Configurações → Modo demonstração: fora do mock, nunca pela porta remota e só com o servidor permitindo. */
export function showsDemo(a: AccessInfo, mock: boolean): boolean {
  return !mock && !a.remote && a.demo !== false;
}

/** Botão do timelapse: fora do mock e só quando o servidor tem alguma coisa para mostrar. */
export function showsTimeline(a: AccessInfo, mock: boolean): boolean {
  return !mock && a.timeline !== false;
}
