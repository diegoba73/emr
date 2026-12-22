import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import ProgramacionTurnoForm from './ProgramacionTurnoForm';
import {
  agendarTurnoEstudioDesdeAgenda,
  listElegiblesAgendaEstudio,
  listTiposEstudioComplementario,
} from '../../services/estudiosComplementariosApi';
import { getCirugiaEspecialidades } from '../../services/apiService';
import { listRecursosProcCirugiaAgenda } from '../../utils/recursosEstudio';
import { getHorarios } from '../../services/agendaMedica';
import { apiService } from '../../services/api';
import { apiClient } from '../../services/apiClient';
import type { Paciente } from '../../types';

// Pacientes ficticios (M08c): cobertura real activa, PARTICULAR con id de catálogo,
// afiliación inactiva y ficha sin datos de cobertura.
const mockPacientes: Paciente[] = [
  {
    id: 10,
    nombre: 'Ana',
    apellido: 'ConOS',
    dni: '1',
    fecha_nacimiento: '1990-01-01',
    obra_social: 'OSDE',
    obra_social_id: 2,
    afiliaciones: [{ id: 1, obra_social: 'OSDE', obra_social_id: 2, es_principal: true, activo: true }],
  } as Paciente,
  {
    id: 11,
    nombre: 'Beto',
    apellido: 'Particular',
    dni: '2',
    fecha_nacimiento: '1990-01-01',
    obra_social: 'PARTICULAR',
    obra_social_id: 1,
    afiliaciones: [],
  } as Paciente,
  {
    id: 12,
    nombre: 'Ceci',
    apellido: 'Inactiva',
    dni: '3',
    fecha_nacimiento: '1990-01-01',
    obra_social: 'OSDE',
    obra_social_id: 2,
    afiliaciones: [
      { id: 2, obra_social: 'OSDE', obra_social_id: 2, es_principal: false, activo: false },
      { id: 3, obra_social: ' particular ', obra_social_id: 1, es_principal: true, activo: true },
    ],
  } as Paciente,
  { id: 13, nombre: 'Dani', apellido: 'SinDatos', dni: '4', fecha_nacimiento: '1990-01-01' } as Paciente,
  {
    id: 14,
    nombre: 'Eva',
    apellido: 'OtraOS',
    dni: '5',
    fecha_nacimiento: '1990-01-01',
    obra_social: 'IOMA',
    afiliaciones: [{ id: 4, obra_social: 'IOMA', es_principal: true, activo: true }],
  } as Paciente,
];

const mockData = {
  currentUser: { id: 1, rol: 'SECRETARIA', is_staff: true },
  medicos: [{ id: 1, nombre: 'Juan', apellido: 'Perez', duracion_slot_min: 20 }],
  pacientes: [] as Paciente[],
  recursos: [{ id: 3, nombre: 'Consultorio 3', tipo_recurso: 'CONSULTORIO', activo: true }],
  loadMedicos: jest.fn(),
  loadPacientes: jest.fn(),
  loadRecursos: jest.fn(),
  refreshTurnos: jest.fn(),
};

jest.mock('../../contexts/DataContext', () => ({
  useData: () => mockData,
}));

jest.mock('../common/AsyncAutocomplete', () => ({
  __esModule: true,
  default: ({ label }: { label?: string }) => <div data-testid="async-ac">{label}</div>,
}));

jest.mock('./PacienteAgendaSelect', () => ({
  __esModule: true,
  default: ({ label, onChange }: { label?: string; onChange: (p: unknown) => void }) => (
    <>
      <div data-testid="async-ac">{label}</div>
      {mockPacientes.map((p) => (
        <button key={p.id} type="button" onClick={() => onChange(p)}>
          {`Elegir ${p.apellido}`}
        </button>
      ))}
    </>
  ),
}));

