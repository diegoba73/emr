/**
 * TURNOS-M04: configuración de la consulta online del médico (solo el médico dueño).
 * Funciones puras y sin dependencias (se prueban en tests/client.test.mjs). El servidor
 * vuelve a validar todo; esto solo evita idas y vueltas y da mensajes claros.
 * Nada de esto cobra ni reserva: solo transferencia futura al CBU de cada médico.
 */

export const URL_CONFIG = '/configuracion-consultas/';
export const URL_OPCIONES = '/configuracion-consultas/opciones/';

/** lunes=0 … domingo=6 (igual que el servidor). */
export const DIAS_SEMANA: readonly { valor: number; corto: string; largo: string }[] = [
  { valor: 0, corto: 'Lun', largo: 'lunes' },
  { valor: 1, corto: 'Mar', largo: 'martes' },
  { valor: 2, corto: 'Mié', largo: 'miércoles' },
  { valor: 3, corto: 'Jue', largo: 'jueves' },
  { valor: 4, corto: 'Vie', largo: 'viernes' },
  { valor: 5, corto: 'Sáb', largo: 'sábado' },
  { valor: 6, corto: 'Dom', largo: 'domingo' },
];

export const LIMITE_TECNICO_HORAS = 2147483647;

/**
 * TURNOS-M06c: anticipación de la reserva en días hábiles completos (piso 2, ampliable
 * por el médico). El máximo es solo técnico; el servidor vuelve a validarlo todo.
 */
export const ANTICIPACION_MIN_DIAS_HABILES = 2;
export const ANTICIPACION_MAX_DIAS_HABILES = 3650;
export const LABEL_ANTICIPACION_DIAS = 'Anticipación mínima en días hábiles';
export const MSG_ANTICIPACION_DIAS =
  'Como mínimo tienen que pasar dos días hábiles completos entre la reserva y el turno';
export const MSG_ANTICIPACION_DIAS_INVALIDA =
  `Escribí la cantidad de días hábiles como número entero, de ${ANTICIPACION_MIN_DIAS_HABILES} o más.`;
export const MSG_ANTICIPACION_DIAS_GRANDE = 'El plazo indicado es demasiado grande.';

export const MSG_CBU = 'El CBU no es válido. Revisá los 22 dígitos.';
export const MSG_CONFLICTO = 'La configuración cambió en otro dispositivo. Recargá antes de guardar.';
export const MSG_SESION_CAMBIO = 'La sesión cambió. Volvé a abrir la configuración.';
export const MSG_PILOTO_APAGADO =
  'La consulta online todavía no está activa en la institución. Podés dejar todo configurado: ' +
  'los pacientes no lo van a ver hasta que se active.';
export const MSG_NO_ATIENDE =
  'Si no atendés esa obra social o plan, el paciente igual puede sacar la consulta como particular, ' +
  'a tu tarifa particular y sin descuento. No se factura a la obra social.';
export const MSG_TRANSFERENCIA =
  'El pago de la consulta online será solo por transferencia a esta cuenta. Esta configuración es ' +
  'privada: solo la ves y la editás vos. Cuando un paciente retiene un horario para pagar, le ' +
  'compartimos el CBU y el titular para que pueda hacer la transferencia.';

export type PerfilMinimo = { id?: number | null; rol?: string | null; medico_id?: number | null } | null | undefined;

/** Solo médico con ficha vinculada (el servidor lo vuelve a exigir). Nunca pacientes. */
export function puedeConfigurarConsultas(perfil: PerfilMinimo): boolean {
  return Boolean(
    perfil &&
      String(perfil.rol || '').toLowerCase() === 'medico' &&
      typeof perfil.medico_id === 'number' &&
      perfil.medico_id > 0
  );
}

/** Clave de la sesión dueña de los datos en pantalla: si cambia, se descartan. */
export function claveSesion(perfil: PerfilMinimo): string {
  return perfil && puedeConfigurarConsultas(perfil) ? `${perfil.id ?? ''}:${perfil.medico_id}` : '';
}

// ------------------------------------------------------------------ CBU

const SEPARADORES_CBU = new Set([' ', '-', '.']);
const DIGITOS = '0123456789';

/** Quita solo los separadores admitidos (espacio, guion y punto). */
export function limpiarCbu(valor: unknown): string {
  if (typeof valor !== 'string') return '';
  let out = '';
  for (const ch of valor.trim()) if (!SEPARADORES_CBU.has(ch)) out += ch;
  return out;
}

