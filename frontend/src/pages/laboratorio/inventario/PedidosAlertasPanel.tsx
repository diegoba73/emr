import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Paper,
  Stack,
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
import { tableSurfaceSx } from '../../../components/common/pageLayoutSx';
import { confirmar } from '../../../components/common/ConfirmDialog';
import {
  anularPedidoCompra,
  createPedidoCompra,
  descargarExcelPedidoCompra,
  guardarDemoraProveedor,
  listPedidosCompra,
  patchInsumoLab,
  recibirPedidoCompra,
  type EstadoPedidoCompra,
  type InventarioAlertas,
  type InventarioLoteAlerta,
  type InventarioProductoReposicion,
  type PedidoCompra,
} from '../../../services/limsApi';
import { getSafeApiErrorMessage } from '../../../utils/apiError';
import { formatFechaDisplay, formatFechaHoraDisplay } from '../../../utils/dateFieldFormat';
import {
  agruparPorProveedor,
  autonomiaDisplay,
  consumoDiarioDisplay,
  diasConfigValidos,
  errorRecepcion,
  exigeVencimiento,
  filtrarProductosReposicion,
  lineasDesdeSeleccion,
  nuevaClaveIdempotencia,
  resumenPedido,
  semaforo,
  seleccionSugerida,
  stockUtilDisplay,
  vencimientoDisplay,
  type FiltroReposicion,
  type FiltroTipo,
  type GrupoProveedor,
  type RecepcionLinea,
  type SeleccionPedido,
} from './inventarioPedidos';
import { labelTipoInsumoVista } from './inventarioReactivosView';
import { matchesSearch } from './inventarioSearch';

const wrapSx = { ...tableSurfaceSx, overflowX: 'auto', border: 1, borderColor: 'divider' } as const;

/**
 * Listas responsivas por ancho del contenedor (no de la ventana): en columnas solo si
 * entran todas; si no, cada fila pasa a tarjeta con etiquetas. Nunca scroll horizontal.
 */
const CQ_PRODUCTOS = '@container inventario-productos (min-width: 1080px)';
const COLS_PRODUCTOS =
  'minmax(230px, 2.4fr) minmax(96px, 1fr) 48px minmax(104px, 1fr) minmax(112px, 1.1fr) 76px minmax(170px, 1.8fr) 64px 72px';
const CQ_PEDIDOS = '@container inventario-pedidos (min-width: 1040px)';
const COLS_PEDIDOS =
  '110px 130px minmax(120px, 1fr) minmax(200px, 2fr) minmax(160px, 1.4fr) minmax(200px, auto)';

const ocultoSx = {
  position: 'absolute',
  width: '1px',
  height: '1px',
  m: '-1px',
  p: 0,
  overflow: 'hidden',
  clip: 'rect(0 0 0 0)',
  whiteSpace: 'nowrap',
  border: 0,
} as const;

const contenedorSx = (nombre: string) =>
  ({
    containerType: 'inline-size',
    containerName: nombre,
    border: 1,
    borderColor: 'divider',
    borderRadius: 1,
    listStyle: 'none',
    m: 0,
    p: 0,
  }) as const;

const filaSx = (cq: string, cols: string, anchas: string) => ({
  display: 'grid',
  gap: 1,
  gridTemplateColumns: 'repeat(auto-fill, minmax(140px, 1fr))',
  alignItems: 'start',
  px: 1,
  py: 1,
  minWidth: 0,
  '& + &': { borderTop: 1, borderColor: 'divider' },
  [`& > :is(${anchas})`]: { gridColumn: '1 / -1' },
  [cq]: { gridTemplateColumns: cols, [`& > :is(${anchas})`]: { gridColumn: 'auto' } },
});

const encabezadoSx = (cq: string, cols: string) => ({
  display: 'none',
  [cq]: {
    display: 'grid',
    gridTemplateColumns: cols,
    gap: 1,
    px: 1,
    py: 0.75,
    borderBottom: 1,
    borderColor: 'divider',
    typography: 'caption',
    fontWeight: 600,
    color: 'text.secondary',
  },
});

/** Celda con su etiqueta: visible en tarjeta, solo para lectores de pantalla en columnas. */
function Celda({
  label,
  cq,
  className,
  align,
  children,
}: {
  label: string;
  cq: string;
  className?: string;
  align?: 'right';
  children: React.ReactNode;
}) {
  return (
    <Box
      className={className}
      sx={{ minWidth: 0, overflowWrap: 'anywhere', [cq]: align ? { textAlign: align } : {} }}
    >
      <Typography
        variant="caption"
        color="text.secondary"
        component="div"
        sx={{ [cq]: ocultoSx }}
      >
        {label}
      </Typography>
      {children}
    </Box>
  );
}

const ESTADOS_PEDIDO: Array<{ valor: EstadoPedidoCompra; label: string }> = [
  { valor: 'PENDIENTE', label: 'Pendientes' },
  { valor: 'RECIBIDO', label: 'Recibidos' },
  { valor: 'ANULADO', label: 'Anulados' },
];

