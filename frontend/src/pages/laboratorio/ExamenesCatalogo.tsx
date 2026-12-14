import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  FormHelperText,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from '@mui/material';
import { useNavigate } from 'react-router-dom';
import toast from 'react-hot-toast';
import { useData } from '../../contexts/DataContext';
import type {
  LimsCampoDetalle,
  LimsTablaInterpretacion,
  LimsTipoContenedor,
  LimsTipoExamen,
  LimsTipoMuestra,
  MaterialPedidoLims,
  TipoExamenLimsWriteBody,
} from '../../types/lims';
import { esTipoMuestraSangrePedido } from '../../utils/limsMuestraSangre';
import {
  createTipoExamenLims,
  listContenedoresLims,
  listMaterialesPedidoLims,
  listTiposExamenLims,
  listTiposMuestraLims,
  patchTipoExamenLims,
} from '../../services/limsApi';
import { CLINICAL_ACTION_ERRORS, getSafeClinicalActionMessage } from '../../utils/apiError';
import {
  FORMATO_INFORME_LABELS,
  MODO_ENTRADA_LABELS,
  modoEntradaResumen,
  type FormatoInformeEntrada,
  type ModoEntradaResultado,
} from '../../utils/entradaResultados';
import { canAccessLimsCatalogos, canEditLimsCatalogos } from '../../utils/limsAccess';

function rowTipoContenedorFallback(rows: LimsTipoExamen[], id: number): string {
  const row = rows.find((r) => r.tipo_contenedor === id);
  if (row?.tipo_contenedor_codigo) {
    return `${row.tipo_contenedor_codigo}${row.tipo_contenedor_nombre ? ` — ${row.tipo_contenedor_nombre}` : ''}`;
  }
  return `#${id}`;
}

type ExamenForm = {
  codigo: string;
  codigo_nbu: string;
  ub_nbu: string;
  nombre: string;
  abreviatura: string;
  tipo_muestra_requerida: number | '';
  tipo_contenedor: number | '';
  tipo_resultado: 'TEXTO' | 'NUMERICO' | 'CUALITATIVO';
  metodo: string;
  unidad_default: string;
  modo_entrada: ModoEntradaResultado;
  ticket_decimales: number;
  multiplicador_clinico: string;
  formato_informe_entrada: FormatoInformeEntrada | '';
  rango_referencia_texto: string;
  campos_detalle: LimsCampoDetalle[];
  tabla_interpretacion: LimsTablaInterpretacion | null;
  rango_min: string;
  rango_max: string;
  requiere_muestra: boolean;
  activo: boolean;
};

const emptyTabla = (): LimsTablaInterpretacion => ({
  titulo: 'Interpretación',
  columnas: ['Columna 1', 'Columna 2'],
  filas: [['', '']],
});

const emptyForm = (): ExamenForm => ({
  codigo: '',
  codigo_nbu: '',
  ub_nbu: '',
  nombre: '',
  abreviatura: '',
  tipo_muestra_requerida: '',
  tipo_contenedor: '',
  tipo_resultado: 'NUMERICO',
  metodo: '',
  unidad_default: '',
  modo_entrada: 'ESTANDAR',
  ticket_decimales: 0,
  multiplicador_clinico: '1',
  formato_informe_entrada: '',
  rango_referencia_texto: '',
  campos_detalle: [],
  tabla_interpretacion: null,
  rango_min: '',
  rango_max: '',
  requiere_muestra: false,
  activo: true,
});

const formFromRow = (row: LimsTipoExamen): ExamenForm => ({
  codigo: row.codigo,
  codigo_nbu: row.codigo_nbu ?? '',
  ub_nbu: row.ub_nbu != null && row.ub_nbu !== '' ? String(row.ub_nbu) : '',
  nombre: row.nombre,
  abreviatura: row.abreviatura ?? '',
  tipo_muestra_requerida: row.tipo_muestra_requerida,
  tipo_contenedor: row.tipo_contenedor ?? '',
  tipo_resultado: row.tipo_resultado ?? 'NUMERICO',
  metodo: row.metodo ?? '',
  unidad_default: row.unidad_default ?? '',
  modo_entrada: row.modo_entrada ?? 'ESTANDAR',
  ticket_decimales: row.ticket_decimales ?? 0,
  multiplicador_clinico: String(row.multiplicador_clinico ?? 1),
  formato_informe_entrada: (row.formato_informe_entrada ?? '') as FormatoInformeEntrada | '',
  rango_referencia_texto: row.rango_referencia_texto ?? '',
  campos_detalle: Array.isArray(row.campos_detalle)
    ? row.campos_detalle.map((c) => ({
        etiqueta: c.etiqueta ?? '',
        valor: c.valor ?? '',
      }))
    : [],
  tabla_interpretacion: row.tabla_interpretacion
    ? {
        titulo: row.tabla_interpretacion.titulo ?? '',
        columnas: [...(row.tabla_interpretacion.columnas || [])],
        filas: (row.tabla_interpretacion.filas || []).map((f) => [...f]),
      }
    : null,
  rango_min: row.rango_min != null ? String(row.rango_min) : '',
  rango_max: row.rango_max != null ? String(row.rango_max) : '',
  requiere_muestra: !!row.requiere_muestra,
  activo: row.activo !== false,
});