/** Igual que el servidor: 22 dígitos ASCII, sin bloques en cero y ambos verificadores. */
export function cbuValido(cbu: unknown): boolean {
  if (typeof cbu !== 'string' || cbu.length !== 22) return false;
  for (const ch of cbu) if (!DIGITOS.includes(ch)) return false;
  if (cbu.slice(0, 8) === '00000000' || cbu.slice(8) === '00000000000000') return false;
  const d = Array.from(cbu, (c) => c.charCodeAt(0) - 48);
  const p1 = [7, 1, 3, 9, 7, 1, 3];
  const s1 = p1.reduce((acc, p, i) => acc + p * d[i], 0);
  if ((10 - (s1 % 10)) % 10 !== d[7]) return false;
  const p2 = [3, 9, 7, 1, 3, 9, 7, 1, 3, 9, 7, 1, 3];
  const s2 = p2.reduce((acc, p, i) => acc + p * d[8 + i], 0);
  return (10 - (s2 % 10)) % 10 === d[21];
}

// ------------------------------------------------------------------ importes y horas

/**
 * Importe en pesos tal como lo escribe una persona en Argentina: «20000», «20.000»,
 * «20.000,50», «20000,5» o «$ 20.000». Devuelve "20000.50" (formato del servidor),
 * `null` si está vacío o `undefined` si no es válido.
 */
export function parseImporte(texto: unknown): string | null | undefined {
  if (typeof texto !== 'string') return undefined;
  const t = texto.replace(/\$/g, '').replace(/\s/g, '');
  if (!t) return null;
  let entero: string;
  let dec = '';
  if (t.includes(',')) {
    const [a, b, ...resto] = t.split(',');
    if (resto.length || !/^\d{1,2}$/.test(b)) return undefined;
    if (!/^(\d+|\d{1,3}(\.\d{3})+)$/.test(a)) return undefined;
    entero = a.replace(/\./g, '');
    dec = b;
  } else if (/^\d{1,3}(\.\d{3})+$/.test(t)) {
    entero = t.replace(/\./g, '');
  } else if (/^\d+(\.\d{1,2})?$/.test(t)) {
    [entero, dec = ''] = t.split('.');
  } else {
    return undefined;
  }
  entero = entero.replace(/^0+(?=\d)/, '');
  if (entero.length > 10) return undefined; // max_digits=12, decimal_places=2
  const valor = `${entero}.${(dec + '00').slice(0, 2)}`;
  return Number(valor) > 0 ? valor : undefined;
}

/** "20000.00" → "20000"; "20000.50" → "20000,50" (para mostrar en el campo). */
export function importeParaCampo(valor: string | null | undefined): string {
  if (!valor) return '';
  const [e, d = '00'] = String(valor).split('.');
  return d === '00' ? e : `${e},${d}`;
}

/** "20000.00" → "$ 20.000"; para textos de ayuda. */
export function importeLegible(valor: string | null | undefined): string {
  if (!valor) return '';
  const [e, d = '00'] = String(valor).split('.');
  const miles = e.replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  return d === '00' ? `$ ${miles}` : `$ ${miles},${d}`;
}

/** Horas enteras ≥ 0, solo dígitos ASCII. Sin tope de negocio (lo define el médico). */
export function parseHoras(texto: unknown): number | undefined {
  if (typeof texto !== 'string') return undefined;
  const t = texto.trim();
  if (!t || !/^[0-9]+$/.test(t)) return undefined;
  const n = Number(t);
  return Number.isSafeInteger(n) && n <= LIMITE_TECNICO_HORAS ? n : undefined;
}

/** Días hábiles: solo dígitos ASCII, entero entre el piso (2) y el máximo técnico. */
export function parseDiasHabiles(texto: unknown): number | undefined {
  if (typeof texto !== 'string') return undefined;
  const t = texto.trim();
  if (!t || !/^[0-9]+$/.test(t)) return undefined;
  const n = Number(t);
  if (!Number.isSafeInteger(n)) return undefined;
  return n >= ANTICIPACION_MIN_DIAS_HABILES && n <= ANTICIPACION_MAX_DIAS_HABILES ? n : undefined;
}

