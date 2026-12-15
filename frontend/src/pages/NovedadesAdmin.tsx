import React, { useCallback, useState } from 'react';
import { Alert, Box } from '@mui/material';
import { useData } from '../contexts/DataContext';
import CatalogoBase from './catalogos/CatalogoBase';
import {
  createNovedad,
  deleteNovedad,
  listNovedadesAdmin,
  updateNovedad,
  type Novedad,
} from '../services/novedadesApi';
import { normalizeRol } from '../utils/permissions';

/** Fila adaptada a CatalogoBase (`nombre` / `descripcion`). */
type NovedadRow = {
  id: number;
  nombre: string;
  descripcion: string;
  fecha?: string | null;
  activo: boolean;
  audiencia: Novedad['audiencia'];
  orden: number;
};

const AUDIENCIA_OPTIONS = [
  { value: 'all', label: 'Todos' },
  { value: 'staff', label: 'Personal (dashboard)' },
  { value: 'paciente', label: 'Paciente (portal)' },
];

function toRow(n: Novedad): NovedadRow {
  return {
    id: n.id,
    nombre: n.titulo,
    descripcion: n.cuerpo,
    fecha: n.fecha,
    activo: n.activo,
    audiencia: n.audiencia,
    orden: n.orden,
  };
}

/** Normaliza fecha a AAAA-MM-DD o null (acepta DD/MM/AAAA). */
function fechaApi(raw: unknown): string | null {
  if (raw == null) return null;
  const s = String(raw).trim();
  if (!s) return null;
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
  const m = /^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$/.exec(s);
  if (m) {
    const dd = m[1].padStart(2, '0');
    const mm = m[2].padStart(2, '0');
    return `${m[3]}-${mm}-${dd}`;
  }
  return s;
}

const NovedadesAdmin: React.FC = () => {
  const { currentUser } = useData();
  const [items, setItems] = useState<NovedadRow[]>([]);
  const [loading, setLoading] = useState(true);

  const isAdmin =
    normalizeRol(currentUser) === 'admin' || Boolean(currentUser?.is_superuser);

  const loadData = useCallback(async () => {
    try {
      setLoading(true);
      const data = await listNovedadesAdmin();
      setItems(data.map(toRow));
    } catch {
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, []);

  if (!isAdmin) {
    return (
      <Box>
        <Alert severity="error">
          No tiene permisos para gestionar novedades. Solo administradores.
        </Alert>
      </Box>
    );
  }

  return (
    <CatalogoBase<NovedadRow>
      title="Novedades"
      items={items}
      loading={loading}
      onLoad={loadData}
      onCreate={async (data) => {
        const created = await createNovedad({
          titulo: String(data.nombre ?? ''),
          cuerpo: String(data.descripcion ?? ''),
          fecha: fechaApi(data.fecha),
          activo: data.activo !== false,
          audiencia: (data.audiencia as Novedad['audiencia']) || 'all',
          orden: Number(data.orden ?? 0) || 0,
        });
        return toRow(created);
      }}
      onUpdate={async (id, data) => {
        const updated = await updateNovedad(id, {
          titulo: data.nombre != null ? String(data.nombre) : undefined,
          cuerpo: data.descripcion != null ? String(data.descripcion) : undefined,
          fecha: data.fecha !== undefined ? fechaApi(data.fecha) : undefined,
          activo: data.activo,
          audiencia: data.audiencia as Novedad['audiencia'] | undefined,
          orden: data.orden != null && String(data.orden).trim() !== '' ? Number(data.orden) || 0 : 0,
        });
        return toRow(updated);
      }}
      onDelete={deleteNovedad}
      searchFields={['nombre', 'descripcion', 'audiencia']}
      fields={[
        { key: 'nombre', label: 'Título', type: 'text', required: true },
        { key: 'descripcion', label: 'Texto', type: 'textarea', required: true },
        { key: 'fecha', label: 'Fecha', type: 'date' },
        {
          key: 'audiencia',
          label: 'Audiencia',
          type: 'select',
          required: true,
          options: AUDIENCIA_OPTIONS,
          defaultValue: 'all',
        },
        { key: 'orden', label: 'Orden', type: 'number', defaultValue: 0 },
        { key: 'activo', label: 'Activo', type: 'text', defaultValue: true },
      ]}
    />
  );
};

export default NovedadesAdmin;
