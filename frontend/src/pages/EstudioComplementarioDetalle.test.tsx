/**
 * M08c — Reasignación de una sesión REAL tras «No asistiré» desde el detalle del estudio.
 * La fuente es `sesiones_turno[].reasignable_tras_no_asistencia` (no el turno espejo,
 * `numero_sesion` ni el estado general). Solicitudes simuladas.
 */
import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import EstudioComplementarioDetalle from './EstudioComplementarioDetalle';
import {
  getEstudioComplementario,
  listArchivosEstudio,
  listInformesEstudio,
} from '../services/estudiosComplementariosApi';
import type { EstudioComplementario } from '../types/estudios';

const mockState: { user: Record<string, unknown> } = {
  user: { id: 1, rol: 'SECRETARIA', is_staff: true },
};

jest.mock('../contexts/DataContext', () => ({
  useData: () => ({
    currentUser: mockState.user,
    pacientes: [],
    loadPacientes: jest.fn(),
    medicos: [],
    loadMedicos: jest.fn(),
  }),
}));

jest.mock('../services/estudiosComplementariosApi', () => {
  const fn = () => jest.fn();
  return {
    __esModule: true,
    getEstudioComplementario: jest.fn(),
    listArchivosEstudio: jest.fn(),
    listInformesEstudio: jest.fn(),
    agregarArchivoEstudio: fn(),
    anularEstudio: fn(),
    reprogramarTurnoEstudio: fn(),
    crearInformeEstudio: fn(),
    downloadArchivoEstudio: fn(),
    downloadInformeEstudioPdf: fn(),
    emitirInformeEstudio: fn(),
    enviarInformeEstudio: fn(),
    entregarEstudio: fn(),
    marcarRealizadoEstudio: fn(),
    cerrarCirugiaEstudio: fn(),
    quitarArchivoEstudio: fn(),
    rectificarInformeEstudio: fn(),
    sugerirInformeEstudio: fn(),
    subirArchivoEstudio: fn(),
    triggerBlobDownload: fn(),
    validarInformeEstudio: fn(),
  };
});

jest.mock('../services/apiService', () => ({
  __esModule: true,
  getArchivosPorPaciente: jest.fn().mockResolvedValue([]),
}));

jest.mock('../utils/recursosEstudio', () => ({
  __esModule: true,
  listRecursosEstudioAgenda: jest.fn().mockResolvedValue([]),
}));

jest.mock('../components/archivos/ArchivoMedicoPreviewDialog', () => ({
  __esModule: true,
  default: () => null,
}));

const Destino: React.FC = () => {
  const loc = useLocation();
  return <div data-testid="destino">{`${loc.pathname}${loc.search}`}</div>;
};

function renderDetalle() {
  return render(
    <MemoryRouter initialEntries={['/estudios-complementarios/5']}>
      <Routes>
        <Route path="/estudios-complementarios/:id" element={<EstudioComplementarioDetalle />} />
        <Route path="/turnos" element={<Destino />} />
      </Routes>
    </MemoryRouter>
  );
}

const base: EstudioComplementario = {
  id: 5,
  paciente_id: 3,
  estado: 'CONFIRMADO',
  tipo_actividad: 'ESTUDIO',
  origen: 'EXTERNO',
  // Turno espejo = sesión 2 (vigente). La sesión 1 es la que el paciente rechazó.
  turno_id: 902,
  turno_estado: 'CONFIRMADO',
  turno_origen: 'TELEFONO',
  turno_modalidad_cobertura: 'PARTICULAR',
} as EstudioComplementario;

describe('EstudioComplementarioDetalle — M08c reasignación tras «No asistiré»', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockState.user = { id: 1, rol: 'SECRETARIA', is_staff: true };
    (listArchivosEstudio as jest.Mock).mockResolvedValue([]);
    (listInformesEstudio as jest.Mock).mockResolvedValue([]);
  });

  it('dos sesiones con espejo de la otra: ofrece reasignar solo la sesión real marcada y pasa su sesion_id', async () => {
    (getEstudioComplementario as jest.Mock).mockResolvedValue({
      ...base,
      sesiones_turno: [
        {
          sesion_id: 11,
          numero_sesion: 1,
          estado_sesion: 'PENDIENTE',
          turno_id: 901,
          turno_estado: 'CANCELADO',
          turno_origen: 'PRESENCIAL',
          turno_modalidad_cobertura: 'OBRA_SOCIAL',
          reasignable_tras_no_asistencia: true,
        },
        {
          sesion_id: 12,
          numero_sesion: 2,
          estado_sesion: 'PENDIENTE',
          turno_id: 902,
          turno_estado: 'CONFIRMADO',
          turno_origen: 'TELEFONO',
          turno_modalidad_cobertura: 'PARTICULAR',
          reasignable_tras_no_asistencia: false,
        },
      ],
    });
    renderDetalle();
    const boton = await screen.findByRole('button', {
      name: /Reasignar turno de la sesión 1 \(avisó que no asistirá\)/,
    });
    expect(screen.queryByRole('button', { name: /sesión 2/ })).toBeNull();
    // Estado clínico ≠ SOLICITADO: no aparece «Asignar turno» genérico.
    expect(screen.queryByRole('button', { name: 'Asignar turno' })).toBeNull();
    // Canal/cobertura del turno distintos del origen clínico del estudio.
    // Párrafo completo (texto repartido en <strong> y nodos de texto), por contenido accesible.
    expect(
      screen.getByText(
        (_contenido, el) =>
          el?.tagName.toLowerCase() === 'p' &&
          (el.textContent || '').replace(/\s+/g, ' ').trim() ===
            'Canal del turno: Teléfono · Cobertura del turno: Particular'
      )
    ).toBeInTheDocument();
    fireEvent.click(boton);
    expect(await screen.findByTestId('destino')).toHaveTextContent(
      '/turnos?agendarEstudio=5&agendarSesion=11'
    );
  });

  it('sin sesión reasignable (p. ej. ya reasignada o segundo aviso pendiente) no ofrece reasignar', async () => {
    (getEstudioComplementario as jest.Mock).mockResolvedValue({
      ...base,
      sesiones_turno: [
        {
          sesion_id: 11,
          numero_sesion: 1,
          estado_sesion: 'PENDIENTE',
          turno_id: 903,
          turno_estado: 'RESERVADO',
          reasignable_tras_no_asistencia: false,
        },
      ],
    });
    renderDetalle();
    await screen.findByText(/Canal del turno:/);
    expect(screen.queryByRole('button', { name: /Reasignar turno/ })).toBeNull();
  });

  it('cuerpo sin campos privados (rol no autorizado): ni reasignación ni canal del turno', async () => {
    const { turno_origen, turno_modalidad_cobertura, ...publico } = base;
    void turno_origen;
    void turno_modalidad_cobertura;
    (getEstudioComplementario as jest.Mock).mockResolvedValue(publico);
    renderDetalle();
    await screen.findByText(/F\. realización/);
    expect(screen.queryByRole('button', { name: /Reasignar turno/ })).toBeNull();
    expect(screen.queryByText(/Canal del turno:/)).toBeNull();
  });
});