jest.mock('./SlotPickerStaff', () => ({
  __esModule: true,
  default: ({ onChange }: { onChange: (slot: unknown) => void }) => (
    <button
      type="button"
      onClick={() =>
        onChange({
          horario_id: 1,
          inicio: '2026-12-22T10:00:00',
          fin: '2026-12-22T10:20:00',
          duracion_min: 20,
          recurso_id: 3,
          tipo: 'CONSULTA',
        })
      }
    >
      Elegir horario
    </button>
  ),
}));

jest.mock('../../services/estudiosComplementariosApi', () => ({
  __esModule: true,
  listTiposEstudioComplementario: jest.fn(),
  createEstudioComplementario: jest.fn(),
  asignarTurnoEstudio: jest.fn(),
  agendarTurnoEstudioDesdeAgenda: jest.fn(),
  listElegiblesAgendaEstudio: jest.fn(),
}));

jest.mock('../../services/apiService', () => ({
  __esModule: true,
  getCirugiaEspecialidades: jest.fn(),
  getCirugiaProcedimientos: jest.fn(),
  getCirugiaAbordajes: jest.fn(),
}));

jest.mock('../../utils/recursosEstudio', () => ({
  __esModule: true,
  listRecursosProcCirugiaAgenda: jest.fn(),
}));

jest.mock('../../services/agendaMedica', () => ({
  __esModule: true,
  getDiasDisponibles: jest.fn(() => Promise.resolve([])),
  getSlotsMedico: jest.fn(() => Promise.resolve([])),
  getHorarios: jest.fn(),
}));

jest.mock('../../services/api', () => ({
  apiService: {
    createTurno: jest.fn(),
  },
}));

const cobertura = () => screen.getByRole('combobox', { name: 'Cobertura del turno' });

function elegirOpcion(combo: HTMLElement, opcion: string | RegExp) {
  fireEvent.mouseDown(combo);
  fireEvent.click(screen.getByRole('option', { name: opcion }));
}

async function renderForm(props: Partial<React.ComponentProps<typeof ProgramacionTurnoForm>> = {}) {
  const onSuccess = jest.fn();
  render(
    <ProgramacionTurnoForm onCancel={jest.fn()} onSuccess={onSuccess} initialMedicoId={1} {...props} />
  );
  await screen.findByRole('button', { name: 'Crear' });
  return { onSuccess };
}

