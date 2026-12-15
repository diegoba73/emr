import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { useData } from '../../contexts/DataContext';
import { isDemoSessionForUser, readDemoTourRole } from '../../demo/demoStorage';
import { rutaEnFlujoListadoLims, type ListadoLimsClave } from './limsListadoRutas';

/**
 * Conserva SOLO el estado UI de filtros de los listados LIMS (Órdenes / Pendientes)
 * durante el trayecto lista → detalle → lista.
 *
 * - Vive en memoria React de este provider (montado en AppLayout): nada en storage,
 *   URL, history.state, logs ni singletons de módulo.
 * - Nunca guarda filas, resultados ni datos devueltos por la API: solo lo que el usuario
 *   escribió/eligió en los filtros.
 * - Se descarta al salir del trayecto (otra ruta), al cambiar de usuario o de perfil
 *   efectivo (rol, sedes, flags, demo) o al desmontar
 *   el layout (cierre de sesión / recarga).
 */

type Entrada = { usuario: string; filtros: unknown };

interface ListadoLimsRetornoApi {
  guardar: (clave: ListadoLimsClave, filtros: unknown) => void;
  leer: (clave: ListadoLimsClave) => unknown | null;
}

const ListadoLimsRetornoContext = createContext<ListadoLimsRetornoApi | null>(null);

type UsuarioClave = {
  id?: number | string | null;
  username?: string | null;
  rol?: string | null;
  sedes?: readonly string[] | null;
  is_staff?: boolean | null;
  is_superuser?: boolean | null;
  medico?: { ambito_atencion?: string | null } | null;
};

/**
 * Identidad + perfil efectivo (rol, sedes, flags de staff, ámbito del médico y rol demo
 * activo). Si cualquiera cambia —aunque id/username coincidan— los filtros recordados
 * dejan de valer. Solo vive en memoria: nunca se persiste ni se registra.
 */
function claveUsuario(user: UsuarioClave | null): string {
  if (!user) return '';
  const sedes = Array.isArray(user.sedes) ? [...user.sedes].map(String).sort().join(',') : '';
  let demo = '';
  try {
    if (user.id != null && user.username) {
      const u = { id: Number(user.id), username: String(user.username) };
      demo = isDemoSessionForUser(u) ? readDemoTourRole() ?? '' : '';
    }
  } catch {
    demo = '';
  }
  return JSON.stringify([
    user.id ?? '',
    user.username ?? '',
    user.rol ?? '',
    sedes,
    Boolean(user.is_staff),
    Boolean(user.is_superuser),
    user.medico?.ambito_atencion ?? '',
    demo,
  ]);
}

export const ListadoLimsRetornoProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { pathname } = useLocation();
  const { currentUser } = useData();
  const usuario = claveUsuario(currentUser);
  const storeRef = useRef<Partial<Record<ListadoLimsClave, Entrada>>>({});
  const pathnameRef = useRef(pathname);
  pathnameRef.current = pathname;
  const usuarioRef = useRef(usuario);
  usuarioRef.current = usuario;

  // Salir del trayecto o cambiar de usuario descarta los filtros recordados.
  useEffect(() => {
    const store = storeRef.current;
    (Object.keys(store) as ListadoLimsClave[]).forEach((clave) => {
      const e = store[clave];
      if (!e || e.usuario !== usuario || !usuario || !rutaEnFlujoListadoLims(clave, pathname)) {
        delete store[clave];
      }
    });
  }, [pathname, usuario]);

  const guardar = useCallback((clave: ListadoLimsClave, filtros: unknown) => {
    if (!usuarioRef.current) return;
    storeRef.current[clave] = { usuario: usuarioRef.current, filtros };
  }, []);

  const leer = useCallback((clave: ListadoLimsClave): unknown | null => {
    const e = storeRef.current[clave];
    if (!e) return null;
    if (!usuarioRef.current || e.usuario !== usuarioRef.current) return null;
    if (!rutaEnFlujoListadoLims(clave, pathnameRef.current)) return null;
    return e.filtros;
  }, []);

  const value = useMemo(() => ({ guardar, leer }), [guardar, leer]);
  return (
    <ListadoLimsRetornoContext.Provider value={value}>{children}</ListadoLimsRetornoContext.Provider>
  );
};

/**
 * Filtros recordados para el listado (leídos una sola vez al montar) y función para
 * recordarlos antes de abrir un detalle. Sin provider es un no-op.
 */
export function useListadoLimsRetorno<T>(clave: ListadoLimsClave): {
  inicial: T | null;
  recordar: (filtros: T) => void;
} {
  const api = useContext(ListadoLimsRetornoContext);
  const [inicial] = useState<T | null>(() => (api ? (api.leer(clave) as T | null) : null));
  const recordar = useCallback(
    (filtros: T) => {
      api?.guardar(clave, filtros);
    },
    [api, clave]
  );
  return { inicial, recordar };
}
