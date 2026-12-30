import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  CircularProgress,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  Stack,
  Tab,
  Tabs,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from '@mui/material';
import toast from 'react-hot-toast';
import PageHeader from '../../../components/common/PageHeader';
import { tableSurfaceSx } from '../../../components/common/pageLayoutSx';
import { limsPillTabsSx } from '../../../components/lims/limsListadoSx';
import {
  createConsumoInsumoExamen,
  createInsumoLab,
  createLoteInsumo,
  deleteConsumoInsumoExamen,
  deleteInsumoLab,
  deleteLoteInsumo,
  getInventarioAlertas,
  listConsumosInsumoExamen,
  listEquiposQc,
  listInsumosLab,
  listLotesInsumo,
  listMovimientosStock,
  listTiposExamenLims,
  patchConsumoInsumoExamen,
  patchInsumoLab,
  patchLoteInsumo,
  type ConsumoInsumoExamen,
  type EquipoAnalizador,
  type InsumoLab,
  type InventarioAlertas,
  type LoteInsumo,
  type MovimientoStock,
} from '../../../services/limsApi';
import type { LimsTipoExamen } from '../../../types/lims';
import { getSafeApiErrorMessage, isProtectedDeleteError } from '../../../utils/apiError';
import { formatFechaHoraDisplay } from '../../../utils/dateFieldFormat';
import {
  admiteDeterminacionesPorEnvase,
  estadoCatalogoDisplay,
  existenciaDisplay,
  faltaDeterminacionesPorEnvase,
  filterReactivosPorEquipo,
  labelTipoInsumoVista,
  opcionesUnidad,
  refComercialDisplay,
  resumenReactivosVista,
} from './inventarioReactivosView';
import {
  filterConsumosBusqueda,
  filterInsumosBusqueda,
  filterLotesBusqueda,
  filterMovimientosBusqueda,
  filterPedidosBusqueda,
  filterReactivosBusqueda,
  matchesSearch,
} from './inventarioSearch';
import { confirmar } from '../../../components/common/ConfirmDialog';

/** Tablas anchas (13 columnas): scroll horizontal dentro del contenedor, nunca de la página. */
const inventarioTableWrapSx = {
  ...tableSurfaceSx,
  overflowX: 'auto',
  border: 1,
  borderColor: 'divider',
} as const;

type ProductoTipo = InsumoLab['tipo'];

const UNIDADES_COMUNES = ['cartucho', 'caja', 'pack', 'kit', 'test', 'ml'] as const;

const emptyReactivoForm = {
  codigo: '',
  nombre: '',
  unidad: 'cartucho',
  stock_min: '10',
  proveedor: '',
  ref_comercial: '',
  determinaciones_por_envase: '',
  composicion: '' as InsumoLab['composicion'],
  canal_analizador: '' as InsumoLab['canal_analizador'],
  equipo: '',
};

const emptyLoteForm = {
  producto: '',
  codigo_lote: '',
  cantidad: '',
  determinaciones_usadas: '',
  fecha_vencimiento: '',
};

const emptyInsumoForm = {
  codigo: '',
  nombre: '',
  tipo: 'TUBO' as Exclude<ProductoTipo, 'REACTIVO'>,
  unidad: 'tubo',
  stock_min: '20',
  proveedor: '',
};

const labelComposicion = (c: string) => {
  if (c === 'SOLO_A') return 'Solo A';
  if (c === 'A_B') return 'A+B';
  if (c === 'OTRO') return 'Otro';
  return '—';
};

const labelCanal = (c: string) => {
  if (c === 'DEDICADO') return 'Dedicada';
  if (c === 'ABIERTO') return 'Abierta';
  return '—';
};

/**
 * Inventario LIMS
 * - Reactivos: químicos/kits (se descuentan al cargar resultados).
 * - Insumos: tubos, medios, otros.
 * - Consumo por ensayo: qué reactivo baja cada determinación.
 */
