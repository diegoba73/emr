import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import PatientDashboard, { mapTimelineEvent } from './PatientDashboard';
import type { PacienteTimelineEvent, User } from '../../types';
import { useData } from '../../contexts/DataContext';
import { listSolicitudesExamen } from '../../services/limsApi';
import { listEstudiosMicrobiologia } from '../../services/limsMicroApi';
import { apiService } from '../../services/api';
import { getInternaciones } from '../../services/apiService';

const mockNavigate = jest.fn();
jest.mock('react-router-dom', () => ({
  ...jest.requireActual('react-router-dom'),
  useNavigate: () => mockNavigate,
}));
jest.mock('../../contexts/DataContext', () => ({ useData: jest.fn() }));
jest.mock('../../services/limsApi', () => ({ listSolicitudesExamen: jest.fn() }));
jest.mock('../../services/limsMicroApi', () => ({
  listEstudiosMicrobiologia: jest.fn(),
}));
jest.mock('../../services/api', () => ({
  apiService: {
    getAtenciones: jest.fn(),
    getPacienteTimeline: jest.fn(),
  },
}));
jest.mock('../../services/apiService', () => ({ getInternaciones: jest.fn() }));
jest.mock('../PatientIntegratedView', () => () => null);
jest.mock('../PacienteFormDialog', () => () => null);
jest.mock('./ProblemasClinicosPanel', () => () => null);

beforeEach(() => {
  jest.clearAllMocks();
  (getInternaciones as jest.Mock).mockResolvedValue([]);
  (apiService.getAtenciones as jest.Mock).mockResolvedValue({ results: [] });
  (apiService.getPacienteTimeline as jest.Mock).mockResolvedValue([]);
  (listSolicitudesExamen as jest.Mock).mockResolvedValue([]);
  (listEstudiosMicrobiologia as jest.Mock).mockResolvedValue([]);
});

it('cabecera de ficha: nombre, DNI, alergias y Editar datos visibles sin gradiente', async () => {
  const user = { id: 1, rol: 'MEDICO', is_staff: false, is_superuser: false } as User;
  (useData as jest.Mock).mockReturnValue({
    currentUser: user,
    pacientes: [
      { id: 12, nombre: 'Prueba', apellido: 'Ficha', dni: '30111222', fecha_nacimiento: '1990-01-01', alergias: 'Penicilina' },
    ],
    loading: { pacientes: false },
    archivosMedicos: [],
    loadPacientes: jest.fn(),
    loadArchivosMedicos: jest.fn(),
  });
  render(
    <MemoryRouter initialEntries={['/paciente/12']}>
      <Routes>
        <Route path="/paciente/:id" element={<PatientDashboard />} />
      </Routes>
    </MemoryRouter>
  );
  const header = await screen.findByTestId('paciente-360-header');
  expect(screen.getByRole('heading', { level: 1, name: 'Prueba Ficha' })).toBeInTheDocument();
  expect(header).toHaveTextContent('DNI 30111222');
  expect(header).toHaveTextContent('Alergias: Penicilina');
  expect(screen.getByRole('button', { name: 'Editar datos' })).toBeInTheDocument();
  expect(getComputedStyle(header).backgroundImage || '').not.toMatch(/gradient/);
});

it('columna de resumen: tarjetas con altura natural (no se estiran al alto de la fila)', async () => {
  const user = { id: 1, rol: 'MEDICO', is_staff: false, is_superuser: false } as User;
  (useData as jest.Mock).mockReturnValue({
    currentUser: user,
    pacientes: [{ id: 12, nombre: 'Prueba', apellido: 'Altura' }],
    loading: { pacientes: false },
    archivosMedicos: [],
    loadPacientes: jest.fn(),
    loadArchivosMedicos: jest.fn(),
  });
  render(
    <MemoryRouter initialEntries={['/paciente/12']}>
      <Routes>
        <Route path="/paciente/:id" element={<PatientDashboard />} />
      </Routes>
    </MemoryRouter>
  );
  const columna = await screen.findByTestId('paciente-360-columna-resumen');
  // Se conservan las tarjetas de la columna, también con pocos datos.
  ['Últimos signos vitales', 'Últimas atenciones / consultas', 'Archivos médicos', 'Análisis de laboratorio', 'Datos demográficos'].forEach(
    (titulo) => expect(columna).toHaveTextContent(titulo)
  );
  // jsdom no calcula layout: se verifica la regla emitida. La columna no fija altura y sus
  // hijos directos reciben height:auto con especificidad doble (gana al height:100% de
  // SectionCard/InfoCard, que siguen intactos para otros usos).
  const cssClass = Array.from(columna.classList).find((c) => /^css-/.test(c))!;
  const css = Array.from(document.styleSheets)
    .flatMap((sheet) => Array.from(sheet.cssRules).map((r) => r.cssText))
    .join('\n');
  const escaped = cssClass.replace(/[-]/g, '\\-');
  expect(css).toMatch(new RegExp(`\\.${escaped}\\.${escaped}\\s*>\\s*\\*\\s*\\{[^}]*height:\\s*auto`));
  const propias = css.match(new RegExp(`\\.${escaped}\\s*\\{[^}]*\\}`, 'g')) || [];
  propias.forEach((regla) => expect(regla).not.toMatch(/(^|[{;])\s*height:/));
});

it.each(['LABORATORIO', 'BIOQUIMICO'])(
  'abre el histórico importado desde la ficha como %s',
  async (rol) => {
    const user = { id: 1, rol, is_staff: false, is_superuser: false } as User;
    (useData as jest.Mock).mockReturnValue({
      currentUser: user,
      pacientes: [{ id: 12, nombre: 'Prueba', apellido: 'Historial' }],
      loading: { pacientes: false },
      archivosMedicos: [],
      loadPacientes: jest.fn(),
      loadArchivosMedicos: jest.fn(),
    });
    (listSolicitudesExamen as jest.Mock).mockResolvedValue([
      { id: 42, numero: 'LW-2022-00001', estado: 'FINALIZADO' },
    ]);
    render(
      <MemoryRouter initialEntries={['/paciente/12']}>
        <Routes>
          <Route path="/paciente/:id" element={<PatientDashboard />} />
        </Routes>
      </MemoryRouter>
    );
    fireEvent.click(await screen.findByText('LW-2022-00001 · Finalizado'));
    expect(mockNavigate).toHaveBeenCalledWith(
      '/laboratorio/ordenes/42',
      expect.anything()
    );

    const event = mapTimelineEvent(
      {
        id: 'lab42',
        type: 'laboratorio',
        title: 'Importado',
        date: '2022-06-30',
        navigate_to: '/solicitudes/42',
      } as PacienteTimelineEvent,
      mockNavigate,
      12,
      user
    );
    event?.onClick?.();
    expect(mockNavigate).toHaveBeenLastCalledWith(
      '/laboratorio/ordenes/42',
      expect.anything()
    );
  }
);
