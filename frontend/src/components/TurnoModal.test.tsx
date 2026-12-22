import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import TurnoModal from './TurnoModal';
import { apiClient } from '../services/apiClient';

const mockCancelarTurno = jest.fn();
const mockMarcarNoAsistioTurno = jest.fn();
const mockGetTurno = jest.fn();
const mockReprogramarTurno = jest.fn();
const mockUpdateTurno = jest.fn();

jest.mock('../services/api', () => ({
  apiService: {
    getTurno: (...args: unknown[]) => mockGetTurno(...args),
    cancelarTurno: (...args: unknown[]) => mockCancelarTurno(...args),
    marcarNoAsistioTurno: (...args: unknown[]) => mockMarcarNoAsistioTurno(...args),
    reprogramarTurno: (...args: unknown[]) => mockReprogramarTurno(...args),
    updateTurno: (...args: unknown[]) => mockUpdateTurno(...args),
    createTurno: jest.fn(),
    confirmarTurno: jest.fn(),
    marcarRealizadoTurno: jest.fn(),
    iniciarAtencionTurno: jest.fn(),
    createAtencion: jest.fn(),
    getAtenciones: jest.fn().mockResolvedValue([]),
  },
}));

const mockUsuarioAdmin = { id: 1, rol: 'ADMIN', is_staff: true, is_superuser: true };
const mockData: {
  recursos: unknown[];
  pacientes: unknown[];
  medicos: unknown[];
  currentUser: Record<string, unknown>;
  loadPacientes: jest.Mock;
  loadRecursos: jest.Mock;
  loadMedicos: jest.Mock;
  refreshAll: jest.Mock;
  refreshTurnos: jest.Mock;
} = {
  recursos: [{ id: 1, nombre: 'Consultorio 1', tipo_recurso: 'CONSULTORIO', activo: true }],
  pacientes: [],
  medicos: [],
  currentUser: mockUsuarioAdmin,
  loadPacientes: jest.fn(),
  loadRecursos: jest.fn(),
  loadMedicos: jest.fn(),
  refreshAll: jest.fn(),
  refreshTurnos: jest.fn(),
};

jest.mock('../contexts/DataContext', () => ({
  useData: () => mockData,
}));

const mockAsignarTurnoEstudio = jest.fn();
const mockAgendarDesdeAgenda = jest.fn();
const mockListTipos = jest.fn();
const mockListSalasEstudio = jest.fn();

// listElegiblesAgendaEstudio queda real: el catálogo se sirve paginado por apiClient.get.
jest.mock('../services/estudiosComplementariosApi', () => ({
  ...jest.requireActual('../services/estudiosComplementariosApi'),
  asignarTurnoEstudio: (...a: unknown[]) => mockAsignarTurnoEstudio(...a),
  agendarTurnoEstudioDesdeAgenda: (...a: unknown[]) => mockAgendarDesdeAgenda(...a),
  listTiposEstudioComplementario: (...a: unknown[]) => mockListTipos(...a),
}));

type PaginaCatalogo = Record<string, unknown>[] | 'error';
const mockCatalogo: { medicos: PaginaCatalogo[]; salas: PaginaCatalogo[] } = {
  medicos: [],
  salas: [],
};
function responderCatalogo(paginas: PaginaCatalogo[], page: number) {
  const p = paginas[page - 1];
  if (p === undefined || p === 'error') return Promise.reject(new Error('Network Error 500 /api/x'));
  return Promise.resolve({
    data: {
      count: 999,
      next: page < paginas.length ? `https://otro-host.invalid/?page=${page + 1}` : null,
      results: p,
    },
  });
}

jest.mock('../utils/recursosEstudio', () => ({
  ...jest.requireActual('../utils/recursosEstudio'),
  listRecursosEstudioAgenda: (...a: unknown[]) => mockListSalasEstudio(...a),
}));

jest.mock('./common/AsyncAutocomplete', () => ({
  __esModule: true,
  default: () => null,
}));