function errorDiasHabiles(texto: string): string | undefined {
  if (parseDiasHabiles(texto) !== undefined) return undefined;
  const t = texto.trim();
  return /^[0-9]+$/.test(t) && Number(t) > ANTICIPACION_MAX_DIAS_HABILES
    ? MSG_ANTICIPACION_DIAS_GRANDE
    : MSG_ANTICIPACION_DIAS_INVALIDA;
}

export function normalizarPlan(plan: unknown): string {
  return String(plan ?? '').split(/\s+/).filter(Boolean).join(' ').toUpperCase().slice(0, 80);
}

// ------------------------------------------------------------------ formulario

export type ReglaServidor = {
  id?: number;
  obra_social_id: number;
  obra_social_nombre?: string;
  plan: string;
  no_atiende: boolean;
  precio_especial: string | null;
};

export type SecretariaServidor = {
  id?: number;
  usuario_id: number;
  nombre?: string;
  puede_ver_totales: boolean;
  puede_hacer_cierres: boolean;
  vigente?: boolean;
};

export type ConfigServidor = {
  piloto_global_activo: boolean;
  version: number;
  habilitada: boolean;
  todos_los_dias: boolean;
  dias_semana: number[];
  importe_particular: string | null;
  anticipacion_minima_dias_habiles?: number;
  /** Legado (M04–M06): equivalente informativo; la app actual no lo usa ni lo envía. */
  anticipacion_minima_horas?: number;
  cbu: string;
  cbu_titular: string;
  reglas: ReglaServidor[];
  secretarias: SecretariaServidor[];
};

export type OpcionesServidor = {
  obras_sociales: { id: number; nombre: string }[];
  secretarias: { id: number; nombre: string }[];
};

export type ReglaForm = {
  clave: string;
  obra_social_id: number | null;
  obra_social_nombre: string;
  plan: string;
  no_atiende: boolean;
  precio: string;
};

export type SecretariaForm = {
  usuario_id: number;
  nombre: string;
  puede_ver_totales: boolean;
  puede_hacer_cierres: boolean;
  vigente: boolean;
};

export type FormConsultas = {
  version: number;
  habilitada: boolean;
  todos_los_dias: boolean;
  dias_semana: number[];
  importe: string;
  /** Días hábiles completos (texto del campo). */
  anticipacion: string;
  cbu: string;
  cbu_titular: string;
  reglas: ReglaForm[];
  secretarias: SecretariaForm[];
};

let secuencia = 0;
export const nuevaClave = () => `r${Date.now().toString(36)}${(secuencia++).toString(36)}`;

/** Todo apagado por defecto (igual que el servidor sin configuración). */
export function formVacio(): FormConsultas {
  return {
    version: 0,
    habilitada: false,
    todos_los_dias: true,
    dias_semana: [],
    importe: '',
    anticipacion: String(ANTICIPACION_MIN_DIAS_HABILES),
    cbu: '',
    cbu_titular: '',
    reglas: [],
    secretarias: [],
  };
}

export function formDesdeServidor(data: Partial<ConfigServidor> | null | undefined): FormConsultas {
  const base = formVacio();
  if (!data || typeof data !== 'object') return base;
  return {
    version: typeof data.version === 'number' ? data.version : 0,
    habilitada: data.habilitada === true,
    todos_los_dias: data.todos_los_dias !== false,
    dias_semana: Array.isArray(data.dias_semana)
      ? [...new Set(data.dias_semana.filter((d) => Number.isInteger(d) && d >= 0 && d <= 6))].sort((a, b) => a - b)
      : [],
    importe: importeParaCampo(data.importe_particular),
    // Solo días hábiles: las horas legadas nunca se muestran como días.
    anticipacion:
      Number.isSafeInteger(data.anticipacion_minima_dias_habiles) &&
      (data.anticipacion_minima_dias_habiles as number) >= ANTICIPACION_MIN_DIAS_HABILES
        ? String(data.anticipacion_minima_dias_habiles)
        : base.anticipacion,
    cbu: typeof data.cbu === 'string' ? data.cbu : '',
    cbu_titular: typeof data.cbu_titular === 'string' ? data.cbu_titular : '',
    reglas: (Array.isArray(data.reglas) ? data.reglas : []).map((r) => ({
      clave: r.id ? `s${r.id}` : nuevaClave(),
      obra_social_id: r.obra_social_id,
      obra_social_nombre: r.obra_social_nombre || 'Obra social',
      plan: r.plan || '',
      no_atiende: r.no_atiende === true,
      precio: r.no_atiende ? '' : importeParaCampo(r.precio_especial),
    })),
    secretarias: (Array.isArray(data.secretarias) ? data.secretarias : []).map((s) => ({
      usuario_id: s.usuario_id,
      nombre: s.nombre || 'Secretaría',
      puede_ver_totales: s.puede_ver_totales === true,
      puede_hacer_cierres: s.puede_hacer_cierres === true,
      vigente: s.vigente !== false,
    })),
  };
}

