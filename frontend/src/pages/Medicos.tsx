import React, { useState, useEffect, useMemo } from 'react';
import {
  Box,
  Typography,
  Paper,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TablePagination,
  Button,
  IconButton,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  TextField,
  MenuItem,
  Alert,
  Chip,
  CircularProgress,
  Autocomplete,
} from '@mui/material';
import {
  Add,
  Edit,
  Delete,
  Search,
} from '@mui/icons-material';
import { useData } from '../contexts/DataContext';
import PageHeader from '../components/common/PageHeader';
import { emptyStateMessageSx, filterBarSx } from '../components/common/pageLayoutSx';
import {
  canAccessMedicos,
  canCreateMedico,
  isLaboratorioRole,
  normalizeRol,
} from '../utils/permissions';
import { Medico, Especialidad } from '../types';
import {
  getMedicos,
  createMedico,
  updateMedico,
  deleteMedico,
  getEspecialidades,
  uploadFirmaMedico,
  deleteFirmaMedico,
  downloadFirmaMedico,
} from '../services/apiService';
import { confirmar } from '../components/common/ConfirmDialog';
import { getSafeApiErrorMessage } from '../utils/apiError';
import toast from 'react-hot-toast';

const Medicos: React.FC = () => {
  const { currentUser } = useData();
  const [medicos, setMedicos] = useState<Medico[]>([]);
  const [especialidades, setEspecialidades] = useState<Especialidad[]>([]);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(10);
  const [searchTerm, setSearchTerm] = useState('');
  const [showDialog, setShowDialog] = useState(false);
  const [editingMedico, setEditingMedico] = useState<Medico | null>(null);
  const [formData, setFormData] = useState({
    nombre: '',
    apellido: '',
    matricula: '',
    especialidad_id: '',
    ambito_atencion: 'COMPLETO' as 'COMPLETO' | 'AMBULATORIO',
    sedes: [] as Array<'CEHTA' | 'ICPL'>,
    telefono: '',
    email: '',
  });
  const [firmaFile, setFirmaFile] = useState<File | null>(null);
  const [firmaPreviewUrl, setFirmaPreviewUrl] = useState<string | null>(null);
  const [tieneFirmaActual, setTieneFirmaActual] = useState(false);
  const [quitarFirma, setQuitarFirma] = useState(false);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  // Admin/secretaría/lab/bio pueden gestionar altas; delete solo admin/staff EMR.
  const canAccess = canAccessMedicos(currentUser);
  const canCreate = canCreateMedico(currentUser);
  const canDelete =
    normalizeRol(currentUser) === 'admin' ||
    Boolean(currentUser?.is_superuser) ||
    (Boolean(currentUser?.is_staff) && !isLaboratorioRole(currentUser));

  useEffect(() => {
    if (!canAccess) {
      return;
    }
    loadData();
  }, [canAccess]);

  const loadData = async () => {
    try {
      setLoading(true);
      const [medicosData, especialidadesData] = await Promise.all([
        getMedicos(),
        getEspecialidades(),
      ]);
      setMedicos(medicosData);
      setEspecialidades(especialidadesData);
    } catch (error) {
      console.error('Error loading data:', error);
      setError('Error al cargar los datos');
    } finally {
      setLoading(false);
    }
  };

  const filteredMedicos = useMemo(() => {
    if (!searchTerm.trim()) return medicos;
    const search = searchTerm.toLowerCase();
    return medicos.filter(
      (medico) =>
        medico.nombre?.toLowerCase().includes(search) ||
        medico.apellido?.toLowerCase().includes(search) ||
        medico.matricula?.toLowerCase().includes(search) ||
        medico.especialidad?.nombre?.toLowerCase().includes(search)
    );
  }, [medicos, searchTerm]);

  const paginatedMedicos = filteredMedicos.slice(
    page * rowsPerPage,
    page * rowsPerPage + rowsPerPage
  );

  const resolveEspecialidadId = (medico: Medico): string => {
    if (medico.especialidad?.id != null) {
      return String(medico.especialidad.id);
    }
    if (medico.especialidad_id != null) {
      return String(medico.especialidad_id);
    }
    return '';
  };

  const formatApiError = (err: unknown): string => {
    const ax = err as {
      response?: { data?: Record<string, unknown> | string };
      message?: string;
    };
    const data = ax.response?.data;
    if (!data) return ax.message || 'Error al guardar el médico';
    if (typeof data === 'string') return data;
    if (typeof data.error === 'string') return data.error;
    if (typeof data.detail === 'string') return data.detail;
    const parts = Object.entries(data).flatMap(([key, val]) => {
      if (Array.isArray(val)) return val.map((v) => `${key}: ${v}`);
      if (typeof val === 'string') return [`${key}: ${val}`];
      return [];
    });
    return parts.length ? parts.join(' · ') : ax.message || 'Error al guardar el médico';
  };

  const revokeFirmaPreview = () => {
    setFirmaPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });
  };

  const handleOpenDialog = async (medico?: Medico) => {
    revokeFirmaPreview();
    setFirmaFile(null);
    setQuitarFirma(false);
    if (medico) {
      setEditingMedico(medico);
      setFormData({
        nombre: medico.nombre || '',
        apellido: medico.apellido || '',
        matricula: medico.matricula || '',
        especialidad_id: resolveEspecialidadId(medico),
        ambito_atencion: medico.ambito_atencion === 'AMBULATORIO' ? 'AMBULATORIO' : 'COMPLETO',
        sedes: (medico.sedes || []).filter((s): s is 'CEHTA' | 'ICPL' => s === 'CEHTA' || s === 'ICPL'),
        telefono: medico.telefono || '',
        email: medico.email || '',
      });
      const hasFirma = Boolean(medico.tiene_firma);
      setTieneFirmaActual(hasFirma);
      if (hasFirma) {
        try {
          const blob = await downloadFirmaMedico(medico.id);
          setFirmaPreviewUrl(URL.createObjectURL(blob));
        } catch {
          // Preview opcional; el médico puede seguir editando.
        }
      }
    } else {
      setEditingMedico(null);
      setTieneFirmaActual(false);
      setFormData({
        nombre: '',
        apellido: '',
        matricula: '',
        especialidad_id: '',
        ambito_atencion: 'COMPLETO',
        sedes: [],
        telefono: '',
        email: '',
      });
    }
    setError('');
    setShowDialog(true);
  };

  const handleCloseDialog = () => {
    setShowDialog(false);
    setEditingMedico(null);
    setFirmaFile(null);
    setQuitarFirma(false);
    setTieneFirmaActual(false);
    revokeFirmaPreview();
    setError('');
  };

  const handleFirmaChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] || null;
    revokeFirmaPreview();
    setQuitarFirma(false);
    setFirmaFile(file);
    if (file) {
      setFirmaPreviewUrl(URL.createObjectURL(file));
    } else if (tieneFirmaActual && editingMedico) {
      downloadFirmaMedico(editingMedico.id)
        .then((blob) => setFirmaPreviewUrl(URL.createObjectURL(blob)))
        .catch(() => undefined);
    }
  };

  const handleQuitarFirma = () => {
    setFirmaFile(null);
    setQuitarFirma(true);
    revokeFirmaPreview();
  };

  const handleSave = async () => {
    try {
      setSaving(true);
      setError('');

      const data = {
        nombre: formData.nombre,
        apellido: formData.apellido,
        matricula: formData.matricula,
        ambito_atencion: formData.ambito_atencion,
        sedes: formData.sedes,
        telefono: formData.telefono || null,
        email: formData.email || null,
        // null explícito permite quitar especialidad; omitir undefined no la limpia.
        especialidad_id: formData.especialidad_id
          ? parseInt(formData.especialidad_id, 10)
          : null,
      };

      let medicoId: number;
      if (editingMedico) {
        await updateMedico(editingMedico.id, data);
        medicoId = editingMedico.id;
      } else {
        const created = await createMedico(data);
        medicoId = created.id;
      }

      if (firmaFile) {
        await uploadFirmaMedico(medicoId, firmaFile);
      } else if (quitarFirma && editingMedico) {
        await deleteFirmaMedico(medicoId);
      }

      await loadData();
      handleCloseDialog();
    } catch (error: unknown) {
      console.error('Error saving medico:', error);
      setError(formatApiError(error));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id: number) => {
    if (!(await confirmar('¿Está seguro de que desea eliminar este médico?', { peligro: true, confirmarLabel: 'Eliminar' }))) {
      return;
    }

    try {
      await deleteMedico(id);
      await loadData();
    } catch (error: any) {
      console.error('Error deleting medico:', error);
      toast.error(getSafeApiErrorMessage(error, 'No se pudo eliminar el médico.'));
    }
  };

  if (!canAccess) {
    return (
      <Box>
        <Alert severity="error">
          No tiene permisos para acceder a esta sección.
        </Alert>
      </Box>
    );
  }

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Box>
      <PageHeader
        titulo="Médicos"
        acciones={
          canCreate ? (
            <Button
              variant="contained"
              startIcon={<Add />}
              onClick={() => handleOpenDialog()}
            >
              Nuevo Médico
            </Button>
          ) : undefined
        }
      />

      <Paper variant="outlined" sx={filterBarSx}>
          <TextField
            size="small"
            placeholder="Buscar por nombre, apellido, matrícula o especialidad..."
            inputProps={{ 'aria-label': 'Buscar médicos' }}
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            InputProps={{
              startAdornment: <Search sx={{ mr: 1, color: 'text.secondary' }} />,
            }}
            sx={{ flex: '1 1 280px', maxWidth: { md: 560 } }}
          />
      </Paper>

      <TableContainer component={Paper}>
        <Table size="small" sx={{ minWidth: 900 }}>
          <TableHead>
            <TableRow>
              <TableCell><strong>Nombre</strong></TableCell>
              <TableCell><strong>Apellido</strong></TableCell>
              <TableCell><strong>Matrícula</strong></TableCell>
              <TableCell><strong>Especialidad</strong></TableCell>
              <TableCell><strong>Ámbito</strong></TableCell>
              <TableCell><strong>Teléfono</strong></TableCell>
              <TableCell><strong>Email</strong></TableCell>
              <TableCell><strong>Firma</strong></TableCell>
              <TableCell><strong>Acciones</strong></TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {paginatedMedicos.length === 0 ? (
              <TableRow>
                <TableCell colSpan={9} align="center" sx={{ py: 4 }}>
                  <Typography color="text.secondary" sx={emptyStateMessageSx}>
                    {searchTerm ? 'No se encontraron médicos' : 'No hay médicos registrados'}
                  </Typography>
                </TableCell>
              </TableRow>
            ) : (
              paginatedMedicos.map((medico) => (
                <TableRow key={medico.id} hover>
                  <TableCell>{medico.nombre || '-'}</TableCell>
                  <TableCell>{medico.apellido || '-'}</TableCell>
                  <TableCell>{medico.matricula || '-'}</TableCell>
                  <TableCell>
                    {medico.especialidad?.nombre || (medico as any).especialidad_nombre ? (
                      <Chip
                        label={medico.especialidad?.nombre || (medico as any).especialidad_nombre}
                        size="small"
                        color="primary"
                      />
                    ) : (
                      '-'
                    )}
                  </TableCell>
                  <TableCell>
                    <Chip
                      label={
                        medico.ambito_atencion === 'AMBULATORIO'
                          ? 'Solo ambulatorio'
                          : 'Completo'
                      }
                      size="small"
                      variant="outlined"
                      color={medico.ambito_atencion === 'AMBULATORIO' ? 'default' : 'success'}
                    />
                  </TableCell>
                  <TableCell>{medico.telefono || '-'}</TableCell>
                  <TableCell>{medico.email || '-'}</TableCell>
                  <TableCell>
                    <Chip
                      label={medico.tiene_firma ? 'Sí' : 'No'}
                      size="small"
                      color={medico.tiene_firma ? 'success' : 'default'}
                      variant={medico.tiene_firma ? 'filled' : 'outlined'}
                    />
                  </TableCell>
                  <TableCell>
                    {canCreate && (
                      <IconButton
                        size="small"
                        color="primary"
                        onClick={() => handleOpenDialog(medico)}
                      >
                        <Edit />
                      </IconButton>
                    )}
                    {canDelete && (
                      <IconButton
                        size="small"
                        color="error"
                        onClick={() => handleDelete(medico.id)}
                      >
                        <Delete />
                      </IconButton>
                    )}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
        <TablePagination
          component="div"
          count={filteredMedicos.length}
          page={page}
          onPageChange={(_, newPage) => setPage(newPage)}
          rowsPerPage={rowsPerPage}
          onRowsPerPageChange={(e) => {
            setRowsPerPage(parseInt(e.target.value, 10));
            setPage(0);
          }}
          rowsPerPageOptions={[5, 10, 25, 50]}
        />
      </TableContainer>

      <Dialog open={showDialog} onClose={handleCloseDialog} maxWidth="sm" fullWidth>
        <DialogTitle>
          {editingMedico ? 'Editar Médico' : 'Nuevo Médico'}
        </DialogTitle>
        <DialogContent>
          {error && (
            <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError('')}>
              {error}
            </Alert>
          )}
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, pt: 1 }}>
            <TextField
              label="Nombre"
              value={formData.nombre}
              onChange={(e) => setFormData({ ...formData, nombre: e.target.value })}
              fullWidth
              required
            />
            <TextField
              label="Apellido"
              value={formData.apellido}
              onChange={(e) => setFormData({ ...formData, apellido: e.target.value })}
              fullWidth
              required
            />
            <TextField
              label="Matrícula"
              value={formData.matricula}
              onChange={(e) => setFormData({ ...formData, matricula: e.target.value })}
              fullWidth
              required
            />
            <TextField
              select
              label="Especialidad"
              value={formData.especialidad_id}
              onChange={(e) => setFormData({ ...formData, especialidad_id: e.target.value })}
              fullWidth
            >
              <MenuItem value="">Sin especialidad</MenuItem>
              {especialidades.map((esp) => (
                <MenuItem key={esp.id} value={esp.id.toString()}>
                  {esp.nombre}
                </MenuItem>
              ))}
            </TextField>
            <TextField
              select
              label="Ámbito de atención"
              value={formData.ambito_atencion}
              onChange={(e) =>
                setFormData({
                  ...formData,
                  ambito_atencion: e.target.value as 'COMPLETO' | 'AMBULATORIO',
                })
              }
              fullWidth
              helperText="Solo ambulatorio oculta Guardia e Internación en web y app móvil."
              // En teléfono la opción larga pasa a dos líneas en lugar de cortarse con «…».
              sx={{
                '&& .MuiSelect-select.MuiInputBase-input': {
                  whiteSpace: 'normal',
                  overflowWrap: 'anywhere',
                  textOverflow: 'clip',
                },
              }}
            >
              <MenuItem value="COMPLETO" sx={{ whiteSpace: 'normal' }}>
                Completo (ambulatorio, guardia e internación)
              </MenuItem>
              <MenuItem value="AMBULATORIO">Solo ambulatorio</MenuItem>
            </TextField>
            <Autocomplete
              multiple
              options={['CEHTA', 'ICPL'] as const}
              value={formData.sedes}
              onChange={(_e, value) => setFormData({ ...formData, sedes: [...value] })}
              renderInput={(params) => (
                <TextField
                  {...params}
                  label="Sedes"
                  helperText="Vacío = visible en todas. Define en qué clínica atiende."
                />
              )}
            />
            <TextField
              label="Teléfono"
              value={formData.telefono}
              onChange={(e) => setFormData({ ...formData, telefono: e.target.value })}
              fullWidth
              type="tel"
            />
            <TextField
              label="Email"
              value={formData.email}
              onChange={(e) => setFormData({ ...formData, email: e.target.value })}
              fullWidth
              type="email"
            />
            <Box>
              <Typography variant="subtitle2" sx={{ mb: 1 }}>
                Firma digital
              </Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                Queda asociada al médico y se reutiliza en sus consultas/documentos.
                Formatos: JPG, PNG o WEBP (máx. 2 MB).
              </Typography>
              <Button variant="outlined" component="label" disabled={saving}>
                {firmaFile || tieneFirmaActual ? 'Cambiar firma' : 'Subir firma'}
                <input
                  type="file"
                  hidden
                  accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp"
                  onChange={handleFirmaChange}
                />
              </Button>
              {(tieneFirmaActual || firmaFile) && !quitarFirma && (
                <Button
                  color="error"
                  sx={{ ml: 1 }}
                  onClick={handleQuitarFirma}
                  disabled={saving}
                >
                  Quitar firma
                </Button>
              )}
              {firmaFile && (
                <Typography variant="caption" display="block" sx={{ mt: 1 }}>
                  Archivo seleccionado: {firmaFile.name}
                </Typography>
              )}
              {quitarFirma && (
                <Typography variant="caption" color="warning.main" display="block" sx={{ mt: 1 }}>
                  La firma se eliminará al guardar.
                </Typography>
              )}
              {firmaPreviewUrl && (
                <Box
                  component="img"
                  src={firmaPreviewUrl}
                  alt="Vista previa de firma"
                  sx={{
                    mt: 1.5,
                    maxHeight: 180,
                    maxWidth: '100%',
                    objectFit: 'contain',
                    border: '1px solid',
                    borderColor: 'divider',
                    borderRadius: 1,
                    p: 1,
                    bgcolor: 'background.default',
                  }}
                />
              )}
            </Box>
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseDialog} disabled={saving}>
            Cancelar
          </Button>
          <Button
            onClick={handleSave}
            variant="contained"
            disabled={saving || !formData.nombre || !formData.apellido || !formData.matricula}
          >
            {saving ? <CircularProgress size={20} /> : 'Guardar'}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

export default Medicos;