jest.mock('./turnos/PacienteAgendaSelect', () => ({
  __esModule: true,
  default: () => null,
}));

jest.mock('../modules/atenciones/components/AtencionDetailDrawer', () => ({
  __esModule: true,
  default: () => null,
}));

jest.mock('./turnos/SlotPickerStaff', () => ({
  __esModule: true,
  default: ({
    onChange,
  }: {
    onChange: (slot: {
      horario_id: number;
      inicio: string;
      fin: string;
      duracion_min: number;
      tipo: 'CONSULTA';
    }) => void;
  }) => (
    <button
      type="button"
      onClick={() =>
        onChange({
          horario_id: 1,
          inicio: '2026-06-21T11:00:00',
          fin: '2026-06-21T11:20:00',
          duracion_min: 20,
          tipo: 'CONSULTA',
        })
      }
    >
      Elegir slot mock
    </button>
  ),
}));

const baseTurno = {
  id: 42,
  estado: 'CONFIRMADO',
  medico_id: 1,
  recurso_id: 1,
  paciente_id: 10,
  fecha_hora_inicio: '2026-06-20T10:00:00',
  fecha_hora_fin: '2026-06-20T11:00:00',
  medico: { id: 1, nombre: 'Juan', apellido: 'Perez' },
  recurso: { id: 1, nombre: 'Consultorio 1', tipo_recurso: 'CONSULTORIO' },
  paciente: { id: 10, nombre: 'Ana', apellido: 'Lopez' },
};

function getMotivoDialog(title: string): HTMLElement {
  return screen.getByRole('dialog', { name: title });
}

function renderTurnoModal(props: Partial<React.ComponentProps<typeof TurnoModal>> = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={queryClient}>
        <TurnoModal
          open
          onClose={jest.fn()}
          editingTurno={baseTurno}
          onSuccess={jest.fn()}
          {...props}
        />
      </QueryClientProvider>
    </MemoryRouter>
  );
}