type Borrador = {
  clave: string;
  proveedor: string;
  seleccion: SeleccionPedido;
  observaciones: string;
  /** Se abrió sin nada sugerido a la vista: se guía la selección manual. */
  sinSugeridos: boolean;
  /** Se conserva entre reintentos: un doble envío no duplica el pedido. */
  claveIdempotencia: string;
};

type Recepcion = { pedido: PedidoCompra; datos: Record<number, RecepcionLinea> };

interface Props {
  alertas: InventarioAlertas;
  /** Recarga alertas y stock del inventario tras guardar. */
  onCambio: () => void | Promise<void>;
}

function sinClave<V>(obj: Record<string, V>, clave: string | number): Record<string, V> {
  const copia = { ...obj };
  delete copia[clave];
  return copia;
}

const hoyLocalIso = () => {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
};

function LoteAlertaItem({ a, vencido }: { a: InventarioLoteAlerta; vencido: boolean }) {
  const dias = Math.abs(a.dias_restantes);
  const cuando = vencido
    ? `venció hace ${dias} d`
    : a.dias_restantes === 0
      ? 'vence hoy'
      : `vence en ${dias} d`;
  return (
    <Typography component="li" variant="body2">
      <strong>{a.insumo_nombre}</strong> ({a.insumo_codigo}) · lote {a.codigo_lote}: {a.cantidad}{' '}
      {a.unidad || ''} · {cuando} ({formatFechaDisplay(a.fecha_vencimiento)})
      {vencido ? ' · no cuenta en stock' : ''}
    </Typography>
  );
}