export type ErroresForm = {
  campos: Partial<Record<'dias_semana' | 'importe' | 'anticipacion' | 'cbu' | 'cbu_titular', string>>;
  reglas: Record<string, string>;
  secretarias: Record<number, string>;
};

export function hayErrores(e: ErroresForm): boolean {
  return Boolean(Object.keys(e.campos).length || Object.keys(e.reglas).length || Object.keys(e.secretarias).length);
}

/** Mismas reglas que el servidor, con mensajes para la persona. */
export function validarFormulario(f: FormConsultas): ErroresForm {
  const e: ErroresForm = { campos: {}, reglas: {}, secretarias: {} };
  if (!f.todos_los_dias && !f.dias_semana.length) e.campos.dias_semana = 'Elegí al menos un día o marcá todos los días.';
  const importe = parseImporte(f.importe);
  if (importe === undefined) e.campos.importe = 'Escribí el valor en pesos, mayor a cero (por ejemplo 20.000).';
  else if (importe === null && f.habilitada) e.campos.importe = 'Para habilitar, indicá el valor de la consulta.';
  const errorPlazo = errorDiasHabiles(f.anticipacion);
  if (errorPlazo) e.campos.anticipacion = errorPlazo;
  const cbu = limpiarCbu(f.cbu);
  if (cbu && !cbuValido(cbu)) e.campos.cbu = MSG_CBU;
  else if (!cbu && f.habilitada) e.campos.cbu = 'Para habilitar, indicá el CBU de la cuenta.';
  if (cbu && !f.cbu_titular.trim()) e.campos.cbu_titular = 'Indicá el titular de la cuenta.';

  const vistas = new Set<string>();
  for (const r of f.reglas) {
    if (!r.obra_social_id) {
      e.reglas[r.clave] = 'Elegí la obra social.';
      continue;
    }
    const k = `${r.obra_social_id}|${normalizarPlan(r.plan)}`;
    if (vistas.has(k)) {
      e.reglas[r.clave] = 'Esa obra social y plan ya tienen una regla.';
      continue;
    }
    vistas.add(k);
    if (r.no_atiende) continue; // excluyente con el precio especial (se envía vacío)
    const precio = parseImporte(r.precio);
    if (precio === null) e.reglas[r.clave] = 'Indicá un precio especial o marcá que no la atendés.';
    else if (precio === undefined) e.reglas[r.clave] = 'Escribí el precio en pesos, mayor a cero.';
    else if (!importe || Number(precio) > Number(importe))
      e.reglas[r.clave] = 'El precio especial no puede superar el valor de la consulta.';
  }
  const secs = new Set<number>();
  for (const s of f.secretarias) {
    if (secs.has(s.usuario_id)) e.secretarias[s.usuario_id] = 'Esa secretaría ya está asignada.';
    secs.add(s.usuario_id);
  }
  return e;
}

/** Cuerpo del PUT (solo claves admitidas por el servidor; el médico sale de la sesión). */
export function payloadDesdeForm(f: FormConsultas) {
  return {
    version: f.version,
    habilitada: f.habilitada,
    todos_los_dias: f.todos_los_dias,
    dias_semana: f.todos_los_dias ? [] : [...f.dias_semana].sort((a, b) => a - b),
    importe_particular: parseImporte(f.importe) ?? null,
    // TURNOS-M06c: solo días hábiles (nunca horas); si el campo no es válido no se llega
    // a enviar (validarFormulario), y el piso es el valor seguro por defecto.
    anticipacion_minima_dias_habiles: parseDiasHabiles(f.anticipacion) ?? ANTICIPACION_MIN_DIAS_HABILES,
    cbu: limpiarCbu(f.cbu),
    cbu_titular: f.cbu_titular.trim(),
    reglas: f.reglas
      .filter((r) => r.obra_social_id)
      .map((r) => ({
        obra_social_id: r.obra_social_id as number,
        plan: normalizarPlan(r.plan),
        no_atiende: r.no_atiende,
        precio_especial: r.no_atiende ? null : parseImporte(r.precio) ?? null,
      })),
    secretarias: f.secretarias.map((s) => ({
      usuario_id: s.usuario_id,
      puede_ver_totales: s.puede_ver_totales,
      puede_hacer_cierres: s.puede_hacer_cierres,
    })),
  };
}