describe('TurnoModal motivo dialog', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockData.currentUser = mockUsuarioAdmin;
    mockData.pacientes = [];
    mockData.medicos = [];
    mockData.loadPacientes.mockResolvedValue(undefined);
    mockData.loadRecursos.mockResolvedValue(undefined);
    mockData.loadMedicos.mockResolvedValue(undefined);
    mockData.refreshAll.mockResolvedValue(undefined);
    mockData.refreshTurnos.mockResolvedValue(undefined);
    mockGetTurno.mockResolvedValue(baseTurno);
    mockCancelarTurno.mockResolvedValue({
      turno: { ...baseTurno, estado: 'CANCELADO' },
      message: 'Turno cancelado',
    });
    mockMarcarNoAsistioTurno.mockResolvedValue({ turno: baseTurno, message: 'OK' });
  });

  it('muestra reprogramar para secretaría/admin y no muestra actualizar', async () => {
    renderTurnoModal();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Reprogramar turno' })).toBeInTheDocument();
    });
    expect(screen.queryByRole('button', { name: 'Actualizar turno' })).not.toBeInTheDocument();
  });

  it('en detalle de estudio muestra siempre el nombre del estudio', async () => {
    const estudioTurno = {
      ...baseTurno,
      recurso: { id: 2, nombre: 'Sala RX', tipo_recurso: 'SALA_PROCEDIMIENTO' },
      recurso_id: 2,
      medico: null,
      medico_id: null,
      motivo_reserva: 'Estudio: RX Tórax',
      estudio_complementario: {
        id: 99,
        estado: 'CONFIRMADO',
        tipo_actividad: 'ESTUDIO',
        tipo_estudio_nombre: 'RX Tórax',
      },
    };
    mockGetTurno.mockResolvedValue(estudioTurno);
    renderTurnoModal({ editingTurno: estudioTurno as never });
    expect(await screen.findByText(/Estudio: RX Tórax/i)).toBeInTheDocument();
    expect(screen.getByDisplayValue('RX Tórax')).toBeInTheDocument();
  });

  it('reprograma eligiendo horario libre + motivo, sin abrir WhatsApp', async () => {
    const onSuccess = jest.fn();
    mockReprogramarTurno.mockResolvedValue({
      turno: { ...baseTurno, id: 99, fecha_hora_inicio: '2026-06-21T11:00:00' },
      message: 'Turno reprogramado',
      notificacion: {
        whatsapp_enviado: false,
        whatsapp_url: 'https://wa.me/5491112345678?text=hola',
        push_enviados: 0,
      },
    });
    window.open = jest.fn();
    renderTurnoModal({ onSuccess });
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Reprogramar turno' })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: 'Reprogramar turno' }));
    const dialog = screen.getByRole('dialog', { name: 'Reprogramar turno' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Elegir slot mock' }));
    fireEvent.change(within(dialog).getByLabelText(/Motivo de reprogramación/i), {
      target: { value: 'Paciente pidió otro día' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Reprogramar' }));
    await waitFor(() => {
      expect(mockReprogramarTurno).toHaveBeenCalledWith(
        42,
        expect.objectContaining({
          motivo: 'Paciente pidió otro día',
          fecha_hora_inicio: expect.stringMatching(/2026-06-21T11:00/),
        })
      );
    });
    await waitFor(() => expect(onSuccess).toHaveBeenCalled());
    expect(window.open).not.toHaveBeenCalled();
  });

  it('abre modal al cancelar turno y no llama API si se cancela', async () => {
    renderTurnoModal();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Cancelar turno' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar turno' }));
    const dialog = getMotivoDialog('Cancelar turno');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));

    await waitFor(() => {
      expect(screen.queryByRole('heading', { name: 'Cancelar turno' })).not.toBeInTheDocument();
    });
    expect(mockCancelarTurno).not.toHaveBeenCalled();
  });

  it('confirma cancelación con motivo trim y llama API', async () => {
    const onSuccess = jest.fn();
    renderTurnoModal({ onSuccess });
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Cancelar turno' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar turno' }));
    const dialog = getMotivoDialog('Cancelar turno');
    fireEvent.change(within(dialog).getByRole('textbox'), {
      target: { value: '  Paciente avisó  ' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar turno' }));

    await waitFor(() => {
      expect(mockCancelarTurno).toHaveBeenCalledWith(42, 'Paciente avisó');
    });
    await waitFor(() => expect(onSuccess).toHaveBeenCalled());
  });

  it('deshabilita confirmar con motivo vacío en cancelación', async () => {
    renderTurnoModal();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Cancelar turno' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar turno' }));
    const dialog = getMotivoDialog('Cancelar turno');
    const confirmar = within(dialog).getByRole('button', { name: 'Cancelar turno' });
    expect(confirmar).toBeDisabled();
    fireEvent.click(confirmar);
    expect(mockCancelarTurno).not.toHaveBeenCalled();
  });

  it('muestra error seguro de API al cancelar sin cerrar el modal', async () => {
    mockCancelarTurno.mockRejectedValue(new Error('Error de red'));
    renderTurnoModal();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Cancelar turno' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar turno' }));
    const dialog = getMotivoDialog('Cancelar turno');
    fireEvent.change(within(dialog).getByRole('textbox'), {
      target: { value: 'Motivo válido' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar turno' }));

    await waitFor(() => {
      // Plain Error(msg) from apiService: se muestra el mensaje, no el fallback genérico.
      expect(within(dialog).getByText('Error de red')).toBeInTheDocument();
    });
    expect(screen.getByRole('heading', { name: 'Cancelar turno' })).toBeInTheDocument();
  });

  it('impide doble envío mientras la API está en curso', async () => {
    let resolveCancel!: (value: unknown) => void;
    mockCancelarTurno.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveCancel = resolve;
        })
    );
    renderTurnoModal();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Cancelar turno' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar turno' }));
    const dialog = getMotivoDialog('Cancelar turno');
    fireEvent.change(within(dialog).getByRole('textbox'), {
      target: { value: 'Motivo' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar turno' }));

    await waitFor(() => {
      expect(within(dialog).getByRole('button', { name: 'Cancelar turno' })).toBeDisabled();
    });

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar turno' }));
    expect(mockCancelarTurno).toHaveBeenCalledTimes(1);

    resolveCancel({ turno: baseTurno, message: 'OK' });
    await waitFor(() => {
      expect(screen.queryByRole('heading', { name: 'Cancelar turno' })).not.toBeInTheDocument();
    });
  });

  it('no muestra cancelar turno si el turno está REALIZADO', async () => {
    renderTurnoModal({
      editingTurno: { ...baseTurno, estado: 'REALIZADO' },
    });
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Cancelar turno' })).not.toBeInTheDocument();
    });
  });

  it('abre modal no asistió con valor inicial y llama API', async () => {
    renderTurnoModal();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'No asistió' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'No asistió' }));
    const dialog = getMotivoDialog('Registrar no asistencia');
    expect(within(dialog).getByRole('textbox')).toHaveValue('No asistió');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Confirmar' }));

    await waitFor(() => {
      expect(mockMarcarNoAsistioTurno).toHaveBeenCalledWith(42, 'No asistió');
    });
  });

  it('M08c: una edición no muestra ni envía canal/cobertura de alta', async () => {
    renderTurnoModal();
    await screen.findByRole('button', { name: 'Reprogramar turno' });
    expect(screen.queryByRole('combobox', { name: 'Cobertura del turno' })).toBeNull();
  });
});