const ExamenesCatalogo: React.FC = () => {
  const navigate = useNavigate();
  const { currentUser } = useData();
  const [rows, setRows] = useState<LimsTipoExamen[]>([]);
  const [tiposMuestra, setTiposMuestra] = useState<LimsTipoMuestra[]>([]);
  const [materiales, setMateriales] = useState<MaterialPedidoLims[]>([]);
  const [contenedores, setContenedores] = useState<LimsTipoContenedor[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [filtroMaterial, setFiltroMaterial] = useState('');
  const [saving, setSaving] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [form, setForm] = useState<ExamenForm>(emptyForm());

  const allowed = canAccessLimsCatalogos(currentUser);
  const canEdit = canEditLimsCatalogos(currentUser);

  const muestraIdsDelMaterial = useMemo(() => {
    if (!filtroMaterial) return null as number[] | null;
    const mat = materiales.find((m) => m.codigo === filtroMaterial);
    if (!mat) return [];
    // Sangre: familia sangre/suero/plasma (cualquier aditivo), no solo códigos canónicos.
    if (mat.codigo === 'SANGRE' || mat.ui_preset === 'sangre') {
      return tiposMuestra
        .filter((t) => esTipoMuestraSangrePedido(t.codigo, t.nombre))
        .map((t) => t.id);
    }
    if (!mat.tipo_muestra_codigos?.length) return [];
    const codes = new Set(mat.tipo_muestra_codigos.map((c) => c.toUpperCase()));
    return tiposMuestra
      .filter((t) => codes.has((t.codigo || '').toUpperCase()))
      .map((t) => t.id);
  }, [filtroMaterial, materiales, tiposMuestra]);

  const materialSinMuestras =
    Boolean(filtroMaterial) && (muestraIdsDelMaterial?.length ?? 0) === 0;

  const frascoEsterilId = useMemo(
    () => contenedores.find((c) => c.codigo === 'FRASCO_ESTERIL')?.id,
    [contenedores]
  );

  const muestraCodigoById = useMemo(() => {
    const map = new Map(tiposMuestra.map((t) => [t.id, (t.codigo || '').toUpperCase()]));
    return (id: number | '') => (id === '' ? '' : map.get(id) || '');
  }, [tiposMuestra]);

  /**
   * Muestras que no van en tubo EDTA/suero sino en frasco estéril
   * (LCR, esputo, vaginal/hisopos y demás materiales de pedido no sangre/orina).
   * Bloqueo intencional del select: el payload de guardado siempre persiste FRASCO_ESTERIL.
   * Alineado a laboratorio.tubos_catalogo.MUESTRAS_FRASCO_ESTERIL / es_muestra_frasco_esteril.
   */
  const muestrasFrascoEsteril = useMemo(() => {
    // Códigos legacy / clínicos frecuentes de secreciones (además de materiales de pedido).
    const set = new Set<string>([
      'LCR',
      'ESPUTO',
      'VAGINAL',
      'URETRAL',
      'ENDOCERVICAL',
      'EXUDADO_GENITAL',
      'EXUDADO_VAGINAL',
      'EXUDADO_URETRAL',
    ]);
    for (const m of materiales) {
      const mat = (m.codigo || '').toUpperCase();
      if (
        mat === 'SANGRE' ||
        mat === 'ORINA' ||
        m.ui_preset === 'sangre' ||
        m.ui_preset === 'orina'
      ) {
        continue;
      }
      for (const tm of m.tipo_muestra_codigos || []) {
        const c = (tm || '').toUpperCase();
        if (c) set.add(c);
      }
      if (mat) set.add(mat);
    }
    return set;
  }, [materiales]);
  const muestraCodigoForm = muestraCodigoById(form.tipo_muestra_requerida);
  const esMuestraHisopoOSecrecion =
    muestraCodigoForm.startsWith('HISOP') ||
    muestraCodigoForm.startsWith('SEC_') ||
    muestraCodigoForm.startsWith('EXUDADO_');
  const esTuboFrascoEsterilFijo =
    muestrasFrascoEsteril.has(muestraCodigoForm) || esMuestraHisopoOSecrecion;

  const loadCatalogMeta = useCallback(async () => {
    const [muestras, conts, mats] = await Promise.all([
      listTiposMuestraLims(),
      listContenedoresLims(),
      listMaterialesPedidoLims(),
    ]);
    setTiposMuestra(muestras);
    setContenedores(conts.filter((c) => c.activo !== false));
    setMateriales(mats);
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      // Catálogo completo una sola vez; la búsqueda/material se filtran en cliente
      // (evitar carrera: respuesta vieja sin filtro pisaba el resultado).
      const examenes = await listTiposExamenLims();
      setRows(examenes);
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsCargarCatalogo));
    } finally {
      setLoading(false);
    }
  }, []);

  const filtered = useMemo(() => {
    if (materialSinMuestras) return [] as LimsTipoExamen[];
    let list = rows;
    if (muestraIdsDelMaterial) {
      const ids = new Set(muestraIdsDelMaterial);
      list = list.filter((r) => ids.has(r.tipo_muestra_requerida));
    }
    const q = search.trim().toLowerCase();
    if (!q) return list;
    return list.filter((r) => {
      const hay = [
        r.codigo,
        r.codigo_nbu,
        r.nombre,
        r.metodo,
        r.abreviatura,
        r.unidad_default,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });
  }, [rows, search, muestraIdsDelMaterial, materialSinMuestras]);

  useEffect(() => {
    if (!allowed) return;
    loadCatalogMeta().catch((e) => {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsCargarCatalogo));
    });
  }, [allowed, loadCatalogMeta]);

  useEffect(() => {
    if (allowed) void load();
  }, [allowed, load]);

  useEffect(() => {
    if (!esTuboFrascoEsterilFijo || frascoEsterilId == null) return;
    if (form.tipo_contenedor !== frascoEsterilId) {
      setForm((f) => ({ ...f, tipo_contenedor: frascoEsterilId }));
    }
  }, [esTuboFrascoEsterilFijo, frascoEsterilId, form.tipo_contenedor]);

  const contenedorLabel = useMemo(() => {
    const map = new Map(contenedores.map((t) => [t.id, `${t.codigo} — ${t.nombre}`]));
    return (id: number | null | undefined) =>
      id != null ? map.get(id) ?? rowTipoContenedorFallback(rows, id) : '—';
  }, [contenedores, rows]);

  const muestraNombre = useMemo(() => {
    const map = new Map(tiposMuestra.map((t) => [t.id, t.nombre]));
    return (id: number) => map.get(id) ?? `#${id}`;
  }, [tiposMuestra]);

  const patchForm = (patch: Partial<ExamenForm>) => setForm((f) => ({ ...f, ...patch }));

  const openCreate = () => {
    setEditingId(null);
    setForm(emptyForm());
    setDialogOpen(true);
  };

  const openEdit = (row: LimsTipoExamen) => {
    setEditingId(row.id);
    const base = formFromRow(row);
    const codigoMuestra = (
      tiposMuestra.find((t) => t.id === base.tipo_muestra_requerida)?.codigo || ''
    ).toUpperCase();
    const fuerzaFrasco =
      muestrasFrascoEsteril.has(codigoMuestra) ||
      codigoMuestra.startsWith('HISOP') ||
      codigoMuestra.startsWith('SEC_') ||
      codigoMuestra.startsWith('EXUDADO_');
    setForm(
      fuerzaFrasco && frascoEsterilId != null
        ? { ...base, tipo_contenedor: frascoEsterilId }
        : base
    );
    setDialogOpen(true);
  };

  const buildPayload = (): TipoExamenLimsWriteBody & { codigo?: string } => {
    const esTicket =
      form.modo_entrada === 'TICKET_ENTERO' || form.modo_entrada === 'FORMULA_PORCENTAJE';
    const formatoInforme: LimsTipoExamen['formato_informe_entrada'] = esTicket
      ? form.formato_informe_entrada || undefined
      : '';

    const base: TipoExamenLimsWriteBody = {
      nombre: form.nombre.trim(),
      codigo_nbu: form.codigo_nbu.trim() || null,
      ub_nbu: form.ub_nbu.trim() || null,
      // Vacío debe persistir ('' / null), no omitirse en el PATCH.
      abreviatura: form.abreviatura.trim(),
      tipo_muestra_requerida: Number(form.tipo_muestra_requerida),
      tipo_contenedor:
        esTuboFrascoEsterilFijo && frascoEsterilId != null
          ? frascoEsterilId
          : form.tipo_contenedor === ''
            ? null
            : Number(form.tipo_contenedor),
      tipo_resultado: form.tipo_resultado,
      metodo: form.metodo.trim(),
      unidad_default: form.unidad_default.trim(),
      modo_entrada: form.modo_entrada,
      ticket_decimales: esTicket ? form.ticket_decimales : 0,
      multiplicador_clinico: esTicket ? form.multiplicador_clinico.trim() || '1' : 1,
      formato_informe_entrada: formatoInforme ?? '',
      rango_referencia_texto: form.rango_referencia_texto.trim(),
      campos_detalle: form.campos_detalle
        .map((c) => ({
          etiqueta: c.etiqueta.trim(),
          valor: c.valor.trim(),
        }))
        .filter((c) => c.etiqueta || c.valor),
      tabla_interpretacion: form.tabla_interpretacion
        ? {
            titulo: (form.tabla_interpretacion.titulo || '').trim() || undefined,
            columnas: form.tabla_interpretacion.columnas.map((c) => c.trim()),
            filas: form.tabla_interpretacion.filas.map((fila) =>
              fila.map((celda) => celda.trim())
            ),
          }
        : null,
      rango_min: form.rango_min.trim() || null,
      rango_max: form.rango_max.trim() || null,
      requiere_muestra: form.requiere_muestra,
      activo: form.activo,
    };
    if (!editingId) {
      return { ...base, codigo: form.codigo.trim().toUpperCase() };
    }
    return base;
  };

  const handleSave = async () => {
    if (!form.nombre.trim()) {
      toast.error('El nombre es obligatorio');
      return;
    }
    if (!form.tipo_muestra_requerida) {
      toast.error('Seleccioná el tipo de muestra requerida');
      return;
    }
    if (!editingId && !form.codigo.trim()) {
      toast.error('El código es obligatorio');
      return;
    }
    if (
      (form.modo_entrada === 'TICKET_ENTERO' || form.modo_entrada === 'FORMULA_PORCENTAJE') &&
      !(form.formato_informe_entrada as string)
    ) {
      toast.error('Seleccioná el formato de informe para modo ticket/fórmula');
      return;
    }

    setSaving(true);
    try {
      const body = buildPayload();
      if (editingId) {
        await patchTipoExamenLims(editingId, body);
        toast.success('Examen actualizado');
      } else {
        await createTipoExamenLims(
          body as TipoExamenLimsWriteBody & {
            codigo: string;
            nombre: string;
            tipo_muestra_requerida: number;
          }
        );
        toast.success('Examen creado');
      }
      setDialogOpen(false);
      await load();
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsGuardarCatalogo));
    } finally {
      setSaving(false);
    }
  };

  const ticketMode =
    form.modo_entrada === 'TICKET_ENTERO' || form.modo_entrada === 'FORMULA_PORCENTAJE';
  const editingRow = editingId != null ? rows.find((r) => r.id === editingId) : undefined;

  if (!allowed) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography>Sin acceso al módulo LIMS.</Typography>
      </Box>
    );
  }

  return (
    <Box sx={{ p: 2 }}>
      <Button size="small" onClick={() => navigate('/laboratorio/ordenes')} sx={{ mb: 1 }}>
        ← Órdenes LIMS
      </Button>
      <Typography variant="h5" gutterBottom>
        Catálogo de exámenes
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Configurá método, tipo de muestra, unidad, rangos y modo de ingreso de resultados (estándar, ticket
        analizador o fórmula %). La carga de resultados usa esta configuración por examen. Los perfiles
        (Hemograma, Ionograma, Hepatograma, etc.) se piden desde{' '}
        <Button size="small" onClick={() => navigate('/laboratorio/catalogos/paneles')} sx={{ minWidth: 0, p: 0, verticalAlign: 'baseline' }}>
          Paneles
        </Button>
        ; acá solo aparecen los analitos componentes (y productos IACA inactivos marcados como perfil).
      </Typography>

      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 2, mb: 2, alignItems: 'center' }}>
        <TextField
          size="small"
          label="Buscar"
          value={search}
          onChange={(ev) => setSearch(ev.target.value)}
          placeholder="Código IACA, NBU, nombre, método…"
          sx={{ minWidth: 260 }}
        />
        <FormControl size="small" sx={{ minWidth: 260 }}>
          <InputLabel>Material</InputLabel>
          <Select
            label="Material"
            value={filtroMaterial}
            onChange={(ev) => setFiltroMaterial(ev.target.value)}
          >
            <MenuItem value="">Todos</MenuItem>
            {materiales.map((m) => (
              <MenuItem key={m.codigo} value={m.codigo}>
                {m.nombre}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
        <Button variant="outlined" onClick={() => load()} disabled={loading}>
          Actualizar
        </Button>
        {canEdit && (
          <Button variant="contained" onClick={openCreate}>
            Nuevo examen
          </Button>
        )}
      </Box>

      {rows.length === 0 && !loading && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          No hay exámenes cargados. Ejecutá{' '}
          <code>python manage.py seed_catalogo_solicitud_papel</code> en el servidor o creá uno manualmente.
        </Alert>
      )}

      <TableContainer component={Paper} variant="outlined">
        <Table size="small" stickyHeader>
          <TableHead>
            <TableRow>
              <TableCell>Código</TableCell>
              <TableCell>NBU</TableCell>
              <TableCell>U.B.</TableCell>
              <TableCell>Nombre</TableCell>
              <TableCell>Método</TableCell>
              <TableCell>Muestra</TableCell>
              <TableCell>Contenedor</TableCell>
              <TableCell>Unidad</TableCell>
              <TableCell>Modo ingreso</TableCell>
              <TableCell>Estado</TableCell>
              {canEdit && <TableCell align="right">Acción</TableCell>}
            </TableRow>
          </TableHead>
          <TableBody>
            {loading ? (
              <TableRow>
                <TableCell colSpan={canEdit ? 11 : 10}>
                  <Typography color="text.secondary">Cargando…</Typography>
                </TableCell>
              </TableRow>
            ) : filtered.length === 0 ? (
              <TableRow>
                <TableCell colSpan={canEdit ? 11 : 10}>
                  <Typography color="text.secondary">
                    {search.trim() || filtroMaterial
                      ? 'Sin resultados para la búsqueda.'
                      : 'Sin registros.'}
                  </Typography>
                </TableCell>
              </TableRow>
            ) : (
              filtered.map((r) => (
                <TableRow key={r.id} sx={{ opacity: r.activo === false ? 0.6 : 1 }}>
                  <TableCell>{r.codigo}</TableCell>
                  <TableCell>{r.codigo_nbu || '—'}</TableCell>
                  <TableCell>{r.ub_nbu != null && r.ub_nbu !== '' ? r.ub_nbu : '—'}</TableCell>
                  <TableCell>
                    <Box>
                      {r.nombre}
                      {r.panel_equivalente ? (
                        <Chip
                          size="small"
                          sx={{ ml: 1 }}
                          label={`Perfil → ${r.panel_equivalente}`}
                          variant="outlined"
                          color="warning"
                        />
                      ) : null}
                    </Box>
                  </TableCell>
                  <TableCell>{r.metodo || '—'}</TableCell>
                  <TableCell>{r.tipo_muestra_nombre || muestraNombre(r.tipo_muestra_requerida)}</TableCell>
                  <TableCell>{contenedorLabel(r.tipo_contenedor)}</TableCell>
                  <TableCell>{r.unidad_default || '—'}</TableCell>
                  <TableCell>
                    <Typography variant="body2">{modoEntradaResumen(r)}</Typography>
                  </TableCell>
                  <TableCell>
                    <Chip
                      size="small"
                      label={r.activo === false ? 'Inactivo' : 'Activo'}
                      color={r.activo === false ? 'default' : 'success'}
                      variant="outlined"
                    />
                  </TableCell>
                  {canEdit && (
                    <TableCell align="right">
                      <Button size="small" onClick={() => openEdit(r)}>
                        Editar
                      </Button>
                    </TableCell>
                  )}
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </TableContainer>

      {!canEdit && (
        <Typography variant="caption" color="text.secondary" sx={{ mt: 2, display: 'block' }}>
          Solo lectura: la edición requiere rol laboratorio o administrador.
        </Typography>
      )}

      <Dialog open={dialogOpen} onClose={() => setDialogOpen(false)} maxWidth="lg" fullWidth>
        <DialogTitle>{editingId ? `Editar ${form.codigo}` : 'Nuevo examen'}</DialogTitle>
        <DialogContent dividers>
          {editingRow?.panel_equivalente ? (
            <Alert severity="info" sx={{ mb: 2 }}>
              Este código IACA es un perfil (producto compuesto). En una orden hay que pedir el panel{' '}
              <strong>{editingRow.panel_equivalente}</strong>, no este examen. El NBU / U.B. de
              facturación del perfil está en el catálogo de Paneles.
            </Alert>
          ) : null}
          <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 2, pt: 1 }}>
            {editingId ? (
              <TextField label="Código" value={form.codigo} disabled helperText="Código interno/IACA (no se modifica)." />
            ) : (
              <TextField
                label="Código"
                value={form.codigo}
                onChange={(ev) => patchForm({ codigo: ev.target.value.toUpperCase() })}
                required
                helperText="Código interno/IACA."
              />
            )}
            <TextField
              label="Código NBU"
              value={form.codigo_nbu}
              onChange={(ev) => patchForm({ codigo_nbu: ev.target.value.replace(/\D/g, '').slice(0, 6) })}
              placeholder="Ej. 660412"
              helperText="Nomenclador Bioquímico Único (CUBRA)."
            />
            <TextField
              label="U.B."
              value={form.ub_nbu}
              onChange={(ev) => patchForm({ ub_nbu: ev.target.value.replace(',', '.') })}
              placeholder="Ej. 1.5"
              helperText="Unidades bioquímicas de ese código NBU."
            />
            <TextField
              label="Nombre"
              value={form.nombre}
              onChange={(ev) => patchForm({ nombre: ev.target.value })}
              required
              sx={{ gridColumn: 'span 2' }}
            />
            <TextField
              label="Abreviatura"
              value={form.abreviatura}
              onChange={(ev) => patchForm({ abreviatura: ev.target.value })}
            />
            <FormControl required>
              <InputLabel>Tipo de muestra</InputLabel>
              <Select
                label="Tipo de muestra"
                value={form.tipo_muestra_requerida === '' ? '' : String(form.tipo_muestra_requerida)}
                onChange={(ev) => {
                  const id = Number(ev.target.value);
                  const codigo = (tiposMuestra.find((t) => t.id === id)?.codigo || '').toUpperCase();
                  const fuerzaFrasco =
                    muestrasFrascoEsteril.has(codigo) ||
                    codigo.startsWith('HISOP') ||
                    codigo.startsWith('SEC_') ||
                    codigo.startsWith('EXUDADO_');
                  patchForm({
                    tipo_muestra_requerida: id,
                    ...(fuerzaFrasco && frascoEsterilId != null
                      ? { tipo_contenedor: frascoEsterilId }
                      : {}),
                  });
                }}
              >
                {tiposMuestra.map((t) => (
                  <MenuItem key={t.id} value={t.id}>
                    {t.codigo} — {t.nombre}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            <FormControl disabled={esTuboFrascoEsterilFijo}>
              <InputLabel>Tipo de contenedor</InputLabel>
              <Select
                label="Tipo de contenedor"
                value={form.tipo_contenedor === '' ? '' : String(form.tipo_contenedor)}
                onChange={(ev) => {
                  const v = ev.target.value;
                  patchForm({ tipo_contenedor: v === '' ? '' : Number(v) });
                }}
              >
                <MenuItem value="">— Sin asignar —</MenuItem>
                {contenedores.map((c) => (
                  <MenuItem key={c.id} value={c.id}>
                    {c.codigo} — {c.nombre}
                  </MenuItem>
                ))}
              </Select>
              {esTuboFrascoEsterilFijo ? (
                <FormHelperText>
                  {esMuestraHisopoOSecrecion || muestraCodigoForm === 'VAGINAL'
                    ? 'Hisopo/secreción: no usa EDTA/suero — queda FRASCO_ESTERIL.'
                    : `${muestraCodigoForm}: siempre FRASCO_ESTERIL — Frasco / contenedor estéril`}
                </FormHelperText>
              ) : (
                <FormHelperText>
                  Sangre → EDTA/suero/etc. Hisopos y secreciones → al elegir la muestra se fija
                  frasco estéril.
                </FormHelperText>
              )}
            </FormControl>
            <FormControl>
              <InputLabel>Tipo de resultado</InputLabel>
              <Select
                label="Tipo de resultado"
                value={form.tipo_resultado}
                onChange={(ev) =>
                  patchForm({ tipo_resultado: ev.target.value as ExamenForm['tipo_resultado'] })
                }
              >
                <MenuItem value="NUMERICO">Numérico</MenuItem>
                <MenuItem value="TEXTO">Texto</MenuItem>
                <MenuItem value="CUALITATIVO">Cualitativo</MenuItem>
              </Select>
            </FormControl>
            <TextField
              label="Método analítico"
              value={form.metodo}
              onChange={(ev) => patchForm({ metodo: ev.target.value })}
              sx={{ gridColumn: 'span 2' }}
            />
            <TextField
              label="Unidad por defecto"
              value={form.unidad_default}
              onChange={(ev) => patchForm({ unidad_default: ev.target.value })}
              placeholder="ej. g/dL, /mm³, %"
            />
            <FormControl>
              <InputLabel>Modo de ingreso</InputLabel>
              <Select
                label="Modo de ingreso"
                value={form.modo_entrada}
                onChange={(ev) => {
                  const modo = ev.target.value as ModoEntradaResultado;
                  patchForm({
                    modo_entrada: modo,
                    ...(modo === 'ESTANDAR'
                      ? {
                          ticket_decimales: 0,
                          multiplicador_clinico: '1',
                          formato_informe_entrada: '',
                        }
                      : {
                          ticket_decimales: form.ticket_decimales || 0,
                          multiplicador_clinico: form.multiplicador_clinico || '1',
                          formato_informe_entrada:
                            form.formato_informe_entrada || ('decimal1' as FormatoInformeEntrada),
                        }),
                  });
                }}
              >
                {(Object.keys(MODO_ENTRADA_LABELS) as ModoEntradaResultado[]).map((k) => (
                  <MenuItem key={k} value={k}>
                    {MODO_ENTRADA_LABELS[k]}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            {ticketMode && (
              <>
                <TextField
                  label="Decimales implícitos del ticket"
                  type="number"
                  inputProps={{ min: 0, max: 4 }}
                  value={form.ticket_decimales}
                  onChange={(ev) => patchForm({ ticket_decimales: Number(ev.target.value) || 0 })}
                  helperText="9.3 con 1 decimal → operador tipea 93"
                />
                <TextField
                  label="Multiplicador clínico"
                  value={form.multiplicador_clinico}
                  onChange={(ev) => patchForm({ multiplicador_clinico: ev.target.value })}
                  helperText="Valor ticket × multiplicador = valor numérico"
                />
                <FormControl required={ticketMode}>
                  <InputLabel>Formato en informe</InputLabel>
                  <Select
                    label="Formato en informe"
                    value={form.formato_informe_entrada}
                    onChange={(ev) =>
                      patchForm({
                        formato_informe_entrada: ev.target.value as FormatoInformeEntrada,
                      })
                    }
                  >
                    {(Object.keys(FORMATO_INFORME_LABELS) as FormatoInformeEntrada[]).map((k) => (
                      <MenuItem key={k} value={k}>
                        {FORMATO_INFORME_LABELS[k]}
                      </MenuItem>
                    ))}
                  </Select>
                </FormControl>
              </>
            )}
            <TextField
              label="Rango referencia (texto)"
              value={form.rango_referencia_texto}
              onChange={(ev) => patchForm({ rango_referencia_texto: ev.target.value })}
              sx={{ gridColumn: 'span 2' }}
              helperText="Es el texto que se muestra en resultados e informes (tiene prioridad sobre mín/máx). Si cambiás mín/máx, actualizalo también. Con tabla de interpretación podés dejarlo vacío."
            />
            <TextField
              label="Rango mínimo"
              value={form.rango_min}
              onChange={(ev) => patchForm({ rango_min: ev.target.value })}
            />
            <TextField
              label="Rango máximo"
              value={form.rango_max}
              onChange={(ev) => patchForm({ rango_max: ev.target.value })}
            />

            <Box sx={{ gridColumn: '1 / -1', display: 'flex', flexDirection: 'column', gap: 1.5 }}>
              <Typography variant="subtitle2">Campos de detalle (informe)</Typography>
              <FormHelperText sx={{ m: 0 }}>
                Opcionales. Se imprimen como «Etiqueta: valor» (ej. Alergeno). Valen para todas las
                órdenes de este examen.
              </FormHelperText>
              {form.campos_detalle.map((campo, idx) => (
                <Box
                  key={`detalle-${idx}`}
                  sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr auto', gap: 1 }}
                >
                  <TextField
                    size="small"
                    label="Etiqueta"
                    value={campo.etiqueta}
                    onChange={(ev) => {
                      const next = [...form.campos_detalle];
                      next[idx] = { ...next[idx], etiqueta: ev.target.value };
                      patchForm({ campos_detalle: next });
                    }}
                  />
                  <TextField
                    size="small"
                    label="Valor"
                    value={campo.valor}
                    onChange={(ev) => {
                      const next = [...form.campos_detalle];
                      next[idx] = { ...next[idx], valor: ev.target.value };
                      patchForm({ campos_detalle: next });
                    }}
                  />
                  <Button
                    color="inherit"
                    onClick={() =>
                      patchForm({
                        campos_detalle: form.campos_detalle.filter((_, i) => i !== idx),
                      })
                    }
                  >
                    Quitar
                  </Button>
                </Box>
              ))}
              <Button
                size="small"
                variant="outlined"
                sx={{ alignSelf: 'flex-start' }}
                onClick={() =>
                  patchForm({
                    campos_detalle: [...form.campos_detalle, { etiqueta: '', valor: '' }],
                  })
                }
              >
                Agregar campo
              </Button>
            </Box>

            <Box sx={{ gridColumn: '1 / -1', display: 'flex', flexDirection: 'column', gap: 1.5 }}>
              <Typography variant="subtitle2">Tabla de interpretación</Typography>
              <FormHelperText sx={{ m: 0 }}>
                Tabla completa en el informe. Definí encabezados (2–8) y filas. Sin clasificación
                automática del resultado.
              </FormHelperText>
              {!form.tabla_interpretacion ? (
                <Button
                  size="small"
                  variant="outlined"
                  sx={{ alignSelf: 'flex-start' }}
                  onClick={() => patchForm({ tabla_interpretacion: emptyTabla() })}
                >
                  Agregar tabla
                </Button>
              ) : (
                <>
                  <TextField
                    size="small"
                    label="Título (opcional)"
                    value={form.tabla_interpretacion.titulo ?? ''}
                    onChange={(ev) =>
                      patchForm({
                        tabla_interpretacion: {
                          ...form.tabla_interpretacion!,
                          titulo: ev.target.value,
                        },
                      })
                    }
                  />
                  <Typography variant="caption" color="text.secondary">
                    Encabezados
                  </Typography>
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, alignItems: 'center' }}>
                    {form.tabla_interpretacion.columnas.map((col, cIdx) => (
                      <TextField
                        key={`col-${cIdx}`}
                        size="small"
                        label={`Col ${cIdx + 1}`}
                        value={col}
                        onChange={(ev) => {
                          const columnas = [...form.tabla_interpretacion!.columnas];
                          columnas[cIdx] = ev.target.value;
                          patchForm({
                            tabla_interpretacion: { ...form.tabla_interpretacion!, columnas },
                          });
                        }}
                        sx={{ width: 140 }}
                      />
                    ))}
                    <Button
                      size="small"
                      disabled={form.tabla_interpretacion.columnas.length >= 8}
                      onClick={() => {
                        const n = form.tabla_interpretacion!.columnas.length + 1;
                        patchForm({
                          tabla_interpretacion: {
                            ...form.tabla_interpretacion!,
                            columnas: [
                              ...form.tabla_interpretacion!.columnas,
                              `Columna ${n}`,
                            ],
                            filas: form.tabla_interpretacion!.filas.map((f) => [...f, '']),
                          },
                        });
                      }}
                    >
                      + Columna
                    </Button>
                    <Button
                      size="small"
                      color="inherit"
                      disabled={form.tabla_interpretacion.columnas.length <= 1}
                      onClick={() => {
                        const columnas = form.tabla_interpretacion!.columnas.slice(0, -1);
                        patchForm({
                          tabla_interpretacion: {
                            ...form.tabla_interpretacion!,
                            columnas,
                            filas: form.tabla_interpretacion!.filas.map((f) =>
                              f.slice(0, columnas.length)
                            ),
                          },
                        });
                      }}
                    >
                      − Columna
                    </Button>
                  </Box>
                  <TableContainer component={Paper} variant="outlined">
                    <Table size="small">
                      <TableHead>
                        <TableRow>
                          {form.tabla_interpretacion.columnas.map((col, i) => (
                            <TableCell key={`th-${i}`}>{col || `Col ${i + 1}`}</TableCell>
                          ))}
                          <TableCell width={72} />
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {form.tabla_interpretacion.filas.map((fila, rIdx) => (
                          <TableRow key={`tr-${rIdx}`}>
                            {fila.map((celda, cIdx) => (
                              <TableCell key={`td-${rIdx}-${cIdx}`} sx={{ p: 0.5 }}>
                                <TextField
                                  size="small"
                                  fullWidth
                                  value={celda}
                                  onChange={(ev) => {
                                    const filas = form.tabla_interpretacion!.filas.map((f) => [
                                      ...f,
                                    ]);
                                    filas[rIdx][cIdx] = ev.target.value;
                                    patchForm({
                                      tabla_interpretacion: {
                                        ...form.tabla_interpretacion!,
                                        filas,
                                      },
                                    });
                                  }}
                                />
                              </TableCell>
                            ))}
                            <TableCell>
                              <Button
                                size="small"
                                color="inherit"
                                onClick={() =>
                                  patchForm({
                                    tabla_interpretacion: {
                                      ...form.tabla_interpretacion!,
                                      filas: form.tabla_interpretacion!.filas.filter(
                                        (_, i) => i !== rIdx
                                      ),
                                    },
                                  })
                                }
                              >
                                Quitar
                              </Button>
                            </TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  </TableContainer>
                  <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                    <Button
                      size="small"
                      variant="outlined"
                      disabled={form.tabla_interpretacion.filas.length >= 30}
                      onClick={() =>
                        patchForm({
                          tabla_interpretacion: {
                            ...form.tabla_interpretacion!,
                            filas: [
                              ...form.tabla_interpretacion!.filas,
                              form.tabla_interpretacion!.columnas.map(() => ''),
                            ],
                          },
                        })
                      }
                    >
                      Agregar fila
                    </Button>
                    <Button
                      size="small"
                      color="inherit"
                      onClick={() => patchForm({ tabla_interpretacion: null })}
                    >
                      Quitar tabla
                    </Button>
                  </Box>
                </>
              )}
            </Box>

            <FormControlLabel
              control={
                <Switch
                  checked={form.requiere_muestra}
                  onChange={(ev) => patchForm({ requiere_muestra: ev.target.checked })}
                />
              }
              label="Requiere muestra física en carga"
            />
            <FormControlLabel
              control={
                <Switch
                  checked={form.activo}
                  onChange={(ev) => patchForm({ activo: ev.target.checked })}
                />
              }
              label="Activo en catálogo"
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDialogOpen(false)}>Cancelar</Button>
          <Button variant="contained" onClick={handleSave} disabled={saving}>
            {saving ? 'Guardando…' : 'Guardar'}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

export default ExamenesCatalogo;
