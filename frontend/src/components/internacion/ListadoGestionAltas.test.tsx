import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import ListadoGestionAltas from './ListadoGestionAltas';
import { getGestionAltas, registrarAltaGestion } from '../../services/internacion';

let mockUser: { rol: string; is_superuser?: boolean; sedes?: string[] } = { rol: 'secretaria' };
jest.mock('../../contexts/DataContext', () => ({ useData: () => ({ currentUser: mockUser }) }));
jest.mock('../../services/internacion', () => ({
  getGestionAltas: jest.fn(),
  registrarAltaGestion: jest.fn(),
  corregirAltaGestion: jest.fn(),
  anularAltaGestion: jest.fn(),
}));

const base = {
  numero_internacion: null, paciente: 1, paciente_dni: '1', obra_social: 'OS Prueba',
  numero_afiliado: null, cama_nombre: 'C1', sector_nombre: 'UCO',
  fecha_ingreso: '2026-01-01T12:00:00-03:00', fecha_alta: null, fecha_alta_gestion: null,
  alta_gestion_observacion: '', alta_gestion_registrada_en: null, registrada_por_nombre: null,
  dias_tramite: null,
};
const filas = [
  { ...base, id: 1, paciente_nombre: 'Uno, Ana', estado_gestion: 'INTERNADO', estado_gestion_display: 'Internado' },
  { ...base, id: 2, paciente_nombre: 'Dos, Eva', estado_gestion: 'EN_TRAMITE', estado_gestion_display: 'En trámite',
    fecha_alta: '2026-01-05T12:00:00-03:00', dias_tramite: 9 },
  { ...base, id: 3, paciente_nombre: 'Tres, Leo', estado_gestion: 'DE_ALTA', estado_gestion_display: 'De alta',
    fecha_alta: '2026-01-05T12:00:00-03:00', fecha_alta_gestion: '2026-02-01', dias_tramite: 27 },
];

beforeEach(() => {
  mockUser = { rol: 'secretaria' };
  (getGestionAltas as jest.Mock).mockResolvedValue({
    results: filas, count: 3, next: null, previous: null,
    resumen: { INTERNADO: 1, EN_TRAMITE: 1, DE_ALTA: 1, ANTERIOR: 4 },
  });
  (registrarAltaGestion as jest.Mock).mockResolvedValue(undefined);
});

it('muestra los tres estados y secretaría registra solo el que está en trámite', async () => {
  render(<ListadoGestionAltas />);
  expect(await screen.findByText('Uno, Ana')).toBeInTheDocument();
  expect(screen.getByText('Todos (3)')).toBeInTheDocument();
  expect(screen.getByText('Anteriores al sistema (4)')).toBeInTheDocument();
  expect(screen.getByText('01/02/2026')).toBeInTheDocument();
  expect(screen.queryByText('Corregir')).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'Registrar alta de gestión' }));
  const campo = screen.getByLabelText('Fecha del alta de gestión');
  fireEvent.change(campo, { target: { value: '2026-01-04' } });
  expect(screen.getByRole('button', { name: 'Guardar' })).toBeDisabled();
  fireEvent.change(campo, { target: { value: '2026-01-20' } });
  fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
  await waitFor(() => expect(registrarAltaGestion).toHaveBeenCalledWith(2, {
    fecha_alta_gestion: '2026-01-20', observacion: '',
  }));
});

it('separa UCO de UCE con un encabezado por sector', async () => {
  (getGestionAltas as jest.Mock).mockResolvedValue({
    results: [filas[0], filas[1], { ...filas[2], sector_nombre: 'UCE' }],
    count: 3, next: null, previous: null, resumen: {},
  });
  render(<ListadoGestionAltas />);
  expect(await screen.findAllByText('Unidad Coronaria (UCO)')).toHaveLength(1);
  const uce = screen.getByText('Cuidados Especiales (UCE)');
  const sigue = Node.DOCUMENT_POSITION_FOLLOWING;
  expect(screen.getByText('Dos, Eva').compareDocumentPosition(uce) & sigue).toBeTruthy();
  expect(uce.compareDocumentPosition(screen.getByText('Tres, Leo')) & sigue).toBeTruthy();
});

it('el médico solo lee y el filtro consulta al backend', async () => {
  mockUser = { rol: 'medico' };
  render(<ListadoGestionAltas />);
  await screen.findByText('Dos, Eva');
  expect(screen.queryByRole('button', { name: 'Registrar alta de gestión' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByText('En trámite (1)'));
  await waitFor(() => expect(getGestionAltas).toHaveBeenLastCalledWith(
    expect.objectContaining({ estado: 'EN_TRAMITE', page: 1 }),
  ));
});

it('solo admin puede corregir', async () => {
  mockUser = { rol: 'admin' };
  render(<ListadoGestionAltas />);
  expect(await screen.findByRole('button', { name: 'Corregir' })).toBeInTheDocument();
});

it('un error de carga muestra un mensaje genérico', async () => {
  (getGestionAltas as jest.Mock).mockRejectedValue(new Error('detalle interno'));
  render(<ListadoGestionAltas />);
  expect(await screen.findByText(/No se pudo cargar el listado/)).toBeInTheDocument();
  expect(screen.queryByText(/detalle interno/)).not.toBeInTheDocument();
});