const porNumero = (a: number, b: number) => a - b;

export function alternarDia(dias: number[], dia: number): number[] {
  return dias.includes(dia) ? dias.filter((d) => d !== dia) : [...dias, dia].sort(porNumero);
}

/** Resumen corto de días para el encabezado. */
export function resumenDias(f: Pick<FormConsultas, 'todos_los_dias' | 'dias_semana'>): string {
  if (f.todos_los_dias) return 'Todos los días';
  if (!f.dias_semana.length) return 'Sin días elegidos';
  return DIAS_SEMANA.filter((d) => f.dias_semana.includes(d.valor)).map((d) => d.corto).join(' · ');
}

/** Obras del catálogo que coinciden con lo escrito (máx. 8), sin la ya elegida. */
export function filtrarObras(
  obras: OpcionesServidor['obras_sociales'],
  texto: string,
  limite = 8
): OpcionesServidor['obras_sociales'] {
  const q = texto.trim().toLocaleLowerCase('es-AR');
  if (!q) return [];
  return obras.filter((o) => (o.nombre || '').toLocaleLowerCase('es-AR').includes(q)).slice(0, limite);
}

/** Secretarías elegibles que todavía no están asignadas. */
export function secretariasDisponibles(
  opciones: OpcionesServidor['secretarias'],
  asignadas: SecretariaForm[]
): OpcionesServidor['secretarias'] {
  const ya = new Set(asignadas.map((s) => s.usuario_id));
  return opciones.filter((o) => !ya.has(o.id));
}

type ErrorApiLike = { status?: number; message?: string; fields?: Record<string, string> } | unknown;

/**
 * Mensaje para la persona a partir del error del servidor (nunca texto técnico).
 * 409 = versión vieja: hay que recargar sin pisar lo guardado en otra sesión.
 */
export function mensajeDeError(
  err: ErrorApiLike,
  accion: 'guardar' | 'cargar' = 'guardar'
): { mensaje: string; conflicto: boolean; campos: ErroresForm['campos'] } {
  const e = (err && typeof err === 'object' ? err : {}) as { status?: number; message?: string; fields?: Record<string, string> };
  if (accion === 'cargar') {
    const base = mensajeDeError(err, 'guardar');
    const generico = e.status !== 0 && e.status !== 401 && e.status !== 403;
    return { mensaje: generico ? 'No se pudo cargar la configuración. Intentá de nuevo.' : base.mensaje, conflicto: false, campos: {} };
  }
  if (e.status === 409) return { mensaje: MSG_CONFLICTO, conflicto: true, campos: {} };
  const f = e.fields || {};
  const campos: ErroresForm['campos'] = {};
  if (f.cbu) campos.cbu = f.cbu;
  if (f.cbu_titular) campos.cbu_titular = f.cbu_titular;
  if (f.importe_particular) campos.importe = f.importe_particular;
  if (f.anticipacion_minima_dias_habiles) campos.anticipacion = f.anticipacion_minima_dias_habiles;
  else if (f.anticipacion_minima_horas) campos.anticipacion = f.anticipacion_minima_horas;
  if (f.dias_semana) campos.dias_semana = f.dias_semana;
  const extra = [f.reglas, f.secretarias].filter(Boolean).join(' ');
  let mensaje = 'No se pudo guardar. Revisá los datos e intentá de nuevo.';
  if (e.status === 0) mensaje = 'No se pudo conectar. Verificá tu conexión e intentá nuevamente.';
  else if (e.status === 403) mensaje = 'Esta configuración es solo para el médico de la cuenta.';
  else if (e.status === 401) mensaje = 'La sesión venció. Iniciá sesión nuevamente.';
  else if (extra) mensaje = extra;
  else if (Object.keys(campos).length) mensaje = 'Revisá los campos marcados.';
  return { mensaje, conflicto: false, campos };
}
