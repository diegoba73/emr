import { useCallback, useEffect, useRef, useState } from 'react';
import toast from 'react-hot-toast';
import type { EstudioMicrobiologia } from '../../../types/lims';
import { CLINICAL_ACTION_ERRORS, getSafeClinicalActionMessage } from '../../../utils/apiError';

type Campos = Record<string, string | undefined>;

/**
 * Formulario de campos de un estudio micro (examen directo / orina) con
 * guardado al hacer Enter:
 *
 * - `confirmarCampo(codigo)`: Enter en un campo → guarda en segundo plano el
 *   valor confirmado (sobre lo último guardado en el servidor; no manda lo que
 *   se está tipeando en el campo siguiente).
 * - `guardarTodo()`: botón Guardar (todo el formulario, con aviso).
 * - Los guardados van en fila, uno a la vez.
 * - Al volver la respuesta del servidor no se pisan los campos editados que
 *   todavía no se guardaron.
 */
export function useGuardadoEnterCampos<T extends Campos>(opts: {
  servidor: T;
  /** Cambia cuando el servidor devuelve un estudio nuevo (id / updated_at). */
  servidorKey: string;
  guardar: (valor: T) => Promise<EstudioMicrobiologia>;
  onSaved: (estudio: EstudioMicrobiologia) => void;
  mensajeOk: string;
  habilitado: boolean;
}) {
  const { servidor, servidorKey, habilitado } = opts;
  const [form, setForm] = useState<T>(servidor);
  const [saving, setSaving] = useState(false);
  const [autoGuardando, setAutoGuardando] = useState(false);
  const [pendientesCount, setPendientesCount] = useState(0);

  const formRef = useRef<T>(servidor);
  const servidorRef = useRef<T>(servidor);
  /** Campos editados aún no guardados. */
  const pendientesRef = useRef<Set<string>>(new Set());
  /** Campos confirmados con Enter, a guardar en segundo plano. */
  const confirmadosRef = useRef<Set<string>>(new Set());
  const colaRef = useRef<Promise<void>>(Promise.resolve());
  const optsRef = useRef(opts);
  optsRef.current = opts;

  const syncPendientes = () => setPendientesCount(pendientesRef.current.size);

  useEffect(() => {
    servidorRef.current = servidor;
    const next = { ...servidor } as T;
    pendientesRef.current.forEach((codigo) => {
      (next as Campos)[codigo] = (formRef.current as Campos)[codigo];
    });
    formRef.current = next;
    setForm(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [servidorKey]);

  const setCampo = useCallback((codigo: string, value: string) => {
    const next = { ...formRef.current, [codigo]: value } as T;
    formRef.current = next;
    setForm(next);
    pendientesRef.current.add(codigo);
    syncPendientes();
  }, []);

  const ejecutar = useCallback(async (modo: 'auto' | 'todo') => {
    const { guardar, onSaved, mensajeOk } = optsRef.current;
    let payload: T;
    let enviados: string[];
    if (modo === 'auto') {
      enviados = Array.from(confirmadosRef.current).filter((c) =>
        pendientesRef.current.has(c)
      );
      confirmadosRef.current.clear();
      if (!enviados.length) return;
      payload = { ...servidorRef.current } as T;
      for (const c of enviados) {
        (payload as Campos)[c] = (formRef.current as Campos)[c];
      }
    } else {
      confirmadosRef.current.clear();
      enviados = Array.from(pendientesRef.current);
      payload = { ...formRef.current } as T;
    }

    if (modo === 'auto') setAutoGuardando(true);
    else setSaving(true);
    try {
      const updated = await guardar(payload);
      for (const c of enviados) {
        if ((formRef.current as Campos)[c] === (payload as Campos)[c]) {
          pendientesRef.current.delete(c);
        }
      }
      syncPendientes();
      if (modo === 'todo') toast.success(mensajeOk);
      onSaved(updated);
    } catch (e) {
      toast.error(
        getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsCargarOrdenes),
        modo === 'auto' ? { id: 'micro-auto-error' } : undefined
      );
    } finally {
      if (modo === 'auto') setAutoGuardando(false);
      else setSaving(false);
    }
  }, []);

  const encolar = useCallback(
    (modo: 'auto' | 'todo') => {
      const next = colaRef.current.then(() => ejecutar(modo)).catch(() => undefined);
      colaRef.current = next;
      return next;
    },
    [ejecutar]
  );

  const confirmarCampo = useCallback(
    (codigo: string) => {
      if (!habilitado || !pendientesRef.current.has(codigo)) return;
      confirmadosRef.current.add(codigo);
      void encolar('auto');
    },
    [habilitado, encolar]
  );

  const guardarTodo = useCallback(() => encolar('todo'), [encolar]);

  return {
    form,
    setCampo,
    confirmarCampo,
    guardarTodo,
    saving,
    autoGuardando,
    dirty: pendientesCount > 0,
  };
}
