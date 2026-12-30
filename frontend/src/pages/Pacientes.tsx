import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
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
  Chip,
  Avatar,
  LinearProgress,
  Tooltip,
  Alert,
  useMediaQuery,
} from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import {
  Phone,
  Email,
  Assignment,
  Edit,
} from '@mui/icons-material';
import { useData } from '../contexts/DataContext';
import { Paciente } from '../types';
import SearchAndFilters from '../components/SearchAndFilters';
import PacienteFormDialog from '../components/PacienteFormDialog';
import { canConvertirControlAmbiental, canCreatePaciente, canEditDatosClinicosPaciente, canUpdatePacienteDemographics, esEdicionLimitadaPaciente } from '../utils/permissions';
import { apiService } from '../services/api';
import { formatFechaDisplay } from '../utils/dateFieldFormat';
import PageHeader from '../components/common/PageHeader';
import { emptyStateSx, paginationSx, rowPrimaryIconButtonSx, tableSurfaceSx } from '../components/common/pageLayoutSx';

const Pacientes: React.FC = () => {
  const { currentUser, loadPacientes } = useData();
  const theme = useTheme();
  // Teléfono: filas apiladas con etiquetas (misma información y acciones que la tabla).
  const isPhone = useMediaQuery(theme.breakpoints.down('sm'));
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(25);
  const [searchTerm, setSearchTerm] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');

  const [pacientes, setPacientes] = useState<Paciente[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [formOpen, setFormOpen] = useState(false);
  const [formMode, setFormMode] = useState<'create' | 'edit'>('create');
  const [editingPaciente, setEditingPaciente] = useState<Paciente | null>(null);

  useEffect(() => {
    const q = searchParams.get('q');
    if (q !== null) {
      setSearchTerm(q);
    }
  }, [searchParams]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(searchTerm.trim());
      setPage(0);
    }, 350);
    return () => window.clearTimeout(timer);
  }, [searchTerm]);

  const fetchPacientes = useCallback(async () => {
    if (!currentUser) return;
    setLoading(true);
    setLoadError(null);
    try {
      const response = await apiService.getPacientes({
        page: page + 1,
        page_size: rowsPerPage,
        search: debouncedSearch || undefined,
      });
      setPacientes(response.results ?? []);
      setTotalCount(typeof response.count === 'number' ? response.count : (response.results?.length ?? 0));
    } catch (error: unknown) {
      setPacientes([]);
      setTotalCount(0);
      const err = error as { code?: string; message?: string; response?: { status?: number } };
      if (err?.code === 'ERR_NETWORK' || err?.message === 'Network Error') {
        setLoadError(
          'No se pudo conectar con el backend. Verificá que Docker esté activo: ./emrctl up'
        );
      } else {
        setLoadError('No se pudieron cargar los pacientes. Reintentá en unos segundos.');
      }
    } finally {
      setLoading(false);
    }
  }, [currentUser, page, rowsPerPage, debouncedSearch]);

  useEffect(() => {
    void fetchPacientes();
  }, [fetchPacientes]);

  const handleChangePage = (_event: unknown, newPage: number) => {
    setPage(newPage);
  };

  const handleChangeRowsPerPage = (event: React.ChangeEvent<HTMLInputElement>) => {
    setRowsPerPage(parseInt(event.target.value, 10));
    setPage(0);
  };

  const openPatient360 = (paciente: Paciente) => {
    navigate(`/paciente/${paciente.id}`);
  };

  const openCreate = () => {
    setFormMode('create');
    setEditingPaciente(null);
    setFormOpen(true);
  };

  const openEdit = (paciente: Paciente) => {
    setFormMode('edit');
    setEditingPaciente(paciente);
    setFormOpen(true);
  };

  const handleSaved = () => {
    void fetchPacientes();
    void loadPacientes();
  };

  const formatDate = (dateString: string) => formatFechaDisplay(dateString);

  const getSexoColor = (sexo: string | undefined) => {
    return sexo === 'M' ? 'primary' : 'secondary';
  };

  const canCreate = canCreatePaciente(currentUser);
  const canEdit = canUpdatePacienteDemographics(currentUser);

  const sexoLabel = (sexo: string | undefined) =>
    sexo === 'M' ? 'Masculino' : sexo === 'F' ? 'Femenino' : sexo === 'O' ? 'Otro' : 'Sin dato';

  /** Acciones por paciente (misma lógica en tabla y en vista apilada de teléfono). */
  const renderAcciones = (paciente: Paciente) => (
    <Box sx={{ display: 'flex', gap: 0.75, alignItems: 'center' }}>
      {canEdit && (
        <Tooltip title="Editar datos del paciente">
          <IconButton
            size="small"
            onClick={() => openEdit(paciente)}
            color="default"
            sx={{ border: 1, borderColor: 'divider' }}
          >
            <Edit fontSize="small" />
          </IconButton>
        </Tooltip>
      )}
      <Tooltip title="Ficha del paciente (vista 360)">
        <IconButton
          size="small"
          onClick={() => openPatient360(paciente)}
          sx={rowPrimaryIconButtonSx}
        >
          <Assignment fontSize="small" />
        </IconButton>
      </Tooltip>
    </Box>
  );

  const renderIdentidad = (paciente: Paciente) => (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, minWidth: 0 }}>
      <Avatar
        sx={{
          width: 36,
          height: 36,
          fontSize: '0.8125rem',
          fontWeight: 600,
          bgcolor: (t) => alpha(t.palette.primary.main, t.palette.mode === 'dark' ? 0.2 : 0.1),
          color: 'primary.main',
        }}
      >
        {paciente.nombre?.charAt(0)}{paciente.apellido?.charAt(0)}
      </Avatar>
      <Box sx={{ minWidth: 0 }}>
        <Typography variant="body2" sx={{ fontWeight: 600, overflowWrap: 'anywhere' }}>
          {paciente.nombre} {paciente.apellido}
        </Typography>
        <Typography variant="caption" color="text.secondary">
          ID: {paciente.id}
        </Typography>
        {paciente.es_control_ambiental && (
          <Chip size="small" color="info" variant="outlined" label="Control ambiental" sx={{ ml: 1 }} />
        )}
      </Box>
    </Box>
  );

  const emptyMessage = debouncedSearch
    ? 'No se encontraron pacientes con ese criterio'
    : loadError
      ? 'Sin datos — backend no disponible'
      : 'No hay pacientes registrados';

  if (!currentUser) {
    return (
      <Box>
        <LinearProgress />
        <Typography variant="h6" sx={{ mt: 2 }}>
          Cargando sesión...
        </Typography>
      </Box>
    );
  }

  return (
    <Box className="fade-in" data-demo="page-pacientes">
      <PageHeader
        titulo="Gestión de Pacientes"
        contexto={
          totalCount > 0
            ? `${totalCount.toLocaleString('es-AR')} pacientes en el sistema`
            : 'Administra la información de los pacientes del sistema'
        }
      />

      <SearchAndFilters
        searchTerm={searchTerm}
        onSearchChange={setSearchTerm}
        searchPlaceholder="Buscar por nombre, apellido o DNI..."
        filters={{}}
        onRefresh={() => void fetchPacientes()}
        onAdd={canCreate ? openCreate : undefined}
        addButtonText="Nuevo Paciente"
        totalItems={totalCount}
        filteredItems={pacientes.length}
      />

      {loadError && (
        <Alert
          severity="error"
          sx={{ mb: 2 }}
          action={
            <Button color="inherit" size="small" onClick={() => void fetchPacientes()}>
              Reintentar
            </Button>
          }
        >
          {loadError}
        </Alert>
      )}

      {loading && <LinearProgress sx={{ mb: 1 }} />}

      <Paper variant="outlined" sx={tableSurfaceSx}>
        {isPhone ? (
          <Box component="ul" aria-label="Listado de pacientes" sx={{ listStyle: 'none', m: 0, p: 0 }}>
            {!loading && pacientes.length === 0 ? (
              <Box component="li" sx={emptyStateSx}>
                <Typography variant="body2">{emptyMessage}</Typography>
              </Box>
            ) : (
              pacientes.map((paciente) => (
                <Box
                  component="li"
                  key={paciente.id}
                  sx={{ px: 1.5, py: 1.25, borderBottom: 1, borderColor: 'divider', '&:last-of-type': { borderBottom: 0 } }}
                >
                  <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 1 }}>
                    {renderIdentidad(paciente)}
                    {renderAcciones(paciente)}
                  </Box>
                  <Box
                    component="dl"
                    sx={{
                      display: 'grid',
                      gridTemplateColumns: 'max-content 1fr',
                      columnGap: 1.5,
                      rowGap: 0.25,
                      m: 0,
                      mt: 1,
                      fontSize: '0.8125rem',
                      '& dt': { color: 'text.secondary' },
                      '& dd': { m: 0, minWidth: 0, overflowWrap: 'anywhere' },
                    }}
                  >
                    <dt>DNI</dt>
                    <dd><strong>{paciente.dni || 'N/A'}</strong></dd>
                    <dt>Fecha Nac.</dt>
                    <dd>{formatDate(paciente.fecha_nacimiento)}</dd>
                    <dt>Sexo</dt>
                    <dd>{sexoLabel(paciente.sexo)}</dd>
                    <dt>Teléfono</dt>
                    <dd>{paciente.telefono || 'N/A'}</dd>
                    <dt>Email</dt>
                    <dd>{paciente.email || 'N/A'}</dd>
                    <dt>Obra Social</dt>
                    <dd>
                      {paciente.obra_social || 'Sin obra social'}
                      {paciente.numero_afiliado ? ` · N° ${paciente.numero_afiliado}` : ''}
                    </dd>
                  </Box>
                </Box>
              ))
            )}
          </Box>
        ) : (
        <TableContainer sx={{ maxHeight: 600 }}>
          <Table stickyHeader size="small">
            <TableHead>
              <TableRow>
                <TableCell>Paciente</TableCell>
                <TableCell>DNI</TableCell>
                <TableCell>Fecha Nac.</TableCell>
                <TableCell>Sexo</TableCell>
                <TableCell>Contacto</TableCell>
                <TableCell>Obra Social</TableCell>
                <TableCell align="right">Acciones</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {!loading && pacientes.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={7} align="center" sx={emptyStateSx}>
                    <Typography variant="body2" color="text.secondary">
                      {emptyMessage}
                    </Typography>
                  </TableCell>
                </TableRow>
              ) : (
                pacientes.map((paciente) => (
                  <TableRow key={paciente.id} hover>
                    <TableCell>{renderIdentidad(paciente)}</TableCell>
                    <TableCell>
                      <Typography variant="body2" sx={{ fontWeight: 600 }}>
                        {paciente.dni || 'N/A'}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <Typography variant="body2">
                        {formatDate(paciente.fecha_nacimiento)}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <Chip
                        label={sexoLabel(paciente.sexo)}
                        color={getSexoColor(paciente.sexo)}
                        size="small"
                        variant="outlined"
                      />
                    </TableCell>
                    <TableCell>
                      <Box>
                        <Typography variant="body2" sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                          <Phone sx={{ fontSize: 14 }} />
                          {paciente.telefono || 'N/A'}
                        </Typography>
                        <Typography variant="body2" sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                          <Email sx={{ fontSize: 14 }} />
                          {paciente.email || 'N/A'}
                        </Typography>
                      </Box>
                    </TableCell>
                    <TableCell>
                      <Typography variant="body2">
                        {paciente.obra_social || 'Sin obra social'}
                      </Typography>
                      {paciente.numero_afiliado && (
                        <Typography variant="caption" color="text.secondary">
                          N° {paciente.numero_afiliado}
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell align="right">
                      <Box sx={{ display: 'inline-flex' }}>{renderAcciones(paciente)}</Box>
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        </TableContainer>
        )}
        <TablePagination
          rowsPerPageOptions={[10, 25, 50, 100]}
          component="div"
          count={totalCount}
          rowsPerPage={rowsPerPage}
          page={page}
          onPageChange={handleChangePage}
          onRowsPerPageChange={handleChangeRowsPerPage}
          labelRowsPerPage="Filas por página:"
          labelDisplayedRows={({ from, to, count }) => `${from}-${to} de ${count !== -1 ? count : `más de ${to}`}`}
          sx={paginationSx}
        />
      </Paper>

      <PacienteFormDialog
        open={formOpen}
        mode={formMode}
        paciente={editingPaciente}
        puedeConvertir={canConvertirControlAmbiental(currentUser)}
        clinicosSoloLectura={formMode === 'edit' && !canEditDatosClinicosPaciente(currentUser)}
        identidadSinCuentaSoloLectura={esEdicionLimitadaPaciente(currentUser)}
        onClose={() => setFormOpen(false)}
        onSaved={handleSaved}
        onUseExisting={(p) => {
          setFormOpen(false);
          openPatient360(p);
        }}
      />
    </Box>
  );
};

export default Pacientes;
