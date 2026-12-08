/** Formato de fecha/hora 24 h (sin AM/PM) para la app móvil. */

const pad2 = (n: number) => String(n).padStart(2, '0');

/** HH:mm (24 h). */
export function formatHora(date: Date): string {
  if (Number.isNaN(date.getTime())) return '';
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

export function formatHoraDisplay(date: Date): string {
  return formatHora(date);
}

/** Mientras se escribe: «15031980» → «15/03/1980». */
export function formatFechaInput(text: string): string {
  const d = text.replace(/\D/g, '').slice(0, 8);
  if (d.length <= 2) return d;
  if (d.length <= 4) return `${d.slice(0, 2)}/${d.slice(2)}`;
  return `${d.slice(0, 2)}/${d.slice(2, 4)}/${d.slice(4)}`;
}

/** «15/03/1980» → «1980-03-15»; vacío si la fecha no existe o es futura. */
export function fechaInputAIso(text: string): string {
  const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(text.trim());
  if (!m) return '';
  const [, dd, mm, yyyy] = m;
  const y = Number(yyyy);
  const dt = new Date(y, Number(mm) - 1, Number(dd));
  if (dt.getFullYear() !== y || dt.getMonth() !== Number(mm) - 1 || dt.getDate() !== Number(dd)) return '';
  if (y < 1900 || dt.getTime() > Date.now()) return '';
  return `${yyyy}-${mm}-${dd}`;
}

/** Fecha + hora 24 h (dd/mm/aaaa HH:mm). */
export function formatFechaHoraDisplay(value: string | Date | null | undefined): string {
  if (value == null || value === '') return '—';
  const dt = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(dt.getTime())) return '—';
  const fecha = dt.toLocaleDateString('es-AR', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
  });
  return `${fecha} ${formatHora(dt)}`;
}