describe('ProgramacionTurnoForm', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (listTiposEstudioComplementario as jest.Mock).mockResolvedValue([]);
    (listRecursosProcCirugiaAgenda as jest.Mock).mockResolvedValue([]);
    (getCirugiaEspecialidades as jest.Mock).mockResolvedValue([]);
    (listElegiblesAgendaEstudio as jest.Mock).mockImplementation((tipo: number) =>
      Promise.resolve({ tipoEstudio: tipo, medicos: [], salas: [] })
    );
    (getHorarios as jest.Mock).mockResolvedValue([]);
    (apiService.createTurno as jest.Mock).mockResolvedValue({ id: 900 });
    (agendarTurnoEstudioDesdeAgenda as jest.Mock).mockResolvedValue({ id: 901 });
  });

  it('muestra orden paciente → profesional → tipo de actividad', async () => {
    render(<ProgramacionTurnoForm onCancel={jest.fn()} />);
    await waitFor(() => {
      expect(screen.getByText('Consulta médica')).toBeInTheDocument();
    });
    expect(screen.getByTestId('async-ac')).toHaveTextContent(/Paciente/i);
    expect(screen.getAllByText(/Profesional \/ médico/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText('Tipo de actividad').length).toBeGreaterThan(0);
  });

  describe('M08c — cobertura y canal de ventanilla', () => {
    it('consulta presencial con obra social real activa: payload PRESENCIAL/RESERVADO + OBRA_SOCIAL', async () => {
      const { onSuccess } = await renderForm();
      fireEvent.click(screen.getByRole('button', { name: 'Elegir ConOS' }));
      expect(cobertura()).toHaveTextContent('Obra social');
      fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      await waitFor(() => expect(apiService.createTurno).toHaveBeenCalledTimes(1));
      expect(apiService.createTurno).toHaveBeenCalledWith(
        expect.objectContaining({
          paciente_id: 10,
          medico_id: 1,
          recurso_id: 3,
          origen: 'PRESENCIAL',
          estado: 'RESERVADO',
          modalidad_cobertura: 'OBRA_SOCIAL',
        })
      );
      await waitFor(() => expect(onSuccess).toHaveBeenCalled());
    });

    it('PARTICULAR con id de catálogo no es obra social; afiliación inactiva se ignora', async () => {
      await renderForm();
      fireEvent.click(screen.getByRole('button', { name: 'Elegir Particular' }));
      expect(cobertura()).toHaveTextContent('Particular');
      fireEvent.click(screen.getByRole('button', { name: 'Elegir Inactiva' }));
      expect(cobertura()).toHaveTextContent('Particular');
      fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      await waitFor(() => expect(apiService.createTurno).toHaveBeenCalledTimes(1));
      expect(apiService.createTurno).toHaveBeenCalledWith(
        expect.objectContaining({ paciente_id: 12, modalidad_cobertura: 'PARTICULAR' })
      );
    });

    it('con obra social real se puede elegir igual Particular (ventanilla no bloqueada)', async () => {
      await renderForm();
      fireEvent.click(screen.getByRole('button', { name: 'Elegir ConOS' }));
      elegirOpcion(cobertura(), 'Particular');
      fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      await waitFor(() =>
        expect(apiService.createTurno).toHaveBeenCalledWith(
          expect.objectContaining({ paciente_id: 10, modalidad_cobertura: 'PARTICULAR' })
        )
      );
    });

    it('la elección manual no pasa a otro paciente al cambiarlo con el formulario abierto', async () => {
      await renderForm();
      fireEvent.click(screen.getByRole('button', { name: 'Elegir ConOS' }));
      elegirOpcion(cobertura(), 'Particular');
      expect(cobertura()).toHaveTextContent('Particular');
      // Otro paciente con obra social: rige SU sugerencia, no la elección anterior.
      fireEvent.click(screen.getByRole('button', { name: 'Elegir OtraOS' }));
      expect(cobertura()).toHaveTextContent('Obra social');
      // Paciente sin datos: no hereda nada → en blanco.
      fireEvent.click(screen.getByRole('button', { name: 'Elegir SinDatos' }));
      expect(cobertura()).not.toHaveTextContent(/Particular|Obra social/);
      fireEvent.click(screen.getByRole('button', { name: 'Elegir OtraOS' }));
      fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      await waitFor(() =>
        expect(apiService.createTurno).toHaveBeenCalledWith(
          expect.objectContaining({ paciente_id: 14, modalidad_cobertura: 'OBRA_SOCIAL' })
        )
      );
    });

    it('sin datos de cobertura exige una elección válida y nunca envía la modalidad en blanco', async () => {
      await renderForm();
      fireEvent.click(screen.getByRole('button', { name: 'Elegir SinDatos' }));
      fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      expect(
        await screen.findByText('Elegí la cobertura del turno (particular u obra social).')
      ).toBeInTheDocument();
      expect(apiService.createTurno).not.toHaveBeenCalled();
      elegirOpcion(cobertura(), 'Obra social');
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      await waitFor(() =>
        expect(apiService.createTurno).toHaveBeenCalledWith(
          expect.objectContaining({ paciente_id: 13, modalidad_cobertura: 'OBRA_SOCIAL' })
        )
      );
    });

    it('turno telefónico: origen TELEFONO, estado CONFIRMADO y cobertura', async () => {
      await renderForm();
      fireEvent.click(screen.getByRole('button', { name: 'Elegir Particular' }));
      elegirOpcion(screen.getByRole('combobox', { name: 'Origen de la reserva' }), 'Teléfono');
      fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      await waitFor(() => expect(apiService.createTurno).toHaveBeenCalledTimes(1));
      expect(apiService.createTurno).toHaveBeenCalledWith(
        expect.objectContaining({
          origen: 'TELEFONO',
          estado: 'CONFIRMADO',
          modalidad_cobertura: 'PARTICULAR',
        })
      );
    });

    it('sobreturno presencial: es_sobreturno, consultorio de la franja y cobertura', async () => {
      await renderForm({
        initialEsSobreturno: true,
        initialDateTime: new Date(2026, 11, 22, 10, 0),
        initialRecursoId: 3,
      });
      fireEvent.click(screen.getByRole('button', { name: 'Elegir ConOS' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      await waitFor(() => expect(apiService.createTurno).toHaveBeenCalledTimes(1));
      expect(apiService.createTurno).toHaveBeenCalledWith(
        expect.objectContaining({
          paciente_id: 10,
          recurso_id: 3,
          es_sobreturno: true,
          origen: 'PRESENCIAL',
          estado: 'RESERVADO',
          modalidad_cobertura: 'OBRA_SOCIAL',
        })
      );
    });

    it('estudio EXTERNO: origen clínico separado del canal/cobertura del turno', async () => {
      (listTiposEstudioComplementario as jest.Mock).mockResolvedValue([
        { id: 5, nombre: 'Ecocardiograma M08', practica: 'ECO_M08_PRUEBA', activo: true },
      ]);
      (listElegiblesAgendaEstudio as jest.Mock).mockResolvedValue({
        tipoEstudio: 5,
        medicos: [1],
        salas: [3],
      });
      const { onSuccess } = await renderForm({ initialTipo: 'ESTUDIO' });
      fireEvent.click(screen.getByRole('button', { name: 'Elegir Inactiva' }));
      const estudio = screen.getByRole('combobox', { name: /^Estudio/ });
      fireEvent.change(estudio, { target: { value: 'Eco' } });
      fireEvent.click(await screen.findByRole('option', { name: 'Ecocardiograma M08' }));
      await waitFor(() => expect(listElegiblesAgendaEstudio).toHaveBeenCalledWith(5));
      // Deja aplicar el catálogo médico↔tipo (reinicia el horario elegido).
      await act(async () => {
        await Promise.resolve();
      });
      elegirOpcion(screen.getByRole('combobox', { name: 'Origen clínico del estudio' }), 'Externo');
      expect(cobertura()).toHaveTextContent('Particular');
      fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      await waitFor(() => expect(agendarTurnoEstudioDesdeAgenda).toHaveBeenCalledTimes(1));
      expect(agendarTurnoEstudioDesdeAgenda).toHaveBeenCalledWith(
        expect.objectContaining({
          paciente_id: 12,
          recurso_id: 3,
          tipo_estudio: 5,
          origen: 'EXTERNO',
          medico_id: 1,
          origen_turno: 'PRESENCIAL',
          modalidad_cobertura: 'PARTICULAR',
        })
      );
      expect(apiService.createTurno).not.toHaveBeenCalled();
      await waitFor(() => expect(onSuccess).toHaveBeenCalled());
    });
  });

  describe('M08c — catálogo completo del estudio (profesionales y salas)', () => {
    const tiposFicticios = [
      { id: 5, nombre: 'Ecocardiograma M08', practica: 'ECO_M08_PRUEBA', activo: true },
      { id: 6, nombre: 'Doppler M08', practica: 'DOPPLER_M08_PRUEBA', activo: true },
    ];

    function diferido<T>() {
      let resolve!: (v: T) => void;
      let reject!: (e: unknown) => void;
      const promise = new Promise<T>((res, rej) => {
        resolve = res;
        reject = rej;
      });
      return { promise, resolve, reject };
    }

    async function elegirEstudio(texto: string, nombre: string) {
      const estudio = screen.getByRole('combobox', { name: /^Estudio/ });
      fireEvent.change(estudio, { target: { value: texto } });
      fireEvent.click(await screen.findByRole('option', { name: nombre }));
    }

    const flush = () =>
      act(async () => {
        await Promise.resolve();
      });

    beforeEach(() => {
      (listTiposEstudioComplementario as jest.Mock).mockResolvedValue(tiposFicticios);
    });

    it('lectura real paginada: el único profesional y sala habilitados llegan en la 2.ª página', async () => {
      const real = jest.requireActual('../../services/estudiosComplementariosApi');
      (listElegiblesAgendaEstudio as jest.Mock).mockImplementation(real.listElegiblesAgendaEstudio);
      const paginas: Record<string, Record<string, unknown>[][]> = {
        '/estudios-complementarios/medico-tipos/': [
          [{ id: 1, medico: 50, tipo_estudio: 5 }],
          [{ id: 2, medico: 1, tipo_estudio: 5 }],
        ],
        '/estudios-complementarios/tipo-salas/': [
          [{ id: 1, recurso: 60, tipo_estudio: 5 }],
          [{ id: 2, recurso: 3, tipo_estudio: 5 }],
        ],
      };
      const spy = jest
        .spyOn(apiClient, 'get')
        .mockImplementation(((url: string, config?: { params?: { page?: number } }) => {
          const page = Number(config?.params?.page ?? 1);
          const rows = paginas[url]?.[page - 1];
          if (!rows) return Promise.reject(new Error('ruta inesperada'));
          return Promise.resolve({
            data: { next: page < paginas[url].length ? 'https://otro-host.invalid/' : null, results: rows },
          });
        }) as typeof apiClient.get);
      try {
        await renderForm({ initialTipo: 'ESTUDIO' });
        fireEvent.click(screen.getByRole('button', { name: 'Elegir Inactiva' }));
        await elegirEstudio('Eco', 'Ecocardiograma M08');
        await waitFor(() => expect(spy).toHaveBeenCalledTimes(4));
        await flush();
        fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
        fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
        await waitFor(() => expect(agendarTurnoEstudioDesdeAgenda).toHaveBeenCalledTimes(1));
        expect(agendarTurnoEstudioDesdeAgenda).toHaveBeenCalledWith(
          expect.objectContaining({ tipo_estudio: 5, medico_id: 1, recurso_id: 3, paciente_id: 12 })
        );
        expect(spy.mock.calls.some(([url]) => String(url).includes('otro-host'))).toBe(false);
      } finally {
        spy.mockRestore();
      }
    });

    it('si falla el catálogo no ofrece profesionales de toda la clínica ni agenda', async () => {
      (listElegiblesAgendaEstudio as jest.Mock).mockRejectedValue(new Error('Network Error 500 /api/x'));
      await renderForm({ initialTipo: 'ESTUDIO' });
      fireEvent.click(screen.getByRole('button', { name: 'Elegir Inactiva' }));
      await elegirEstudio('Eco', 'Ecocardiograma M08');
      expect(
        await screen.findByText('No se pudo cargar el catálogo de este estudio. Reintentá en unos minutos.')
      ).toBeInTheDocument();
      const profesional = screen.getByRole('combobox', { name: /Profesional \/ médico/ });
      // El preseleccionado (Juan) se descarta: MUI limpia el texto en un efecto posterior.
      await waitFor(() => expect(profesional).toHaveValue(''));
      fireEvent.mouseDown(profesional);
      expect(screen.queryAllByRole('option')).toHaveLength(0);
      fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      expect(await screen.findByText('Seleccioná el profesional / médico.')).toBeInTheDocument();
      expect(agendarTurnoEstudioDesdeAgenda).not.toHaveBeenCalled();
      expect(screen.queryByText(/Network Error/)).toBeNull();
    });

    it('sala del horario fuera del catálogo del estudio: no agenda', async () => {
      (listElegiblesAgendaEstudio as jest.Mock).mockResolvedValue({
        tipoEstudio: 5,
        medicos: [1],
        salas: [4],
      });
      await renderForm({ initialTipo: 'ESTUDIO' });
      fireEvent.click(screen.getByRole('button', { name: 'Elegir Inactiva' }));
      await elegirEstudio('Eco', 'Ecocardiograma M08');
      await waitFor(() => expect(listElegiblesAgendaEstudio).toHaveBeenCalledWith(5));
      await flush();
      fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      expect(
        await screen.findByText('La sala del horario no está habilitada para este estudio.')
      ).toBeInTheDocument();
      expect(agendarTurnoEstudioDesdeAgenda).not.toHaveBeenCalled();
    });

    it('cambio de tipo: descarta la respuesta pendiente del tipo anterior', async () => {
      const tipo5 = diferido<unknown>();
      (listElegiblesAgendaEstudio as jest.Mock).mockImplementation((tipo: number) =>
        tipo === 5 ? tipo5.promise : Promise.resolve({ tipoEstudio: 6, medicos: [1], salas: [3] })
      );
      await renderForm({ initialTipo: 'ESTUDIO' });
      fireEvent.click(screen.getByRole('button', { name: 'Elegir Inactiva' }));
      await elegirEstudio('Eco', 'Ecocardiograma M08');
      await waitFor(() => expect(listElegiblesAgendaEstudio).toHaveBeenCalledWith(5));
      await elegirEstudio('Dop', 'Doppler M08');
      await waitFor(() => expect(listElegiblesAgendaEstudio).toHaveBeenCalledWith(6));
      await flush();
      // Llega tarde la respuesta del tipo 5 (sin profesionales): no debe pisar al tipo 6.
      await act(async () => {
        tipo5.resolve({ tipoEstudio: 5, medicos: [], salas: [] });
        await Promise.resolve();
      });
      fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      await waitFor(() => expect(agendarTurnoEstudioDesdeAgenda).toHaveBeenCalledTimes(1));
      expect(agendarTurnoEstudioDesdeAgenda).toHaveBeenCalledWith(
        expect.objectContaining({ tipo_estudio: 6, medico_id: 1, recurso_id: 3 })
      );
    });

    it('cambio de paciente: cancela la respuesta pendiente y relee para el nuevo', async () => {
      const primera = diferido<unknown>();
      (listElegiblesAgendaEstudio as jest.Mock)
        .mockImplementationOnce(() => primera.promise)
        .mockImplementation(() => Promise.resolve({ tipoEstudio: 5, medicos: [1], salas: [3] }));
      await renderForm({ initialTipo: 'ESTUDIO' });
      fireEvent.click(screen.getByRole('button', { name: 'Elegir ConOS' }));
      await elegirEstudio('Eco', 'Ecocardiograma M08');
      await waitFor(() => expect(listElegiblesAgendaEstudio).toHaveBeenCalledTimes(1));
      fireEvent.click(screen.getByRole('button', { name: 'Elegir Inactiva' }));
      await waitFor(() => expect(listElegiblesAgendaEstudio).toHaveBeenCalledTimes(2));
      await flush();
      // La respuesta vieja (del paciente anterior) falla tarde: no debe bloquear al nuevo.
      await act(async () => {
        primera.reject(new Error('Network Error'));
        await Promise.resolve();
      });
      fireEvent.click(screen.getByRole('button', { name: 'Elegir horario' }));
      fireEvent.click(screen.getByRole('button', { name: 'Crear' }));
      await waitFor(() => expect(agendarTurnoEstudioDesdeAgenda).toHaveBeenCalledTimes(1));
      expect(agendarTurnoEstudioDesdeAgenda).toHaveBeenCalledWith(
        expect.objectContaining({ paciente_id: 12, tipo_estudio: 5, medico_id: 1, recurso_id: 3 })
      );
    });
  });
});