describe('TurnoModal — M08c estudio fijo: profesional/sala habilitados, cobertura y reasignación', () => {
  const pacienteOs = {
    id: 10,
    nombre: 'Ana',
    apellido: 'Lopez',
    dni: '1',
    obra_social: 'OSDE',
    afiliaciones: [{ id: 1, obra_social: 'OSDE', es_principal: true, activo: true }],
  };
  const pacienteParticularConId = {
    id: 10,
    nombre: 'Ana',
    apellido: 'Lopez',
    dni: '1',
    obra_social: 'PARTICULAR',
    obra_social_id: 1,
    afiliaciones: [],
  };
  const estudio = {
    id: 5,
    paciente_id: 10,
    tipo_estudio: 5,
    tipo_estudio_nombre: 'Ecocardiograma',
    estado: 'CONFIRMADO',
    tipo_actividad: 'ESTUDIO',
    origen: 'EXTERNO',
  };

  function renderEstudio(props: Partial<React.ComponentProps<typeof TurnoModal>> = {}) {
    const onSuccess = jest.fn();
    const onClose = jest.fn();
    renderTurnoModal({
      editingTurno: undefined,
      initialAgendaTipo: 'estudio',
      initialEstudio: estudio as never,
      selectedDateTime: new Date(2026, 11, 22, 10, 0),
      onSuccess,
      onClose,
      ...props,
    });
    return { onSuccess, onClose };
  }

  let catalogoSpy: jest.SpyInstance;

  async function elegirProfesional(nombre: string) {
    const input = await screen.findByRole('combobox', { name: /Profesional del estudio/ });
    await waitFor(() => expect(input).not.toBeDisabled());
    fireEvent.change(input, { target: { value: nombre.slice(0, 2) } });
    fireEvent.click(await screen.findByRole('option', { name: nombre }));
  }

  beforeEach(() => {
    jest.clearAllMocks();
    mockData.currentUser = mockUsuarioAdmin;
    mockData.pacientes = [pacienteOs];
    mockData.medicos = [
      { id: 7, nombre: 'Laura', apellido: 'Eco', activo: true },
      { id: 8, nombre: 'Pedro', apellido: 'Rx', activo: true },
    ];
    mockData.loadPacientes.mockResolvedValue(undefined);
    mockData.loadRecursos.mockResolvedValue(undefined);
    mockData.loadMedicos.mockResolvedValue(undefined);
    mockData.refreshTurnos.mockResolvedValue(undefined);
    mockListTipos.mockResolvedValue([{ id: 5, nombre: 'Ecocardiograma', activo: true }]);
    mockListSalasEstudio.mockResolvedValue([
      { id: 3, nombre: 'Sala RX', ubicacion: 'PB', activo: true },
      { id: 4, nombre: 'Sala Eco', ubicacion: 'PB', activo: true },
    ]);
    // Catálogo: Laura (7) + Sala Eco (4) hacen el tipo 5; Pedro (8) solo el tipo 6.
    mockCatalogo.medicos = [
      [
        { id: 1, medico: 7, tipo_estudio: 5 },
        { id: 2, medico: 8, tipo_estudio: 6 },
      ],
    ];
    mockCatalogo.salas = [[{ id: 1, tipo_estudio: 5, recurso: 4 }]];
    const getOriginal = apiClient.get.bind(apiClient);
    catalogoSpy = jest
      .spyOn(apiClient, 'get')
      .mockImplementation(((url: string, config?: { params?: { page?: number } }) => {
        const page = Number(config?.params?.page ?? 1);
        if (url === '/estudios-complementarios/medico-tipos/') {
          return responderCatalogo(mockCatalogo.medicos, page);
        }
        if (url === '/estudios-complementarios/tipo-salas/') {
          return responderCatalogo(mockCatalogo.salas, page);
        }
        return getOriginal(url, config);
      }) as typeof apiClient.get);
    mockAsignarTurnoEstudio.mockResolvedValue({ id: 5 });
  });

  afterEach(() => {
    catalogoSpy.mockRestore();
  });

  const llamadasCatalogo = () =>
    catalogoSpy.mock.calls.filter(([url]) => String(url).startsWith('/estudios-complementarios/'));

  it('solo ofrece profesional y sala habilitados y envía la asignación con cobertura sugerida', async () => {
    const { onSuccess, onClose } = renderEstudio();
    const sala = await screen.findByRole('combobox', { name: /^Sala de estudio/ });
    await waitFor(() => expect(sala).toHaveTextContent('Sala Eco (PB)'));
    fireEvent.mouseDown(sala);
    expect(screen.queryByRole('option', { name: /Sala RX/ })).toBeNull();
    fireEvent.click(screen.getByRole('option', { name: 'Sala Eco (PB)' }));

    const input = await screen.findByRole('combobox', { name: /Profesional del estudio/ });
    await waitFor(() => expect(input).not.toBeDisabled());
    fireEvent.change(input, { target: { value: 'R' } });
    expect(screen.queryByRole('option', { name: 'Rx, Pedro' })).toBeNull();
    await elegirProfesional('Eco, Laura');

    expect(screen.getByRole('combobox', { name: 'Cobertura del turno' })).toHaveTextContent(
      'Obra social'
    );
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar turno de estudio' }));
    await waitFor(() => expect(mockAsignarTurnoEstudio).toHaveBeenCalledTimes(1));
    const [id, payload] = mockAsignarTurnoEstudio.mock.calls[0];
    expect(id).toBe(5);
    expect(payload).toEqual(
      expect.objectContaining({
        recurso_id: 4,
        medico_id: 7,
        origen_turno: 'PRESENCIAL',
        modalidad_cobertura: 'OBRA_SOCIAL',
      })
    );
    expect(payload).not.toHaveProperty('sesion_id');
    await waitFor(() => expect(onSuccess).toHaveBeenCalled());
    expect(onClose).toHaveBeenCalled();
  });

  it('PARTICULAR con id de catálogo: sugiere Particular (no obra social)', async () => {
    mockData.pacientes = [pacienteParticularConId];
    renderEstudio();
    await elegirProfesional('Eco, Laura');
    expect(screen.getByRole('combobox', { name: 'Cobertura del turno' })).toHaveTextContent(
      'Particular'
    );
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar turno de estudio' }));
    await waitFor(() =>
      expect(mockAsignarTurnoEstudio).toHaveBeenCalledWith(
        5,
        expect.objectContaining({ modalidad_cobertura: 'PARTICULAR' })
      )
    );
  });

  it('sin datos de cobertura del paciente exige elegirla antes de asignar', async () => {
    mockData.pacientes = [];
    renderEstudio();
    await elegirProfesional('Eco, Laura');
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar turno de estudio' }));
    expect(
      await screen.findByText('Elegí la cobertura del turno (particular u obra social).')
    ).toBeInTheDocument();
    expect(mockAsignarTurnoEstudio).not.toHaveBeenCalled();
  });

  it('reasignación tras «No asistiré»: envía sesion_id y conserva canal/cobertura del turno original', async () => {
    renderEstudio({
      reasignacionSesion: {
        sesion_id: 11,
        numero_sesion: 1,
        turno_origen: 'TELEFONO',
        turno_modalidad_cobertura: 'PARTICULAR',
      },
    });
    expect(await screen.findByText(/Reasignación de la sesión 1/)).toBeInTheDocument();
    expect(screen.queryByRole('combobox', { name: 'Cobertura del turno' })).toBeNull();
    expect(screen.getByDisplayValue('Teléfono')).toBeInTheDocument();
    await elegirProfesional('Eco, Laura');
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar turno de estudio' }));
    await waitFor(() => expect(mockAsignarTurnoEstudio).toHaveBeenCalledTimes(1));
    expect(mockAsignarTurnoEstudio).toHaveBeenCalledWith(
      5,
      expect.objectContaining({
        sesion_id: 11,
        recurso_id: 4,
        medico_id: 7,
        origen_turno: 'TELEFONO',
        modalidad_cobertura: 'PARTICULAR',
      })
    );
  });

  it('M08c paginado: reasignación con sesión real cuyo único profesional y sala llegan en la 2.ª página', async () => {
    mockData.medicos = [
      { id: 7, nombre: 'Laura', apellido: 'Eco', activo: true },
      { id: 8, nombre: 'Pedro', apellido: 'Rx', activo: true },
      { id: 9, nombre: 'Sofia', apellido: 'Doppler', activo: true },
    ];
    // Página 1: Laura (tipo 5) y filas de otro tipo; página 2: Sofía. Sala Eco (4) solo en la 2.ª.
    mockCatalogo.medicos = [
      [
        { id: 1, medico: 7, tipo_estudio: 5 },
        { id: 2, medico: 8, tipo_estudio: 6 },
      ],
      [{ id: 3, medico: 9, tipo_estudio: 5 }],
    ];
    mockCatalogo.salas = [[{ id: 1, tipo_estudio: 6, recurso: 3 }], [{ id: 2, tipo_estudio: 5, recurso: 4 }]];
    renderEstudio({
      reasignacionSesion: {
        sesion_id: 11,
        numero_sesion: 1,
        turno_origen: 'TELEFONO',
        turno_modalidad_cobertura: 'PARTICULAR',
      },
    });
    const sala = await screen.findByRole('combobox', { name: /^Sala de estudio/ });
    await waitFor(() => expect(sala).toHaveTextContent('Sala Eco (PB)'));
    fireEvent.mouseDown(sala);
    expect(screen.queryByRole('option', { name: /Sala RX/ })).toBeNull();
    fireEvent.click(screen.getByRole('option', { name: 'Sala Eco (PB)' }));

    // La primera página no se pierde (Laura) y la segunda suma a Sofía; Pedro (tipo 6) nunca.
    const input = await screen.findByRole('combobox', { name: /Profesional del estudio/ });
    await waitFor(() => expect(input).not.toBeDisabled());
    fireEvent.mouseDown(input);
    expect(await screen.findByRole('option', { name: 'Eco, Laura' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Doppler, Sofia' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'Rx, Pedro' })).toBeNull();
    fireEvent.click(screen.getByRole('option', { name: 'Doppler, Sofia' }));

    fireEvent.click(screen.getByRole('button', { name: 'Confirmar turno de estudio' }));
    await waitFor(() => expect(mockAsignarTurnoEstudio).toHaveBeenCalledTimes(1));
    expect(mockAsignarTurnoEstudio).toHaveBeenCalledWith(
      5,
      expect.objectContaining({
        sesion_id: 11,
        recurso_id: 4,
        medico_id: 9,
        origen_turno: 'TELEFONO',
        modalidad_cobertura: 'PARTICULAR',
      })
    );
    // Lectura por tipo, ruta local fija y página explícita (no sigue el host de `next`).
    for (const [, config] of llamadasCatalogo()) {
      expect(config.params).toEqual(expect.objectContaining({ tipo_estudio: 5 }));
    }
    expect(llamadasCatalogo().map(([, c]) => c.params.page).sort()).toEqual([1, 1, 2, 2]);
  });

  it('M08c paginado: si falla una página posterior no ofrece lista parcial ni asigna', async () => {
    mockCatalogo.medicos = [[{ id: 1, medico: 7, tipo_estudio: 5 }], 'error'];
    renderEstudio({
      reasignacionSesion: {
        sesion_id: 11,
        numero_sesion: 1,
        turno_origen: 'TELEFONO',
        turno_modalidad_cobertura: 'PARTICULAR',
      },
    });
    expect(
      await screen.findByText(/No se pudo verificar qué profesional y sala corresponden/)
    ).toBeInTheDocument();
    const input = screen.getByRole('combobox', { name: /Profesional del estudio/ });
    expect(input).toBeDisabled();
    expect(screen.queryByRole('option', { name: 'Eco, Laura' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar turno de estudio' }));
    await waitFor(() => expect(mockAsignarTurnoEstudio).not.toHaveBeenCalled());
    expect(screen.queryByText(/Network Error/)).toBeNull();
  });

  it('sin profesional habilitado no se puede asignar (nunca uno de otro estudio)', async () => {
    mockCatalogo.medicos = [[{ id: 2, medico: 8, tipo_estudio: 6 }]];
    renderEstudio();
    expect(
      await screen.findByText(
        'No hay profesionales habilitados para este estudio en el catálogo de agenda.'
      )
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar turno de estudio' }));
    expect(
      await screen.findByText('Seleccioná el médico del estudio (catálogo agenda).')
    ).toBeInTheDocument();
    expect(mockAsignarTurnoEstudio).not.toHaveBeenCalled();
  });

  it('rol médico no habilitado para el estudio: lo bloquea con mensaje claro', async () => {
    mockData.currentUser = {
      id: 3,
      rol: 'MEDICO',
      first_name: 'Pedro',
      last_name: 'Rx',
      medico: { id: 8, nombre: 'Pedro', apellido: 'Rx', matricula: 'M8' },
    };
    renderEstudio();
    const sala = await screen.findByRole('combobox', { name: /^Sala de estudio/ });
    await waitFor(() => expect(sala).toHaveTextContent('Sala Eco (PB)'));
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar turno de estudio' }));
    expect(
      await screen.findByText('El profesional elegido no está habilitado para este estudio.')
    ).toBeInTheDocument();
    expect(mockAsignarTurnoEstudio).not.toHaveBeenCalled();
  });

  it('si no se pudo verificar el catálogo, no asigna y avisa sin detalles técnicos', async () => {
    mockCatalogo.medicos = ['error'];
    renderEstudio();
    expect(
      await screen.findByText(/No se pudo verificar qué profesional y sala corresponden/)
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar turno de estudio' }));
    await waitFor(() => expect(mockAsignarTurnoEstudio).not.toHaveBeenCalled());
    expect(screen.queryByText(/Network Error/)).toBeNull();
  });
});