const InventarioPage: React.FC = () => {
  const [tab, setTab] = useState(0);
  const [productos, setProductos] = useState<InsumoLab[]>([]);
  const [lotes, setLotes] = useState<LoteInsumo[]>([]);
  const [movimientos, setMovimientos] = useState<MovimientoStock[]>([]);
  const [consumos, setConsumos] = useState<ConsumoInsumoExamen[]>([]);
  const [examenes, setExamenes] = useState<LimsTipoExamen[]>([]);
  const [equipos, setEquipos] = useState<EquipoAnalizador[]>([]);
  const [alertas, setAlertas] = useState<InventarioAlertas | null>(null);
  const [loading, setLoading] = useState(true);
  const [filtroEquipo, setFiltroEquipo] = useState('');
  /** Filtro de lista Reactivos (solo UI; no recarga API). */
  const [filtroEquipoReactivos, setFiltroEquipoReactivos] = useState('');
  const [examenId, setExamenId] = useState('');
  const [qReactivos, setQReactivos] = useState('');
  const [qInsumos, setQInsumos] = useState('');
  const [qLotes, setQLotes] = useState('');
  const [qConsumos, setQConsumos] = useState('');
  const [qMovimientos, setQMovimientos] = useState('');
  const [qPedidos, setQPedidos] = useState('');

  const [reactivoForm, setReactivoForm] = useState(emptyReactivoForm);
  const [insumoForm, setInsumoForm] = useState(emptyInsumoForm);
  const [loteForm, setLoteForm] = useState(emptyLoteForm);
  const [consumoForm, setConsumoForm] = useState({
    reactivo: '',
    cantidad: '1',
    etiqueta: '',
  });
  const [editingReactivoId, setEditingReactivoId] = useState<number | null>(null);
  const [editingInsumoId, setEditingInsumoId] = useState<number | null>(null);
  const [editingLoteId, setEditingLoteId] = useState<number | null>(null);
  const [editingConsumoId, setEditingConsumoId] = useState<number | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [i, l, m, a, c, ex, eq] = await Promise.all([
        listInsumosLab({ activo: true }),
        listLotesInsumo(),
        listMovimientosStock(),
        getInventarioAlertas(),
        listConsumosInsumoExamen({
          equipo: filtroEquipo || undefined,
          activo: true,
        }),
        listTiposExamenLims({ activo: true }),
        listEquiposQc(),
      ]);
      setProductos(i);
      setLotes(l.filter((x) => x.activo));
      setMovimientos(m);
      setAlertas(a);
      setConsumos(c);
      setExamenes(ex);
      setEquipos(eq.filter((e) => e.activo));
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'Error cargando inventario'));
    } finally {
      setLoading(false);
    }
  }, [filtroEquipo]);

  useEffect(() => {
    load();
  }, [load]);

  const reactivos = useMemo(() => {
    const porEquipo = filterReactivosPorEquipo(productos, filtroEquipoReactivos);
    return filterReactivosBusqueda(porEquipo, qReactivos);
  }, [productos, filtroEquipoReactivos, qReactivos]);
  const insumos = useMemo(() => {
    const base = productos.filter((p) => p.tipo !== 'REACTIVO');
    return filterInsumosBusqueda(base, qInsumos);
  }, [productos, qInsumos]);
  const resumenReactivos = useMemo(() => resumenReactivosVista(reactivos), [reactivos]);
  /** Todos los reactivos (sin filtro de búsqueda) para el selector de lotes. */
  const reactivosTodos = useMemo(
    () => filterReactivosPorEquipo(productos, ''),
    [productos]
  );
  const lotesVisibles = useMemo(() => filterLotesBusqueda(lotes, qLotes), [lotes, qLotes]);
  const movimientosVisibles = useMemo(
    () => filterMovimientosBusqueda(movimientos, qMovimientos),
    [movimientos, qMovimientos]
  );

  const examenesFiltrados = useMemo(() => {
    let list = examenes;
    if (filtroEquipo) {
      list = list.filter((e) => e.equipo_analizador_codigo === filtroEquipo);
    }
    return list.slice().sort((a, b) => a.codigo.localeCompare(b.codigo));
  }, [examenes, filtroEquipo]);

  const consumosVisibles = useMemo(() => {
    let list = consumos;
    if (examenId) {
      const id = Number(examenId);
      list = list.filter((c) => c.tipo_examen === id);
    }
    return filterConsumosBusqueda(list, qConsumos);
  }, [consumos, examenId, qConsumos]);

  const pedidosReactivos = useMemo(() => {
    const base = (alertas?.pedidos || []).filter((p) => p.tipo === 'REACTIVO');
    return filterPedidosBusqueda(base, qPedidos);
  }, [alertas, qPedidos]);
  const pedidosInsumos = useMemo(() => {
    const base = (alertas?.pedidos || []).filter((p) => p.tipo !== 'REACTIVO');
    return filterPedidosBusqueda(base, qPedidos);
  }, [alertas, qPedidos]);
  /** Insumos sin filtro de búsqueda (selectores de alta). */
  const insumosTodos = useMemo(
    () => productos.filter((p) => p.tipo !== 'REACTIVO'),
    [productos]
  );

  const productoLote = useMemo(
    () => productos.find((p) => String(p.id) === loteForm.producto),
    [productos, loteForm.producto]
  );

  const submitReactivo = async () => {
    if (
      faltaDeterminacionesPorEnvase(reactivoForm.unidad, reactivoForm.determinaciones_por_envase)
    ) {
      toast.error(`Completá cuántas determinaciones rinde cada ${reactivoForm.unidad}`);
      return;
    }
    try {
      const body = {
        codigo: reactivoForm.codigo.trim(),
        nombre: reactivoForm.nombre.trim(),
        tipo: 'REACTIVO' as const,
        unidad: reactivoForm.unidad.trim() || 'u',
        stock_min: Number(reactivoForm.stock_min) || 0,
        proveedor: reactivoForm.proveedor.trim(),
        ref_comercial: reactivoForm.ref_comercial.trim(),
        determinaciones_por_envase:
          admiteDeterminacionesPorEnvase(reactivoForm.unidad) &&
          reactivoForm.determinaciones_por_envase
            ? Number(reactivoForm.determinaciones_por_envase)
            : null,
        composicion: reactivoForm.composicion,
        canal_analizador: reactivoForm.canal_analizador,
        equipo: reactivoForm.equipo ? Number(reactivoForm.equipo) : null,
        activo: true,
      };
      if (editingReactivoId) {
        await patchInsumoLab(editingReactivoId, body);
        toast.success('Reactivo actualizado');
      } else {
        await createInsumoLab(body);
        toast.success('Reactivo creado');
      }
      setReactivoForm(emptyReactivoForm);
      setEditingReactivoId(null);
      load();
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'No se pudo guardar el reactivo'));
    }
  };

  const submitInsumo = async () => {
    try {
      const body = {
        codigo: insumoForm.codigo.trim(),
        nombre: insumoForm.nombre.trim(),
        tipo: insumoForm.tipo,
        unidad: insumoForm.unidad.trim() || 'u',
        stock_min: Number(insumoForm.stock_min) || 0,
        proveedor: insumoForm.proveedor.trim(),
        activo: true,
      };
      if (editingInsumoId) {
        await patchInsumoLab(editingInsumoId, body);
        toast.success('Insumo actualizado');
      } else {
        await createInsumoLab(body);
        toast.success('Insumo creado');
      }
      setInsumoForm(emptyInsumoForm);
      setEditingInsumoId(null);
      load();
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'No se pudo guardar el insumo'));
    }
  };

  const submitLote = async () => {
    const cantidad = Number(loteForm.cantidad) || 0;
    if (!loteForm.producto || !loteForm.codigo_lote.trim() || cantidad <= 0) {
      toast.error('Completá producto, lote y cantidad');
      return;
    }
    try {
      const body = {
        insumo: Number(loteForm.producto),
        codigo_lote: loteForm.codigo_lote.trim(),
        cantidad,
        fecha_vencimiento: loteForm.fecha_vencimiento || null,
      };
      if (editingLoteId) {
        // Solo si se corrigió a mano: la carga de resultados lo mueve mientras se edita.
        const usadas = Number(loteForm.determinaciones_usadas) || 0;
        const original = lotes.find((l) => l.id === editingLoteId)?.determinaciones_usadas ?? 0;
        await patchLoteInsumo(editingLoteId, {
          ...body,
          ...(productoLote?.determinaciones_por_envase && usadas !== original
            ? { determinaciones_usadas: usadas }
            : {}),
        });
        toast.success('Lote actualizado');
      } else {
        await createLoteInsumo(body);
        toast.success('Lote cargado');
      }
      setLoteForm(emptyLoteForm);
      setEditingLoteId(null);
      load();
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'No se pudo guardar el lote'));
    }
  };

  const submitConsumo = async () => {
    if (!examenId || !consumoForm.reactivo) {
      toast.error('Elegí el ensayo y el reactivo a descontar');
      return;
    }
    const reactivo = productos.find((p) => String(p.id) === consumoForm.reactivo);
    if (
      reactivo &&
      faltaDeterminacionesPorEnvase(reactivo.unidad, reactivo.determinaciones_por_envase)
    ) {
      toast.error(`Antes de vincular ${reactivo.codigo}, cargale “Det. / envase” en Reactivos`);
      return;
    }
    try {
      if (editingConsumoId) {
        await patchConsumoInsumoExamen(editingConsumoId, {
          tipo_examen: Number(examenId),
          insumo: Number(consumoForm.reactivo),
          cantidad_por_determinacion: Number(consumoForm.cantidad) || 1,
          rol: consumoForm.etiqueta.trim(),
        });
        toast.success('Consumo actualizado');
      } else {
        await createConsumoInsumoExamen({
          tipo_examen: Number(examenId),
          insumo: Number(consumoForm.reactivo),
          cantidad_por_determinacion: Number(consumoForm.cantidad) || 1,
          rol: consumoForm.etiqueta.trim(),
          activo: true,
        });
        toast.success('Consumo vinculado al ensayo');
      }
      setConsumoForm({ reactivo: '', cantidad: '1', etiqueta: '' });
      setEditingConsumoId(null);
      load();
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'No se pudo guardar'));
    }
  };

  const deleteWithFallback = async (
    label: string,
    doDelete: () => Promise<unknown>,
    doDeactivate?: () => Promise<unknown>
  ) => {
    if (!(await confirmar(`¿Eliminar ${label}?`, { peligro: true, confirmarLabel: 'Eliminar' }))) return;
    try {
      await doDelete();
      toast.success('Eliminado');
      load();
    } catch (e) {
      if (doDeactivate && isProtectedDeleteError(e)) {
        if (
          await confirmar('No se puede borrar porque tiene registros relacionados. ¿Desactivar en su lugar?', { confirmarLabel: 'Desactivar' })
        ) {
          try {
            await doDeactivate();
            toast.success('Desactivado');
            load();
          } catch (e2) {
            toast.error(getSafeApiErrorMessage(e2, 'No se pudo desactivar'));
          }
        }
        return;
      }
      toast.error(getSafeApiErrorMessage(e, 'No se pudo eliminar'));
    }
  };

  const quitarConsumo = async (id: number) => {
    if (!(await confirmar('¿Quitar este vínculo de consumo?', { peligro: true, confirmarLabel: 'Quitar' }))) return;
    try {
      await deleteConsumoInsumoExamen(id);
      toast.success('Vínculo quitado');
      if (editingConsumoId === id) {
        setEditingConsumoId(null);
        setConsumoForm({ reactivo: '', cantidad: '1', etiqueta: '' });
      }
      load();
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'No se pudo quitar'));
    }
  };

  const startEditReactivo = (r: InsumoLab) => {
    setEditingReactivoId(r.id);
    setReactivoForm({
      codigo: r.codigo,
      nombre: r.nombre,
      unidad: r.unidad || 'cartucho',
      stock_min: String(r.stock_min ?? 0),
      proveedor: r.proveedor || '',
      ref_comercial: r.ref_comercial || '',
      determinaciones_por_envase:
        r.determinaciones_por_envase != null ? String(r.determinaciones_por_envase) : '',
      composicion: r.composicion || '',
      canal_analizador: r.canal_analizador || '',
      equipo: r.equipo != null ? String(r.equipo) : '',
    });
  };

  const startEditInsumo = (i: InsumoLab) => {
    setEditingInsumoId(i.id);
    setInsumoForm({
      codigo: i.codigo,
      nombre: i.nombre,
      tipo: (i.tipo === 'REACTIVO' ? 'TUBO' : i.tipo) as typeof emptyInsumoForm.tipo,
      unidad: i.unidad || 'tubo',
      stock_min: String(i.stock_min ?? 0),
      proveedor: i.proveedor || '',
    });
  };

  const startEditLote = (l: LoteInsumo) => {
    setEditingLoteId(l.id);
    setLoteForm({
      producto: String(l.insumo),
      codigo_lote: l.codigo_lote,
      cantidad: String(l.cantidad),
      determinaciones_usadas: String(l.determinaciones_usadas ?? 0),
      fecha_vencimiento: l.fecha_vencimiento || '',
    });
  };

  const startEditConsumo = (c: ConsumoInsumoExamen) => {
    setEditingConsumoId(c.id);
    setExamenId(String(c.tipo_examen));
    setConsumoForm({
      reactivo: String(c.insumo),
      cantidad: String(c.cantidad_por_determinacion),
      etiqueta: c.rol || '',
    });
  };

  return (
    <Box data-demo="page-lims-inventario" sx={{ maxWidth: 1200, minWidth: 0 }}>
      <PageHeader
        titulo="Inventario de laboratorio"
        contexto={
          <>
            Reactivos e insumos por equipo. Un producto catalogado no implica existencia usable: el
            stock se carga por lote. Los vínculos de consumo por ensayo (si existen) descuentan al
            cargar el primer resultado.
          </>
        }
      />

      <Box sx={{ mb: 2, minWidth: 0, borderBottom: 1, borderColor: 'divider', pb: 0.75 }}>
      <Tabs
        value={tab}
        onChange={(_e, v) => setTab(v)}
        sx={limsPillTabsSx}
        variant="scrollable"
        scrollButtons="auto"
        allowScrollButtonsMobile
        aria-label="Secciones de inventario"
      >
        <Tab label="Reactivos" />
        <Tab label="Insumos" />
        <Tab label="Lotes" />
        <Tab label="Consumo por ensayo" />
        <Tab label="Movimientos" />
        <Tab label="Pedidos / alertas" />
      </Tabs>
      </Box>
      {loading && <CircularProgress size={24} sx={{ mb: 2 }} />}

      {tab === 0 && (
        <Box>
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={1}
            sx={{ mb: 1.5 }}
            alignItems={{ sm: 'center' }}
            flexWrap="wrap"
            useFlexGap
          >
            <FormControl size="small" sx={{ minWidth: 180 }}>
              <InputLabel id="filtro-equipo-reactivos-label">Filtrar por equipo</InputLabel>
              <Select
                labelId="filtro-equipo-reactivos-label"
                label="Filtrar por equipo"
                value={filtroEquipoReactivos}
                onChange={(e) => setFiltroEquipoReactivos(e.target.value)}
                inputProps={{ 'aria-label': 'Filtrar reactivos por equipo' }}
              >
                <MenuItem value="">Todos los equipos</MenuItem>
                {equipos.map((eq) => (
                  <MenuItem key={eq.id} value={eq.codigo}>
                    {eq.codigo}
                    {eq.nombre ? ` — ${eq.nombre}` : ''}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            <TextField
              size="small"
              label="Buscar"
              placeholder="Código, REF, nombre…"
              value={qReactivos}
              onChange={(e) => setQReactivos(e.target.value)}
              sx={{ minWidth: 220 }}
              inputProps={{ 'aria-label': 'Buscar reactivos' }}
            />
            <Typography variant="body2" color="text.secondary">
              {resumenReactivos.total} reactivo{resumenReactivos.total === 1 ? '' : 's'}
              {filtroEquipoReactivos ? ` · equipo ${filtroEquipoReactivos}` : ''}
              {' · '}
              {resumenReactivos.sinRef} sin REF
              {' · '}
              {resumenReactivos.sinExistencia} sin existencia
            </Typography>
          </Stack>

          <Alert severity="info" sx={{ mb: 1.5 }}>
            Catalogado ≠ disponible. La columna Existencia refleja lotes cargados; stock 0 no
            habilita uso operativo. Las correspondencias LIS (p. ej. W216×3, 1008161×2) aún no
            tienen contrato de API informativo: se consultan en la matriz documental, no aquí.
          </Alert>

          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            <strong>Unidad</strong>: en qué contás el stock. <strong>Det. / envase</strong>: cuántas
            determinaciones rinde cada cartucho, caja, pack o kit (ej. caja de 60 tests: 60); con ese
            dato cada resultado descuenta de a una. Es obligatorio, salvo en test (unidades sueltas) y
            ml.
          </Typography>

          <Stack spacing={1.5} sx={{ mb: 2 }}>
            <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} flexWrap="wrap" useFlexGap>
              <TextField
                size="small"
                label="Código"
                value={reactivoForm.codigo}
                onChange={(e) => setReactivoForm((p) => ({ ...p, codigo: e.target.value }))}
                sx={{ width: 130 }}
              />
              <TextField
                size="small"
                label="REF comercial"
                value={reactivoForm.ref_comercial}
                onChange={(e) => setReactivoForm((p) => ({ ...p, ref_comercial: e.target.value }))}
                sx={{ width: 140 }}
                placeholder="ej. 1008149"
              />
              <TextField
                size="small"
                label="Nombre"
                value={reactivoForm.nombre}
                onChange={(e) => setReactivoForm((p) => ({ ...p, nombre: e.target.value }))}
                sx={{ flex: 1, minWidth: 180 }}
              />
              <FormControl size="small" sx={{ width: 130 }}>
                <InputLabel>Unidad</InputLabel>
                <Select
                  label="Unidad"
                  value={reactivoForm.unidad}
                  onChange={(e) => setReactivoForm((p) => ({ ...p, unidad: e.target.value }))}
                >
                  {opcionesUnidad(UNIDADES_COMUNES, reactivoForm.unidad).map((u) => (
                    <MenuItem key={u} value={u}>
                      {u}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
              <TextField
                size="small"
                label="Det. / envase"
                type="number"
                required={admiteDeterminacionesPorEnvase(reactivoForm.unidad)}
                disabled={!admiteDeterminacionesPorEnvase(reactivoForm.unidad)}
                value={
                  admiteDeterminacionesPorEnvase(reactivoForm.unidad)
                    ? reactivoForm.determinaciones_por_envase
                    : ''
                }
                onChange={(e) =>
                  setReactivoForm((p) => ({ ...p, determinaciones_por_envase: e.target.value }))
                }
                sx={{ width: 130 }}
                placeholder="ej. 200"
                inputProps={{ min: 1, step: 1, 'aria-label': 'Determinaciones por envase' }}
              />
              <TextField
                size="small"
                label="Stock mín."
                type="number"
                value={reactivoForm.stock_min}
                onChange={(e) => setReactivoForm((p) => ({ ...p, stock_min: e.target.value }))}
                sx={{ width: 100 }}
              />
            </Stack>
            <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} flexWrap="wrap" useFlexGap>
              <FormControl size="small" sx={{ minWidth: 160 }}>
                <InputLabel>Contenido</InputLabel>
                <Select
                  label="Contenido"
                  value={reactivoForm.composicion}
                  onChange={(e) =>
                    setReactivoForm((p) => ({
                      ...p,
                      composicion: e.target.value as InsumoLab['composicion'],
                    }))
                  }
                >
                  <MenuItem value="">—</MenuItem>
                  <MenuItem value="SOLO_A">Solo A</MenuItem>
                  <MenuItem value="A_B">A+B mismo envase</MenuItem>
                  <MenuItem value="OTRO">Otro</MenuItem>
                </Select>
              </FormControl>
              <FormControl size="small" sx={{ minWidth: 140 }}>
                <InputLabel>Línea</InputLabel>
                <Select
                  label="Línea"
                  value={reactivoForm.canal_analizador}
                  onChange={(e) =>
                    setReactivoForm((p) => ({
                      ...p,
                      canal_analizador: e.target.value as InsumoLab['canal_analizador'],
                    }))
                  }
                >
                  <MenuItem value="">—</MenuItem>
                  <MenuItem value="DEDICADO">Dedicada</MenuItem>
                  <MenuItem value="ABIERTO">Abierta</MenuItem>
                </Select>
              </FormControl>
              <FormControl size="small" sx={{ minWidth: 140 }}>
                <InputLabel>Equipo</InputLabel>
                <Select
                  label="Equipo"
                  value={reactivoForm.equipo}
                  onChange={(e) => setReactivoForm((p) => ({ ...p, equipo: e.target.value }))}
                >
                  <MenuItem value="">—</MenuItem>
                  {equipos.map((eq) => (
                    <MenuItem key={eq.id} value={String(eq.id)}>
                      {eq.codigo}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
              <TextField
                size="small"
                label="Proveedor"
                value={reactivoForm.proveedor}
                onChange={(e) => setReactivoForm((p) => ({ ...p, proveedor: e.target.value }))}
                sx={{ minWidth: 160 }}
              />
              <Button variant="contained" onClick={submitReactivo}>
                {editingReactivoId ? 'Guardar' : 'Alta reactivo'}
              </Button>
              {editingReactivoId && (
                <Button
                  variant="outlined"
                  onClick={() => {
                    setEditingReactivoId(null);
                    setReactivoForm(emptyReactivoForm);
                  }}
                >
                  Cancelar
                </Button>
              )}
            </Stack>
          </Stack>

          <TableContainer sx={inventarioTableWrapSx}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Código interno</TableCell>
                <TableCell>REF comercial</TableCell>
                <TableCell>Nombre comercial</TableCell>
                <TableCell>Tipo</TableCell>
                <TableCell>Equipo</TableCell>
                <TableCell>Catálogo</TableCell>
                <TableCell align="right">Existencia</TableCell>
                <TableCell>Unidad</TableCell>
                <TableCell align="right">Det./env.</TableCell>
                <TableCell>Contenido</TableCell>
                <TableCell>Línea</TableCell>
                <TableCell align="right">Mín.</TableCell>
                <TableCell align="right">Acciones</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {reactivos.map((r) => {
                const refInfo = refComercialDisplay(r.ref_comercial);
                const exist = existenciaDisplay(
                  r.stock_actual,
                  r.unidad,
                  r.determinaciones_disponibles
                );
                return (
                  <TableRow key={r.id}>
                    <TableCell>{r.codigo}</TableCell>
                    <TableCell>
                      <Typography
                        component="span"
                        variant="body2"
                        color={refInfo.pendiente ? 'warning.main' : 'text.primary'}
                        fontWeight={refInfo.pendiente ? 600 : 400}
                      >
                        {refInfo.text}
                      </Typography>
                    </TableCell>
                    <TableCell>{r.nombre}</TableCell>
                    <TableCell>{labelTipoInsumoVista(r.tipo)}</TableCell>
                    <TableCell>{r.equipo_codigo || '—'}</TableCell>
                    <TableCell>{estadoCatalogoDisplay()}</TableCell>
                    <TableCell align="right">
                      <Typography
                        component="span"
                        variant="body2"
                        color={exist.sinExistencia ? 'text.secondary' : 'text.primary'}
                        fontWeight={exist.sinExistencia ? 600 : 400}
                      >
                        {exist.text}
                      </Typography>
                    </TableCell>
                    <TableCell>{r.unidad}</TableCell>
                    <TableCell align="right">
                      {faltaDeterminacionesPorEnvase(r.unidad, r.determinaciones_por_envase) ? (
                        <Typography
                          component="span"
                          variant="body2"
                          color="warning.main"
                          fontWeight={600}
                        >
                          Falta
                        </Typography>
                      ) : (
                        r.determinaciones_por_envase ?? '—'
                      )}
                    </TableCell>
                    <TableCell>{labelComposicion(r.composicion)}</TableCell>
                    <TableCell>{labelCanal(r.canal_analizador)}</TableCell>
                    <TableCell align="right">{r.stock_min}</TableCell>
                    <TableCell align="right">
                      <Button size="small" onClick={() => startEditReactivo(r)}>
                        Editar
                      </Button>
                      <Button
                        size="small"
                        color="error"
                        onClick={() =>
                          void deleteWithFallback(
                            `reactivo ${r.codigo}`,
                            () => deleteInsumoLab(r.id),
                            () => patchInsumoLab(r.id, { activo: false })
                          )
                        }
                      >
                        Eliminar
                      </Button>
                    </TableCell>
                  </TableRow>
                );
              })}
              {reactivos.length === 0 && (
                <TableRow>
                  <TableCell colSpan={13}>
                    <Typography variant="body2" color="text.secondary">
                      {filtroEquipoReactivos
                        ? `Sin reactivos asociados al equipo ${filtroEquipoReactivos}.`
                        : 'Sin reactivos aún.'}
                    </Typography>
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
          </TableContainer>
        </Box>
      )}

      {tab === 1 && (
        <Box>
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={1}
            sx={{ mb: 2 }}
            flexWrap="wrap"
            useFlexGap
          >
            <TextField
              size="small"
              label="Código"
              value={insumoForm.codigo}
              onChange={(e) => setInsumoForm((p) => ({ ...p, codigo: e.target.value }))}
            />
            <TextField
              size="small"
              label="Nombre"
              value={insumoForm.nombre}
              onChange={(e) => setInsumoForm((p) => ({ ...p, nombre: e.target.value }))}
              sx={{ minWidth: 180 }}
            />
            <FormControl size="small" sx={{ minWidth: 160 }}>
              <InputLabel>Tipo</InputLabel>
              <Select
                label="Tipo"
                value={insumoForm.tipo}
                onChange={(e) =>
                  setInsumoForm((p) => ({
                    ...p,
                    tipo: e.target.value as typeof p.tipo,
                    unidad:
                      e.target.value === 'TUBO'
                        ? 'tubo'
                        : e.target.value === 'MEDIO'
                          ? 'placa'
                          : p.unidad,
                  }))
                }
              >
                <MenuItem value="TUBO">Tubo</MenuItem>
                <MenuItem value="MEDIO">Medio</MenuItem>
                <MenuItem value="OTRO">Otro</MenuItem>
              </Select>
            </FormControl>
            <TextField
              size="small"
              label="Unidad"
              value={insumoForm.unidad}
              onChange={(e) => setInsumoForm((p) => ({ ...p, unidad: e.target.value }))}
              sx={{ width: 100 }}
            />
            <TextField
              size="small"
              label="Stock mín."
              type="number"
              value={insumoForm.stock_min}
              onChange={(e) => setInsumoForm((p) => ({ ...p, stock_min: e.target.value }))}
              sx={{ width: 100 }}
            />
            <TextField
              size="small"
              label="Proveedor"
              value={insumoForm.proveedor}
              onChange={(e) => setInsumoForm((p) => ({ ...p, proveedor: e.target.value }))}
            />
            <Button variant="contained" onClick={submitInsumo}>
              {editingInsumoId ? 'Guardar' : 'Alta insumo'}
            </Button>
            {editingInsumoId && (
              <Button
                variant="outlined"
                onClick={() => {
                  setEditingInsumoId(null);
                  setInsumoForm(emptyInsumoForm);
                }}
              >
                Cancelar
              </Button>
            )}
          </Stack>
          <TextField
            size="small"
            label="Buscar"
            placeholder="Código o nombre…"
            value={qInsumos}
            onChange={(e) => setQInsumos(e.target.value)}
            sx={{ mb: 1.5, minWidth: 240, maxWidth: 360 }}
            inputProps={{ 'aria-label': 'Buscar insumos' }}
          />
          <TableContainer sx={inventarioTableWrapSx}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Código</TableCell>
                <TableCell>Nombre</TableCell>
                <TableCell>Tipo</TableCell>
                <TableCell>Unidad</TableCell>
                <TableCell align="right">Stock</TableCell>
                <TableCell align="right">Mín.</TableCell>
                <TableCell align="right">Acciones</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {insumos.map((i) => (
                <TableRow key={i.id}>
                  <TableCell>{i.codigo}</TableCell>
                  <TableCell>{i.nombre}</TableCell>
                  <TableCell>{labelTipoInsumoVista(i.tipo)}</TableCell>
                  <TableCell>{i.unidad}</TableCell>
                  <TableCell align="right">{i.stock_actual}</TableCell>
                  <TableCell align="right">{i.stock_min}</TableCell>
                  <TableCell align="right">
                    <Button size="small" onClick={() => startEditInsumo(i)}>
                      Editar
                    </Button>
                    <Button
                      size="small"
                      color="error"
                      onClick={() =>
                        void deleteWithFallback(
                          `insumo ${i.codigo}`,
                          () => deleteInsumoLab(i.id),
                          () => patchInsumoLab(i.id, { activo: false })
                        )
                      }
                    >
                      Eliminar
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          </TableContainer>
        </Box>
      )}

      {tab === 2 && (
        <Box>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            Cantidad en la unidad del producto (cartuchos, ml, tests…).
            {productoLote
              ? ` Seleccionado: ${productoLote.codigo} → unidad “${productoLote.unidad}”.`
              : ''}
            {productoLote?.determinaciones_por_envase
              ? ` Cada envase rinde ${productoLote.determinaciones_por_envase} determinaciones${
                  Number(loteForm.cantidad) > 0
                    ? `: ${Number(loteForm.cantidad) * productoLote.determinaciones_por_envase} en total`
                    : ''
                }.`
              : ''}
          </Typography>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ mb: 2 }} flexWrap="wrap" useFlexGap>
            <FormControl size="small" sx={{ minWidth: 260 }}>
              <InputLabel>Producto</InputLabel>
              <Select
                label="Producto"
                value={loteForm.producto}
                onChange={(e) => setLoteForm((p) => ({ ...p, producto: e.target.value }))}
              >
                <MenuItem disabled value="">
                  — Reactivos —
                </MenuItem>
                {reactivosTodos.map((r) => (
                  <MenuItem key={r.id} value={String(r.id)}>
                    {r.codigo} ({r.unidad})
                  </MenuItem>
                ))}
                <MenuItem disabled value=" ">
                  — Insumos —
                </MenuItem>
                {insumosTodos.map((i) => (
                  <MenuItem key={i.id} value={String(i.id)}>
                    {i.codigo} ({i.unidad})
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            <TextField
              size="small"
              label="Lote"
              value={loteForm.codigo_lote}
              onChange={(e) => setLoteForm((p) => ({ ...p, codigo_lote: e.target.value }))}
            />
            <TextField
              size="small"
              label={productoLote ? `Cantidad (${productoLote.unidad})` : 'Cantidad'}
              type="number"
              value={loteForm.cantidad}
              onChange={(e) => setLoteForm((p) => ({ ...p, cantidad: e.target.value }))}
              sx={{ width: 140 }}
            />
            {editingLoteId && productoLote?.determinaciones_por_envase ? (
              <TextField
                size="small"
                label="Det. usadas (envase abierto)"
                type="number"
                value={loteForm.determinaciones_usadas}
                onChange={(e) =>
                  setLoteForm((p) => ({ ...p, determinaciones_usadas: e.target.value }))
                }
                inputProps={{ min: 0, max: productoLote.determinaciones_por_envase - 1 }}
                sx={{ width: 220 }}
              />
            ) : null}
            <TextField
              size="small"
              type="date"
              label="Vence"
              InputLabelProps={{ shrink: true }}
              value={loteForm.fecha_vencimiento}
              onChange={(e) => setLoteForm((p) => ({ ...p, fecha_vencimiento: e.target.value }))}
            />
            <Button variant="contained" onClick={submitLote}>
              {editingLoteId ? 'Guardar lote' : 'Cargar lote'}
            </Button>
            {editingLoteId && (
              <Button
                variant="outlined"
                onClick={() => {
                  setEditingLoteId(null);
                  setLoteForm(emptyLoteForm);
                }}
              >
                Cancelar
              </Button>
            )}
          </Stack>
          <TextField
            size="small"
            label="Buscar"
            placeholder="Producto o lote…"
            value={qLotes}
            onChange={(e) => setQLotes(e.target.value)}
            sx={{ mb: 1.5, minWidth: 240, maxWidth: 360 }}
            inputProps={{ 'aria-label': 'Buscar lotes' }}
          />
          <TableContainer sx={inventarioTableWrapSx}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Producto</TableCell>
                <TableCell>Lote</TableCell>
                <TableCell align="right">Cantidad</TableCell>
                <TableCell>Vence</TableCell>
                <TableCell align="right">Acciones</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {lotesVisibles.map((l) => (
                <TableRow key={l.id}>
                  <TableCell>
                    {l.insumo_codigo} — {l.insumo_nombre}
                  </TableCell>
                  <TableCell>{l.codigo_lote}</TableCell>
                  <TableCell align="right">
                    {l.cantidad}
                    {l.determinaciones_disponibles != null
                      ? ` (${l.determinaciones_disponibles} det.)`
                      : ''}
                  </TableCell>
                  <TableCell>{l.fecha_vencimiento || '—'}</TableCell>
                  <TableCell align="right">
                    <Button size="small" onClick={() => startEditLote(l)}>
                      Editar
                    </Button>
                    <Button
                      size="small"
                      color="error"
                      onClick={() =>
                        void deleteWithFallback(
                          `lote ${l.codigo_lote}`,
                          () => deleteLoteInsumo(l.id),
                          () => patchLoteInsumo(l.id, { activo: false })
                        )
                      }
                    >
                      Eliminar
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          </TableContainer>
        </Box>
      )}

      {tab === 3 && (
        <Box>
          <Alert severity="info" sx={{ mb: 2 }}>
            Definí qué reactivo se descuenta al cargar el resultado de cada ensayo. Si el reactivo
            se cuenta en envases, la cantidad es en determinaciones (normalmente 1) y necesita “Det. /
            envase”. Sin vínculo, la carga no mueve stock.
          </Alert>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ mb: 2 }} flexWrap="wrap" useFlexGap>
            <FormControl size="small" sx={{ minWidth: 140 }}>
              <InputLabel>Equipo</InputLabel>
              <Select
                label="Equipo"
                value={filtroEquipo}
                onChange={(e) => {
                  setFiltroEquipo(e.target.value);
                  setExamenId('');
                }}
              >
                <MenuItem value="">Todos</MenuItem>
                {equipos.map((eq) => (
                  <MenuItem key={eq.id} value={eq.codigo}>
                    {eq.codigo}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            <FormControl size="small" sx={{ minWidth: 260 }}>
              <InputLabel>Ensayo</InputLabel>
              <Select
                label="Ensayo"
                value={examenId}
                onChange={(e) => setExamenId(e.target.value)}
              >
                <MenuItem value="">—</MenuItem>
                {examenesFiltrados.map((ex) => (
                  <MenuItem key={ex.id} value={String(ex.id)}>
                    {ex.codigo} — {ex.nombre}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            <Autocomplete
              size="small"
              sx={{ minWidth: 320, flex: 1, maxWidth: 480 }}
              options={reactivosTodos}
              value={reactivosTodos.find((r) => String(r.id) === consumoForm.reactivo) || null}
              onChange={(_e, r) =>
                setConsumoForm((p) => ({ ...p, reactivo: r ? String(r.id) : '' }))
              }
              getOptionLabel={(r) => `${r.nombre} — ${r.codigo} (${r.unidad})`}
              isOptionEqualToValue={(a, b) => a.id === b.id}
              filterOptions={(opts, state) => {
                const q = state.inputValue.trim().toLowerCase();
                if (!q) return opts;
                return opts.filter((r) =>
                  `${r.nombre} ${r.codigo} ${r.ref_comercial || ''} ${r.unidad} ${r.equipo_codigo || ''}`
                    .toLowerCase()
                    .includes(q)
                );
              }}
              renderInput={(params) => (
                <TextField
                  {...params}
                  label="Reactivo"
                  placeholder="Buscar por nombre o código…"
                />
              )}
            />
            <TextField
              size="small"
              label="Cant. / det."
              type="number"
              value={consumoForm.cantidad}
              onChange={(e) => setConsumoForm((p) => ({ ...p, cantidad: e.target.value }))}
              sx={{ width: 110 }}
            />
            <Button variant="contained" onClick={submitConsumo} disabled={!examenId}>
              {editingConsumoId ? 'Guardar' : 'Vincular'}
            </Button>
            {editingConsumoId && (
              <Button
                variant="outlined"
                onClick={() => {
                  setEditingConsumoId(null);
                  setConsumoForm({ reactivo: '', cantidad: '1', etiqueta: '' });
                }}
              >
                Cancelar
              </Button>
            )}
          </Stack>
          <TextField
            size="small"
            label="Buscar"
            placeholder="Ensayo o reactivo…"
            value={qConsumos}
            onChange={(e) => setQConsumos(e.target.value)}
            sx={{ mb: 1.5, minWidth: 240, maxWidth: 360 }}
            inputProps={{ 'aria-label': 'Buscar consumos por ensayo' }}
          />
          <TableContainer sx={inventarioTableWrapSx}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Ensayo</TableCell>
                <TableCell>Reactivo que se descuenta</TableCell>
                <TableCell align="right">Cant. / det.</TableCell>
                <TableCell align="right">Acciones</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {consumosVisibles.map((c) => (
                <TableRow key={c.id}>
                  <TableCell>
                    {c.tipo_examen_codigo} — {c.tipo_examen_nombre}
                  </TableCell>
                  <TableCell>
                    {c.insumo_nombre} — {c.insumo_codigo} ({c.insumo_unidad})
                  </TableCell>
                  <TableCell align="right">
                    {Number(c.cantidad_por_determinacion)}{' '}
                    {c.insumo_determinaciones_por_envase ? 'det.' : c.insumo_unidad}
                  </TableCell>
                  <TableCell align="right">
                    <Button size="small" onClick={() => startEditConsumo(c)}>
                      Editar
                    </Button>
                    <Button size="small" color="error" onClick={() => void quitarConsumo(c.id)}>
                      Quitar
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
              {consumosVisibles.length === 0 && (
                <TableRow>
                  <TableCell colSpan={4}>
                    <Typography variant="body2" color="text.secondary">
                      Sin vínculos{examenId ? ' para este ensayo' : ''}.
                    </Typography>
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
          </TableContainer>
        </Box>
      )}

      {tab === 4 && (
        <Box>
          <TextField
            size="small"
            label="Buscar"
            placeholder="Producto, lote o motivo…"
            value={qMovimientos}
            onChange={(e) => setQMovimientos(e.target.value)}
            sx={{ mb: 1.5, minWidth: 260, maxWidth: 400 }}
            inputProps={{ 'aria-label': 'Buscar movimientos' }}
          />
          <TableContainer sx={inventarioTableWrapSx}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Fecha</TableCell>
                <TableCell>Tipo</TableCell>
                <TableCell>Producto</TableCell>
                <TableCell>Lote</TableCell>
                <TableCell align="right">Cant.</TableCell>
                <TableCell>Motivo</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {movimientosVisibles.map((m) => (
                <TableRow key={m.id}>
                  <TableCell>{formatFechaHoraDisplay(m.created_at)}</TableCell>
                  <TableCell>{m.tipo}</TableCell>
                  <TableCell>{m.insumo_codigo}</TableCell>
                  <TableCell>{m.lote_codigo}</TableCell>
                  <TableCell align="right">
                    {m.cantidad}
                    {m.en_determinaciones ? ' det.' : ''}
                  </TableCell>
                  <TableCell>{m.motivo}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          </TableContainer>
        </Box>
      )}

      {tab === 5 && alertas && (
        <Box>
          <TextField
            size="small"
            label="Buscar"
            placeholder="Código, nombre o proveedor…"
            value={qPedidos}
            onChange={(e) => setQPedidos(e.target.value)}
            sx={{ mb: 2, minWidth: 260, maxWidth: 400 }}
            inputProps={{ 'aria-label': 'Buscar pedidos y alertas' }}
          />
          <Typography variant="subtitle1" fontWeight={600} gutterBottom>
            Reactivos a pedir
          </Typography>
          {pedidosReactivos.length === 0 ? (
            <Alert severity="success" sx={{ mb: 2 }}>
              Sin pedidos de reactivos.
            </Alert>
          ) : (
            <TableContainer sx={{ ...inventarioTableWrapSx, mb: 3 }}>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Reactivo</TableCell>
                  <TableCell>Proveedor</TableCell>
                  <TableCell align="right">Stock</TableCell>
                  <TableCell align="right">Mín.</TableCell>
                  <TableCell align="right">Sugerido</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {pedidosReactivos.map((p) => (
                  <TableRow key={p.insumo_id}>
                    <TableCell>
                      {p.codigo} — {p.nombre}
                    </TableCell>
                    <TableCell>{p.proveedor || '—'}</TableCell>
                    <TableCell align="right">
                      {existenciaDisplay(p.stock_actual, p.unidad, p.determinaciones_disponibles).text}
                    </TableCell>
                    <TableCell align="right">{p.stock_min}</TableCell>
                    <TableCell align="right">{p.cantidad_sugerida}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            </TableContainer>
          )}

          <Typography variant="subtitle1" fontWeight={600} gutterBottom>
            Insumos a pedir
          </Typography>
          {pedidosInsumos.length === 0 ? (
            <Alert severity="success" sx={{ mb: 2 }}>
              Sin pedidos de insumos.
            </Alert>
          ) : (
            <TableContainer sx={{ ...inventarioTableWrapSx, mb: 3 }}>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Insumo</TableCell>
                  <TableCell align="right">Stock</TableCell>
                  <TableCell align="right">Mín.</TableCell>
                  <TableCell align="right">Sugerido</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {pedidosInsumos.map((p) => (
                  <TableRow key={p.insumo_id}>
                    <TableCell>
                      {p.codigo} — {p.nombre}
                    </TableCell>
                    <TableCell align="right">
                      {p.stock_actual} {p.unidad}
                    </TableCell>
                    <TableCell align="right">{p.stock_min}</TableCell>
                    <TableCell align="right">{p.cantidad_sugerida}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            </TableContainer>
          )}

          {alertas.bajo_minimo
            .filter((a) => matchesSearch(qPedidos, a.codigo))
            .map((a) => (
            <Alert key={`min-${a.insumo_id}`} severity="warning" sx={{ mb: 1 }}>
              Bajo mínimo: {a.codigo} ({a.stock_actual}/{a.stock_min} {a.unidad})
            </Alert>
          ))}
          {alertas.por_vencer
            .filter((a) => matchesSearch(qPedidos, a.insumo_codigo, a.codigo_lote))
            .map((a) => (
            <Alert key={`v-${a.lote_id}`} severity="error" sx={{ mb: 1 }}>
              Por vencer: {a.insumo_codigo}/{a.codigo_lote} en {a.dias_restantes} días
            </Alert>
          ))}
          {alertas.bajo_minimo.length === 0 && alertas.por_vencer.length === 0 && (
            <Alert severity="success">Sin alertas de stock.</Alert>
          )}
          {qPedidos.trim() &&
            alertas.bajo_minimo.length + alertas.por_vencer.length > 0 &&
            alertas.bajo_minimo.every((a) => !matchesSearch(qPedidos, a.codigo)) &&
            alertas.por_vencer.every(
              (a) => !matchesSearch(qPedidos, a.insumo_codigo, a.codigo_lote)
            ) && (
              <Typography variant="body2" color="text.secondary">
                Sin alertas que coincidan con la búsqueda.
              </Typography>
            )}
        </Box>
      )}
    </Box>
  );
};

export default InventarioPage;