const PedidosAlertasPanel: React.FC<Props> = ({ alertas, onCambio }) => {
  const [q, setQ] = useState('');
  const [filtroEstado, setFiltroEstado] = useState<FiltroReposicion>('todos');
  const [filtroTipo, setFiltroTipo] = useState<FiltroTipo>('todos');
  const [demoras, setDemoras] = useState<Record<string, string>>({});
  /** Borradores de seguridad por id de producto (clave en texto). */
  const [seguridades, setSeguridades] = useState<Record<string, string>>({});
  const [borrador, setBorrador] = useState<Borrador | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [ultimoPedido, setUltimoPedido] = useState<PedidoCompra | null>(null);
  const [estadoPedidos, setEstadoPedidos] = useState<EstadoPedidoCompra>('PENDIENTE');
  const [pedidos, setPedidos] = useState<PedidoCompra[]>([]);
  const [cargandoPedidos, setCargandoPedidos] = useState(false);
  const [errorPedidos, setErrorPedidos] = useState<string | null>(null);
  const [recepcion, setRecepcion] = useState<Recepcion | null>(null);

  const productos = useMemo(() => alertas.productos || [], [alertas]);
  const hoy = alertas.parametros?.hoy || hoyLocalIso();

  const visibles = useMemo(
    () => filtrarProductosReposicion(productos, { q, estado: filtroEstado, tipo: filtroTipo }),
    [productos, q, filtroEstado, filtroTipo]
  );
  const grupos = useMemo(() => agruparPorProveedor(visibles), [visibles]);
  /** Si un recálculo deja al proveedor del borrador sin filas visibles, el borrador sigue a mano. */
  const gruposVista = useMemo(() => {
    if (!borrador || grupos.some((g) => g.clave === borrador.clave)) return grupos;
    return [
      { clave: borrador.clave, nombre: borrador.proveedor, productos: [], aReponer: 0 },
      ...grupos,
    ];
  }, [grupos, borrador]);
  /** Todos los productos de cada proveedor (el pedido no depende del filtro visible). */
  const productosPorClave = useMemo(() => {
    const m = new Map<string, InventarioProductoReposicion[]>();
    for (const g of agruparPorProveedor(productos)) m.set(g.clave, g.productos);
    return m;
  }, [productos]);
  const demoraDe = useMemo(() => {
    const m = new Map<string, number>();
    for (const g of alertas.proveedores || []) m.set(g.clave, g.demora_dias);
    return m;
  }, [alertas]);

  const vencidos = (alertas.vencidos || []).filter((a) =>
    matchesSearch(q, a.insumo_codigo, a.insumo_nombre, a.codigo_lote, a.proveedor)
  );
  const porVencer = (alertas.por_vencer || []).filter((a) =>
    matchesSearch(q, a.insumo_codigo, a.insumo_nombre, a.codigo_lote, a.proveedor)
  );
  const criticos = productos.filter((p) => p.nivel === 'CRITICO').length;
  const aReponer = productos.filter((p) => p.cantidad_sugerida > 0).length;
  const bajoMinimo = alertas.bajo_minimo.length;

  /** Estado pedido en la última carga y número de carga: se descartan respuestas viejas. */
  const estadoPedidosRef = useRef<EstadoPedidoCompra>('PENDIENTE');
  const cargaPedidosRef = useRef(0);

  const cargarPedidos = useCallback(async (estado: EstadoPedidoCompra) => {
    const carga = ++cargaPedidosRef.current;
    estadoPedidosRef.current = estado;
    setCargandoPedidos(true);
    setErrorPedidos(null);
    try {
      const data = await listPedidosCompra({ estado });
      if (carga !== cargaPedidosRef.current) return;
      setPedidos(data);
    } catch (e) {
      if (carga !== cargaPedidosRef.current) return;
      setPedidos([]);
      setErrorPedidos(getSafeApiErrorMessage(e, 'No se pudieron cargar los pedidos.'));
    } finally {
      if (carga === cargaPedidosRef.current) setCargandoPedidos(false);
    }
  }, []);

  useEffect(() => {
    cargarPedidos('PENDIENTE');
  }, [cargarPedidos]);

  const cambiarEstadoPedidos = (estado: EstadoPedidoCompra) => {
    setEstadoPedidos(estado);
    // No mostrar filas del estado anterior mientras llega la respuesta.
    setPedidos([]);
    return cargarPedidos(estado);
  };

  const recargarTodo = async (estado: EstadoPedidoCompra = estadoPedidosRef.current) => {
    await Promise.all([onCambio(), cambiarEstadoPedidos(estado)]);
  };

  const guardarDemora = async (g: GrupoProveedor) => {
    const dias = diasConfigValidos(demoras[g.clave]);
    if (dias == null) {
      toast.error('La demora debe ser un número entero de días entre 0 y 365.');
      return;
    }
    try {
      await guardarDemoraProveedor({ nombre: g.nombre, demora_dias: dias });
      toast.success(`Demora de ${g.nombre}: ${dias} días`);
      setDemoras((d) => sinClave(d, g.clave));
      await onCambio();
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'No se pudo guardar la demora.'));
    }
  };

  const guardarSeguridad = async (p: InventarioProductoReposicion) => {
    const borradorValor = seguridades[p.insumo_id];
    if (borradorValor === undefined) return;
    const dias = diasConfigValidos(borradorValor);
    if (dias == null) {
      toast.error('La seguridad debe ser un número entero de días entre 0 y 365.');
      return;
    }
    if (dias === p.seguridad_dias) {
      setSeguridades((v) => sinClave(v, p.insumo_id));
      return;
    }
    try {
      await patchInsumoLab(p.insumo_id, { seguridad_dias: dias });
      toast.success(`Seguridad de ${p.nombre}: ${dias} días`);
      setSeguridades((v) => sinClave(v, p.insumo_id));
      await onCambio();
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'No se pudo guardar la seguridad.'));
    }
  };

  const armarPedido = (g: GrupoProveedor) => {
    setUltimoPedido(null);
    // Solo lo sugerido que se ve: con búsqueda o filtros activos no se cuela nada oculto.
    const seleccion = seleccionSugerida(g.productos);
    setBorrador({
      clave: g.clave,
      proveedor: g.nombre,
      seleccion,
      observaciones: '',
      sinSugeridos: Object.keys(seleccion).length === 0,
      claveIdempotencia: nuevaClaveIdempotencia(),
    });
  };

  const alternar = (p: InventarioProductoReposicion, marcado: boolean) => {
    setBorrador((b) => {
      if (!b) return b;
      const seleccion = { ...b.seleccion };
      if (marcado) seleccion[p.insumo_id] = String(Math.max(1, p.cantidad_sugerida));
      else delete seleccion[p.insumo_id];
      return { ...b, seleccion };
    });
  };

  const registrarPedido = async () => {
    if (!borrador || enviando) return;
    const todos = productosPorClave.get(borrador.clave) || [];
    const { lineas, error } = lineasDesdeSeleccion(borrador.seleccion, todos);
    if (error) {
      toast.error(error);
      return;
    }
    // Lo que se confirma es exactamente lo que se envía; los campos quedan bloqueados.
    const envio = {
      proveedor: borrador.proveedor,
      lineas,
      observaciones: borrador.observaciones.trim() || undefined,
      clave_idempotencia: borrador.claveIdempotencia,
    };
    setEnviando(true);
    try {
      const ok = await confirmar(
        `Registrar el pedido a ${envio.proveedor}: ${resumenPedido(lineas, todos)}. ` +
          'Queda pendiente y se descarga en Excel; el sistema no lo envía.',
        { confirmarLabel: 'Registrar pedido' }
      );
      if (!ok) return;
      const pedido = await createPedidoCompra(envio);
      toast.success(`Pedido ${pedido.numero || pedido.id} registrado`);
      setBorrador(null);
      setUltimoPedido(pedido);
      await recargarTodo('PENDIENTE');
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'No se pudo registrar el pedido.'));
    } finally {
      setEnviando(false);
    }
  };

  const descargar = async (p: PedidoCompra) => {
    try {
      await descargarExcelPedidoCompra(p);
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'No se pudo descargar el Excel.'));
    }
  };

  const anular = async (p: PedidoCompra) => {
    const ok = await confirmar(
      `¿Anular el pedido ${p.numero}? Deja de contar como pendiente y no se puede recibir.`,
      { peligro: true, confirmarLabel: 'Anular' }
    );
    if (!ok) return;
    try {
      await anularPedidoCompra(p.id);
      toast.success(`Pedido ${p.numero} anulado`);
      await recargarTodo();
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'No se pudo anular el pedido.'));
    }
  };

  const abrirRecepcion = (p: PedidoCompra) => {
    const datos: Record<number, RecepcionLinea> = {};
    for (const l of p.lineas) datos[l.id] = { codigo_lote: '', fecha_vencimiento: '' };
    setRecepcion({ pedido: p, datos });
  };

  const setDatoRecepcion = (lineaId: number, campo: keyof RecepcionLinea, valor: string) => {
    setRecepcion((r) =>
      r ? { ...r, datos: { ...r.datos, [lineaId]: { ...r.datos[lineaId], [campo]: valor } } } : r
    );
  };

  const confirmarRecepcion = async () => {
    if (!recepcion || enviando) return;
    const error = errorRecepcion(recepcion.pedido.lineas, recepcion.datos, hoy);
    if (error) {
      toast.error(error);
      return;
    }
    setEnviando(true);
    try {
      await recibirPedidoCompra(
        recepcion.pedido.id,
        recepcion.pedido.lineas.map((l) => ({
          linea: l.id,
          codigo_lote: recepcion.datos[l.id].codigo_lote.trim(),
          fecha_vencimiento: recepcion.datos[l.id].fecha_vencimiento || null,
        }))
      );
      toast.success(`Pedido ${recepcion.pedido.numero} recibido: stock actualizado`);
      setRecepcion(null);
      await recargarTodo();
    } catch (e) {
      toast.error(getSafeApiErrorMessage(e, 'No se pudo registrar la recepción.'));
    } finally {
      setEnviando(false);
    }
  };

  const chipFiltro = <T extends string>(
    valor: T,
    actual: T,
    set: (v: T) => void,
    label: string,
    disabled = false
  ) => (
    <Chip
      key={valor}
      label={label}
      clickable={!disabled}
      disabled={disabled}
      color={valor === actual ? 'primary' : 'default'}
      variant={valor === actual ? 'filled' : 'outlined'}
      onClick={disabled ? undefined : () => set(valor)}
      size="small"
    />
  );
  /** Con un pedido en armado, búsqueda y filtros quedan fijos (lo elegido sigue a la vista). */
  const filtrosBloqueados = Boolean(borrador);

  const renderGrupo = (g: GrupoProveedor) => {
    const enBorrador = borrador?.clave === g.clave;
    const demoraActual = demoraDe.get(g.clave) ?? alertas.parametros?.demora_dias_default ?? 7;
    const demoraValor = demoras[g.clave] ?? String(demoraActual);
    const demoraCambio = demoras[g.clave] !== undefined && demoras[g.clave] !== String(demoraActual);
    // Con borrador abierto se listan siempre las líneas elegidas, aunque un refresco
    // de alertas las saque del filtro: nunca se envía algo que no se ve.
    const filas = enBorrador
      ? [
          ...g.productos,
          ...(productosPorClave.get(g.clave) || []).filter(
            (p) =>
              borrador!.seleccion[p.insumo_id] !== undefined &&
              !g.productos.some((v) => v.insumo_id === p.insumo_id)
          ),
        ]
      : g.productos;
    // Solo cuenta lo elegido que sigue existiendo (un producto dado de baja no se envía).
    const seleccionados = enBorrador
      ? filas.filter((p) => borrador!.seleccion[p.insumo_id] !== undefined).length
      : 0;
    const previa = enBorrador
      ? (() => {
          const { lineas, error } = lineasDesdeSeleccion(borrador!.seleccion, filas);
          return error ? null : resumenPedido(lineas, filas);
        })()
      : null;
    return (
      <Paper key={g.clave || '__sin__'} variant="outlined" sx={{ mb: 2, p: { xs: 1, sm: 1.5 } }}>
        <Stack
          direction={{ xs: 'column', md: 'row' }}
          spacing={1}
          alignItems={{ xs: 'flex-start', md: 'center' }}
          justifyContent="space-between"
          sx={{ mb: 1 }}
        >
          <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
            <Typography variant="subtitle1" fontWeight={700}>
              {g.nombre}
            </Typography>
            <Chip size="small" label={`${g.productos.length} producto(s)`} variant="outlined" />
            {g.aReponer > 0 && (
              <Chip size="small" color="warning" label={`${g.aReponer} a reponer`} />
            )}
          </Stack>
          {g.clave ? (
            <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
              <TextField
                size="small"
                label="Demora (días)"
                value={demoraValor}
                onChange={(e) => setDemoras((d) => ({ ...d, [g.clave]: e.target.value }))}
                inputProps={{ inputMode: 'numeric', 'aria-label': `Demora de ${g.nombre}` }}
                sx={{ width: 120 }}
              />
              <Button size="small" disabled={!demoraCambio} onClick={() => guardarDemora(g)}>
                Guardar demora
              </Button>
              {!borrador && (
                <Button size="small" variant="contained" onClick={() => armarPedido(g)}>
                  Armar pedido
                </Button>
              )}
            </Stack>
          ) : (
            <Typography variant="body2" color="text.secondary">
              Cargá el proveedor en el producto para configurar la demora y pedirlo.
            </Typography>
          )}
        </Stack>
        {enBorrador && borrador!.sinSugeridos && (
          <Alert severity="info" sx={{ mb: 1 }} data-testid="guia-pedido-manual">
            No hay reposiciones sugeridas. Marcá un producto para pedirlo manualmente e indicá la
            cantidad
          </Alert>
        )}
        <Box sx={contenedorSx('inventario-productos')}>
          <Box aria-hidden sx={encabezadoSx(CQ_PRODUCTOS, COLS_PRODUCTOS)}>
            <span>{enBorrador ? 'Pedir · cantidad · producto' : 'Producto'}</span>
            <span style={{ textAlign: 'right' }}>Stock útil</span>
            <span style={{ textAlign: 'right' }}>Mín.</span>
            <span>Consumo</span>
            <span>Autonomía</span>
            <span>Seguridad</span>
            <span>Estado</span>
            <span style={{ textAlign: 'right' }}>Pendiente</span>
            <span style={{ textAlign: 'right' }}>Sugerido</span>
          </Box>
          <Box component="ul" aria-label={`Productos de ${g.nombre}`} sx={{ listStyle: 'none', m: 0, p: 0 }}>
            {filas.map((p) => {
              const s = semaforo(p.nivel);
              const valorSel = enBorrador ? borrador!.seleccion[p.insumo_id] : undefined;
              const marcado = valorSel !== undefined;
              const segValor = seguridades[p.insumo_id] ?? String(p.seguridad_dias ?? '');
              const vence =
                p.proximo_vencimiento_dias != null && p.proximo_vencimiento_dias <= 30
                  ? vencimientoDisplay(p)
                  : null;
              return (
                <Box
                  component="li"
                  key={p.insumo_id}
                  sx={filaSx(CQ_PRODUCTOS, COLS_PRODUCTOS, '.celda-producto, .celda-estado')}
                >
                  <Box className="celda-producto" sx={{ minWidth: 0 }}>
                    <Stack direction="row" spacing={1} alignItems="flex-start">
                      {enBorrador && (
                        <Checkbox
                          size="small"
                          checked={marcado}
                          disabled={enviando}
                          onChange={(e) => alternar(p, e.target.checked)}
                          inputProps={{ 'aria-label': `Pedir ${p.nombre}` }}
                          sx={{ p: 0.5, mt: 0.25 }}
                        />
                      )}
                      {marcado && (
                        <TextField
                          size="small"
                          value={valorSel}
                          disabled={enviando}
                          onChange={(e) =>
                            setBorrador((b) =>
                              b
                                ? { ...b, seleccion: { ...b.seleccion, [p.insumo_id]: e.target.value } }
                                : b
                            )
                          }
                          inputProps={{
                            inputMode: 'numeric',
                            'aria-label': `Cantidad a pedir de ${p.nombre}`,
                          }}
                          helperText={p.unidad}
                          sx={{ width: 76, flexShrink: 0, '& .MuiFormHelperText-root': { mx: 0.5 } }}
                        />
                      )}
                      <Box sx={{ minWidth: 0, overflowWrap: 'anywhere' }}>
                        <Typography variant="body2" fontWeight={600}>
                          {p.nombre}
                        </Typography>
                        <Stack direction="row" spacing={0.5} alignItems="center" flexWrap="wrap" useFlexGap>
                          <Typography variant="caption" color="text.secondary">
                            {p.codigo}
                            {p.ref_comercial ? ` · REF ${p.ref_comercial}` : ''}
                          </Typography>
                          <Chip
                            size="small"
                            variant="outlined"
                            color={p.tipo === 'REACTIVO' ? 'primary' : 'default'}
                            label={labelTipoInsumoVista(p.tipo)}
                            sx={{ height: 18, fontSize: 11 }}
                          />
                        </Stack>
                      </Box>
                    </Stack>
                  </Box>
                  <Celda label="Stock útil" cq={CQ_PRODUCTOS} align="right">
                    <Typography variant="body2">{stockUtilDisplay(p)}</Typography>
                    {p.stock_vencido ? (
                      <Typography variant="caption" color="error" display="block">
                        Vencido: {p.stock_vencido} {p.unidad}
                      </Typography>
                    ) : null}
                    {vence ? (
                      <Typography
                        variant="caption"
                        color={p.proximo_vencimiento_dias! <= 1 ? 'error' : 'warning.main'}
                        display="block"
                      >
                        {vence}
                      </Typography>
                    ) : null}
                  </Celda>
                  <Celda label="Mín." cq={CQ_PRODUCTOS} align="right">
                    <Typography variant="body2">{p.stock_min}</Typography>
                  </Celda>
                  <Celda label="Consumo" cq={CQ_PRODUCTOS}>
                    <Typography variant="body2">
                      {p.consumo_30d} {p.unidad_consumo || p.unidad} en 30 d
                    </Typography>
                    <Typography variant="caption" color="text.secondary" display="block">
                      {consumoDiarioDisplay(p)}
                    </Typography>
                  </Celda>
                  <Celda label="Autonomía" cq={CQ_PRODUCTOS}>
                    <Typography variant="body2">{autonomiaDisplay(p)}</Typography>
                    <Typography variant="caption" color="text.secondary" display="block">
                      Plazo {p.demora_dias ?? '—'} + {p.seguridad_dias ?? '—'} ={' '}
                      {p.plazo_reposicion_dias ?? '—'} d
                    </Typography>
                  </Celda>
                  <Celda label="Seguridad" cq={CQ_PRODUCTOS}>
                    <TextField
                      size="small"
                      value={segValor}
                      onChange={(e) => setSeguridades((v) => ({ ...v, [p.insumo_id]: e.target.value }))}
                      onBlur={() => guardarSeguridad(p)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
                      }}
                      inputProps={{
                        inputMode: 'numeric',
                        'aria-label': `Seguridad en días de ${p.nombre}`,
                      }}
                      sx={{ width: 72 }}
                    />
                  </Celda>
                  <Celda label="Estado" cq={CQ_PRODUCTOS} className="celda-estado">
                    <Chip
                      size="small"
                      color={s.color}
                      label={p.estado_texto || s.label}
                      sx={{ maxWidth: '100%', height: 'auto', '& .MuiChip-label': { whiteSpace: 'normal', py: 0.25 } }}
                    />
                    {p.motivo ? (
                      <Typography variant="caption" color="text.secondary" display="block">
                        {p.motivo}
                      </Typography>
                    ) : null}
                  </Celda>
                  <Celda label="Pendiente" cq={CQ_PRODUCTOS} align="right">
                    <Typography variant="body2">{p.pendiente || 0}</Typography>
                  </Celda>
                  <Celda label="Sugerido" cq={CQ_PRODUCTOS} align="right">
                    <Typography variant="body2">
                      <strong>{p.cantidad_sugerida}</strong> {p.cantidad_sugerida ? p.unidad : ''}
                    </Typography>
                  </Celda>
                </Box>
              );
            })}
          </Box>
          {!filas.length && (
            <Typography variant="body2" color="text.secondary" sx={{ p: 1 }}>
              Ningún producto de este proveedor queda a la vista. Podés cancelar el pedido.
            </Typography>
          )}
        </Box>
        {enBorrador && (
          <Typography variant="body2" sx={{ mt: 1.5 }} data-testid="resumen-pedido">
            {previa
              ? `Se envía: ${previa}`
              : seleccionados
                ? 'Revisá las cantidades: deben ser enteros mayores que 0.'
                : 'Elegí al menos un producto.'}
          </Typography>
        )}
        {enBorrador && (
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={1}
            alignItems={{ xs: 'stretch', sm: 'center' }}
            sx={{ mt: 1 }}
          >
            <TextField
              size="small"
              label="Observaciones (opcional)"
              disabled={enviando}
              value={borrador!.observaciones}
              onChange={(e) =>
                setBorrador((b) => (b ? { ...b, observaciones: e.target.value.slice(0, 255) } : b))
              }
              sx={{ flex: 1, minWidth: 200 }}
            />
            <Button
              variant="contained"
              disabled={enviando || seleccionados === 0}
              onClick={registrarPedido}
            >
              {enviando ? 'Registrando…' : `Registrar pedido (${seleccionados})`}
            </Button>
            <Button disabled={enviando} onClick={() => setBorrador(null)}>
              Cancelar
            </Button>
          </Stack>
        )}
      </Paper>
    );
  };

  return (
    <Box>
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap sx={{ mb: 2 }}>
        <Chip color={criticos ? 'error' : 'default'} label={`Críticos: ${criticos}`} />
        <Chip color={aReponer ? 'warning' : 'default'} label={`A reponer: ${aReponer}`} />
        <Chip color={bajoMinimo ? 'warning' : 'default'} label={`Bajo mínimo: ${bajoMinimo}`} />
        <Chip
          color={(alertas.vencidos || []).length ? 'error' : 'default'}
          label={`Lotes vencidos: ${(alertas.vencidos || []).length}`}
        />
        <Chip
          color={alertas.por_vencer.length ? 'warning' : 'default'}
          label={`Por vencer (30 d): ${alertas.por_vencer.length}`}
        />
      </Stack>

      {vencidos.length > 0 && (
        <Alert severity="error" sx={{ mb: 1 }}>
          <Typography variant="body2" fontWeight={600}>
            Lotes vencidos: no cuentan en el stock ni se descuentan. Descartalos o ajustalos en Lotes.
          </Typography>
          <Box component="ul" sx={{ m: 0, pl: 2 }}>
            {vencidos.map((a) => (
              <LoteAlertaItem key={a.lote_id} a={a} vencido />
            ))}
          </Box>
        </Alert>
      )}
      {porVencer.length > 0 && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          <Typography variant="body2" fontWeight={600}>
            Por vencer en los próximos 30 días
          </Typography>
          <Box component="ul" sx={{ m: 0, pl: 2 }}>
            {porVencer.map((a) => (
              <LoteAlertaItem key={a.lote_id} a={a} vencido={false} />
            ))}
          </Box>
        </Alert>
      )}

      <Stack
        direction={{ xs: 'column', md: 'row' }}
        spacing={1.5}
        alignItems={{ xs: 'stretch', md: 'center' }}
        sx={{ mb: 2 }}
      >
        <TextField
          size="small"
          label="Buscar"
          placeholder="Nombre, código, REF o proveedor…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          disabled={filtrosBloqueados}
          helperText={
            filtrosBloqueados ? 'Registrá o cancelá el pedido en armado para cambiar la búsqueda.' : undefined
          }
          sx={{ minWidth: 260, maxWidth: 420 }}
          inputProps={{ 'aria-label': 'Buscar pedidos y alertas' }}
        />
        <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap>
          {chipFiltro<FiltroReposicion>('todos', filtroEstado, setFiltroEstado, 'Todos', filtrosBloqueados)}
          {chipFiltro<FiltroReposicion>('reponer', filtroEstado, setFiltroEstado, 'A reponer', filtrosBloqueados)}
          {chipFiltro<FiltroReposicion>('ok', filtroEstado, setFiltroEstado, 'OK', filtrosBloqueados)}
        </Stack>
        <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap>
          {chipFiltro<FiltroTipo>('todos', filtroTipo, setFiltroTipo, 'Reactivos e insumos', filtrosBloqueados)}
          {chipFiltro<FiltroTipo>('reactivos', filtroTipo, setFiltroTipo, 'Reactivos', filtrosBloqueados)}
          {chipFiltro<FiltroTipo>('insumos', filtroTipo, setFiltroTipo, 'Insumos', filtrosBloqueados)}
        </Stack>
      </Stack>
      <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1.5 }}>
        Se repone si está bajo el mínimo, agotado con consumo, si la autonomía no supera demora +
        seguridad o si lo que vence antes de usarse lo deja bajo el mínimo dentro de ese plazo. El
        sugerido cubre al menos {alertas.parametros?.dias_cobertura_min ?? 30} días (o el plazo, si
        es mayor), respeta el mínimo, descuenta lo que se perdería por vencimiento, lo disponible y
        lo pendiente. Los lotes vencidos no cuentan; lo que vence hoy sirve hoy.
      </Typography>

      {ultimoPedido && (
        <Alert
          severity="success"
          sx={{ mb: 2 }}
          action={
            <Button color="inherit" size="small" onClick={() => descargar(ultimoPedido)}>
              Descargar Excel
            </Button>
          }
          onClose={() => setUltimoPedido(null)}
        >
          Pedido {ultimoPedido.numero} a {ultimoPedido.proveedor_nombre} registrado como pendiente.
        </Alert>
      )}

      {gruposVista.length === 0 ? (
        <Alert severity="info" sx={{ mb: 2 }}>
          {productos.length ? 'Sin productos que coincidan con la búsqueda.' : 'Sin productos activos.'}
        </Alert>
      ) : (
        gruposVista.map(renderGrupo)
      )}

      <Typography variant="subtitle1" fontWeight={700} sx={{ mt: 3, mb: 1 }}>
        Pedidos registrados
      </Typography>
      <Stack direction="row" spacing={0.75} sx={{ mb: 1.5 }} flexWrap="wrap" useFlexGap>
        {ESTADOS_PEDIDO.map((e) =>
          chipFiltro<EstadoPedidoCompra>(e.valor, estadoPedidos, cambiarEstadoPedidos, e.label)
        )}
        {cargandoPedidos && <CircularProgress size={18} />}
      </Stack>
      {errorPedidos && (
        <Alert severity="error" sx={{ mb: 1.5 }}>
          {errorPedidos}
        </Alert>
      )}
      <Box sx={contenedorSx('inventario-pedidos')}>
        <Box aria-hidden sx={encabezadoSx(CQ_PEDIDOS, COLS_PEDIDOS)}>
          <span>Número</span>
          <span>Fecha</span>
          <span>Proveedor</span>
          <span>Productos</span>
          <span>Trazabilidad</span>
          <span style={{ textAlign: 'right' }}>Acciones</span>
        </Box>
        <Box component="ul" aria-label="Pedidos registrados" sx={{ listStyle: 'none', m: 0, p: 0 }}>
          {pedidos.map((p) => (
            <Box
              component="li"
              key={p.id}
              sx={filaSx(CQ_PEDIDOS, COLS_PEDIDOS, '.celda-productos, .celda-traza, .celda-acciones')}
            >
              <Celda label="Número" cq={CQ_PEDIDOS}>
                <Typography variant="body2" fontWeight={600}>
                  {p.numero}
                </Typography>
              </Celda>
              <Celda label="Fecha" cq={CQ_PEDIDOS}>
                <Typography variant="body2">{formatFechaHoraDisplay(p.created_at)}</Typography>
              </Celda>
              <Celda label="Proveedor" cq={CQ_PEDIDOS}>
                <Typography variant="body2">{p.proveedor_nombre}</Typography>
              </Celda>
              <Celda label="Productos" cq={CQ_PEDIDOS} className="celda-productos">
                {p.lineas.map((l) => (
                  <Typography key={l.id} variant="body2">
                    {l.nombre}: {l.cantidad} {l.unidad}
                    {l.lote_codigo ? ` · lote ${l.lote_codigo}` : ''}
                    {l.fecha_vencimiento ? ` · vence ${formatFechaDisplay(l.fecha_vencimiento)}` : ''}
                  </Typography>
                ))}
              </Celda>
              <Celda label="Trazabilidad" cq={CQ_PEDIDOS} className="celda-traza">
                <Typography variant="caption" display="block">
                  Registró {p.creado_por_nombre || '—'}
                </Typography>
                {p.recibido_at && (
                  <Typography variant="caption" display="block">
                    Recibió {p.recibido_por_nombre || '—'} · {formatFechaHoraDisplay(p.recibido_at)}
                  </Typography>
                )}
                {p.anulado_at && (
                  <Typography variant="caption" display="block">
                    Anuló {p.anulado_por_nombre || '—'} · {formatFechaHoraDisplay(p.anulado_at)}
                  </Typography>
                )}
                {p.observaciones && (
                  <Typography variant="caption" color="text.secondary" display="block">
                    {p.observaciones}
                  </Typography>
                )}
              </Celda>
              <Box className="celda-acciones" sx={{ minWidth: 0 }}>
                <Stack
                  direction="row"
                  spacing={0.5}
                  flexWrap="wrap"
                  useFlexGap
                  justifyContent="flex-end"
                  aria-label={`Acciones del pedido ${p.numero}`}
                  role="group"
                >
                  <Button size="small" onClick={() => descargar(p)}>
                    Excel
                  </Button>
                  {p.estado === 'PENDIENTE' && (
                    <>
                      <Button size="small" variant="contained" onClick={() => abrirRecepcion(p)}>
                        Recibir
                      </Button>
                      <Button size="small" color="error" onClick={() => anular(p)}>
                        Anular
                      </Button>
                    </>
                  )}
                </Stack>
              </Box>
            </Box>
          ))}
        </Box>
        {!pedidos.length && !cargandoPedidos && !errorPedidos && (
          <Typography variant="body2" color="text.secondary" sx={{ p: 1 }}>
            Sin pedidos en este estado.
          </Typography>
        )}
      </Box>

      <Dialog
        open={Boolean(recepcion)}
        onClose={() => (enviando ? undefined : setRecepcion(null))}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>
          Recibir pedido {recepcion?.pedido.numero} · {recepcion?.pedido.proveedor_nombre}
        </DialogTitle>
        <DialogContent dividers>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            Recepción completa: cada producto entra con su lote y vencimiento y suma la cantidad
            pedida al stock (un movimiento de ingreso). Si un lote ya existe, debe tener el mismo
            vencimiento.
          </Typography>
          <TableContainer sx={wrapSx}>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Producto</TableCell>
                  <TableCell align="right">Cantidad</TableCell>
                  <TableCell>Lote</TableCell>
                  <TableCell>Vencimiento</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {recepcion?.pedido.lineas.map((l) => (
                  <TableRow key={l.id}>
                    <TableCell>
                      <Typography variant="body2" fontWeight={600}>
                        {l.nombre}
                      </Typography>
                      <Typography variant="caption" color="text.secondary">
                        {l.codigo}
                        {l.ref_comercial ? ` · REF ${l.ref_comercial}` : ''}
                      </Typography>
                    </TableCell>
                    <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                      {l.cantidad} {l.unidad}
                    </TableCell>
                    <TableCell>
                      <TextField
                        size="small"
                        required
                        disabled={enviando}
                        value={recepcion?.datos[l.id]?.codigo_lote || ''}
                        onChange={(e) => setDatoRecepcion(l.id, 'codigo_lote', e.target.value)}
                        inputProps={{ maxLength: 80, 'aria-label': `Lote de ${l.nombre}` }}
                        sx={{ minWidth: 130 }}
                      />
                    </TableCell>
                    <TableCell>
                      <TextField
                        size="small"
                        type="date"
                        required={exigeVencimiento(l.tipo)}
                        disabled={enviando}
                        value={recepcion?.datos[l.id]?.fecha_vencimiento || ''}
                        onChange={(e) => setDatoRecepcion(l.id, 'fecha_vencimiento', e.target.value)}
                        inputProps={{ min: hoy, 'aria-label': `Vencimiento de ${l.nombre}` }}
                        sx={{ minWidth: 150 }}
                      />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        </DialogContent>
        <DialogActions>
          <Button disabled={enviando} onClick={() => setRecepcion(null)}>
            Cancelar
          </Button>
          <Button variant="contained" disabled={enviando} onClick={confirmarRecepcion}>
            {enviando ? 'Registrando…' : 'Confirmar recepción'}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

export default PedidosAlertasPanel;
