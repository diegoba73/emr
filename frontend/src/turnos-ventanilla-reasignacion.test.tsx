/**
 * M08c — Enlace de reasignación de un estudio (`/turnos?agendarEstudio=&agendarSesion=`):
 * se valida contra la orden RECARGADA (sesión real con `reasignable_tras_no_asistencia`),
 * lo cargado queda atado a la cuenta y al enlace (sin arrastre al cambiar), los enlaces
 * inválidos u obsoletos limpian ambos parámetros y no se puede asociar otra orden/sesión con
 * el panel abierto. Todas las solicitudes están simuladas.
 */
import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation, useNavigate, type NavigateFunction } from 'react-router-dom';
import {
  AVISO_ENLACE_ESTUDIO_INVALIDO,
  AVISO_ENLACE_REASIGNACION_VENCIDO,
  idDeParametro,
  useEnlaceAgendarEstudio,
} from './utils/agendarEstudioNavigation';
import Turnos from './pages/Turnos';
import { getEstudioComplementario } from './services/estudiosComplementariosApi';
import type { EstudioComplementario, SesionTurnoEstudio } from './types/estudios';

const mockData = {
  turnos: [],
  medicos: [],
  loading: {
    turnos: false,
    pacientes: false,
    medicos: false,
    especialidades: false,
    centrosFisicos: false,
    tiposAtencion: false,
  },
  currentUser: { id: 1, rol: 'SECRETARIA', is_staff: true } as Record<string, unknown>,
  refreshTurnos: jest.fn(),
};

jest.mock('./contexts/DataContext', () => ({
  useData: () => mockData,
}));

jest.mock('./services/estudiosComplementariosApi', () => ({
  __esModule: true,
  getEstudioComplementario: jest.fn(),
}));

jest.mock('./hooks/useLiveRefresh', () => ({
  __esModule: true,
  useLiveRefresh: jest.fn(),
  notifyTurnosChanged: jest.fn(),
}));

jest.mock('./services/apiService', () => ({
  __esModule: true,
  getTurnosRevision: jest.fn(),
}));

jest.mock('./services/api', () => ({
  apiService: { buscarMedicos: jest.fn().mockResolvedValue([]) },
}));

jest.mock('./modules/atenciones/components/AtencionDetailDrawer', () => ({
  __esModule: true,
  default: () => null,
}));

// Panel del turno: solo expone qué orden/sesión recibiría al confirmar.
jest.mock('./components/TurnoDrawer', () => ({
  __esModule: true,
  default: (props: {
    open: boolean;
    initialEstudio?: { id: number } | null;
    reasignacionSesion?: { sesion_id: number } | null;
  }) =>
    props.open ? (
      <div data-testid="panel-turno">
        {`${props.initialEstudio?.id ?? 'sin-orden'}|${props.reasignacionSesion?.sesion_id ?? 'sin-sesion'}`}
      </div>
    ) : null,
}));

jest.mock('react-big-calendar', () => ({
  ...jest.requireActual('react-big-calendar'),
  Calendar: (props: { onSelectSlot?: (s: unknown) => void }) => (
    <button
      type="button"
      onClick={() =>
        props.onSelectSlot?.({
          start: new Date(2026, 11, 22, 10, 0),
          end: new Date(2026, 11, 22, 10, 20),
          action: 'select',
        })
      }
    >
      Franja mock
    </button>
  ),
}));

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const sesion = (over: Partial<SesionTurnoEstudio>): SesionTurnoEstudio => ({
  sesion_id: 11,
  numero_sesion: 1,
  estado_sesion: 'PENDIENTE',
  reasignable_tras_no_asistencia: false,
  ...over,
});

/** Orden con dos sesiones: el turno espejo es el de la sesión 2 (vigente). */
const orden = (id: number, sesiones: SesionTurnoEstudio[]): EstudioComplementario =>
  ({
    id,
    paciente_id: 3,
    estado: 'CONFIRMADO',
    tipo_actividad: 'ESTUDIO',
    tipo_estudio: 5,
    turno_id: 902,
    turno_estado: 'CONFIRMADO',
    sesiones_turno: sesiones,
  }) as EstudioComplementario;

const ordenReasignable = (id = 5, sesionId = 11) =>
  orden(id, [
    sesion({
      sesion_id: sesionId,
      numero_sesion: 1,
      turno_id: 901,
      turno_estado: 'CANCELADO',
      turno_origen: 'TELEFONO',
      turno_modalidad_cobertura: 'PARTICULAR',
      reasignable_tras_no_asistencia: true,
    }),
    sesion({ sesion_id: sesionId + 1, numero_sesion: 2, turno_id: 902, turno_estado: 'CONFIRMADO' }),
  ]);

// ------------------------------------------------------------------ hook

const navRef: { current: NavigateFunction | null } = { current: null };

const HarnessEnlace: React.FC<{
  usuarioKey: string;
  puedeAgendar: boolean;
  cargar: (id: number) => Promise<EstudioComplementario>;
}> = (props) => {
  const r = useEnlaceAgendarEstudio(props);
  const loc = useLocation();
  navRef.current = useNavigate();
  return (
    <div>
      <output data-testid="orden">{r.estudio ? String(r.estudio.id) : 'ninguna'}</output>
      <output data-testid="sesion">{r.reasignacion ? String(r.reasignacion.sesion_id) : 'ninguna'}</output>
      <output data-testid="cargando">{r.cargando ? 'si' : 'no'}</output>
      <output data-testid="aviso">{r.aviso || ''}</output>
      <output data-testid="url">{loc.search}</output>
      <button type="button" onClick={r.limpiar}>
        Cancelar enlace
      </button>
    </div>
  );
};

function renderHarness(
  url: string,
  props: Partial<React.ComponentProps<typeof HarnessEnlace>> & {
    cargar: (id: number) => Promise<EstudioComplementario>;
  }
) {
  const all = { usuarioKey: '1|SECRETARIA', puedeAgendar: true, ...props };
  const utils = render(
    <MemoryRouter initialEntries={[url]}>
      <HarnessEnlace {...all} />
    </MemoryRouter>
  );
  return {
    ...utils,
    rerenderCon: (over: Partial<React.ComponentProps<typeof HarnessEnlace>>) =>
      utils.rerender(
        <MemoryRouter initialEntries={[url]}>
          <HarnessEnlace {...all} {...over} />
        </MemoryRouter>
      ),
  };
}

const texto = (id: string) => screen.getByTestId(id).textContent;

describe('idDeParametro', () => {
  it('solo acepta enteros positivos estrictos', () => {
    expect(idDeParametro('12')).toBe(12);
    for (const v of [null, '', '0', '-1', '1.5', '12abc', 'abc', ' 3']) {
      expect(idDeParametro(v)).toBeNull();
    }
  });
});

describe('useEnlaceAgendarEstudio — M08c', () => {
  it('sesión real reasignable según la orden recargada: expone orden + sesion_id + canal/cobertura', async () => {
    const cargar = jest.fn().mockResolvedValue(ordenReasignable());
    renderHarness('/turnos?agendarEstudio=5&agendarSesion=11', { cargar });
    await waitFor(() => expect(texto('sesion')).toBe('11'));
    expect(texto('orden')).toBe('5');
    expect(cargar).toHaveBeenCalledWith(5);
  });

  it('dos sesiones con espejo de la otra: un enlace a la sesión del espejo (no reasignable) se descarta', async () => {
    const cargar = jest.fn().mockResolvedValue(ordenReasignable());
    renderHarness('/turnos?agendarEstudio=5&agendarSesion=12', { cargar });
    await waitFor(() => expect(texto('aviso')).toBe(AVISO_ENLACE_REASIGNACION_VENCIDO));
    expect(texto('orden')).toBe('ninguna');
    expect(texto('sesion')).toBe('ninguna');
    expect(texto('url')).toBe('');
  });

  it('segundo aviso / ya reasignada: la orden recargada no la marca → enlace obsoleto', async () => {
    const cargar = jest.fn().mockResolvedValue(
      orden(5, [sesion({ sesion_id: 11, turno_estado: 'RESERVADO', reasignable_tras_no_asistencia: false })])
    );
    renderHarness('/turnos?agendarEstudio=5&agendarSesion=11', { cargar });
    await waitFor(() => expect(texto('aviso')).toBe(AVISO_ENLACE_REASIGNACION_VENCIDO));
    expect(texto('orden')).toBe('ninguna');
    expect(texto('url')).toBe('');
  });

  it.each([
    ['/turnos?agendarEstudio=abc&agendarSesion=11', AVISO_ENLACE_ESTUDIO_INVALIDO],
    ['/turnos?agendarEstudio=5&agendarSesion=x', AVISO_ENLACE_REASIGNACION_VENCIDO],
    ['/turnos?agendarEstudio=0', AVISO_ENLACE_ESTUDIO_INVALIDO],
  ])('enlace inválido %s: limpia ambos parámetros sin pedir la orden', async (url, aviso) => {
    const cargar = jest.fn();
    renderHarness(url, { cargar });
    await waitFor(() => expect(texto('url')).toBe(''));
    expect(texto('aviso')).toBe(aviso);
    expect(cargar).not.toHaveBeenCalled();
  });

  it('sesión sin orden: limpia el parámetro huérfano', async () => {
    const cargar = jest.fn();
    renderHarness('/turnos?agendarSesion=11&vista=semana', { cargar });
    await waitFor(() => expect(texto('url')).toBe('?vista=semana'));
    expect(cargar).not.toHaveBeenCalled();
  });

  it('error al recargar (403/404): descarta con mensaje seguro, sin detalles técnicos', async () => {
    const cargar = jest.fn().mockRejectedValue({ response: { status: 403, data: { detail: 'Traceback X' } } });
    renderHarness('/turnos?agendarEstudio=5&agendarSesion=11', { cargar });
    await waitFor(() => expect(texto('aviso')).toBe(AVISO_ENLACE_ESTUDIO_INVALIDO));
    expect(texto('url')).toBe('');
    expect(document.body.textContent).not.toMatch(/Traceback/);
  });

  it('cambio de enlace A→B: invalida A en el mismo render y descarta la respuesta vieja de A', async () => {
    const a = deferred<EstudioComplementario>();
    const b = deferred<EstudioComplementario>();
    const cargar = jest.fn((id: number) => (id === 5 ? a.promise : b.promise));
    renderHarness('/turnos?agendarEstudio=5&agendarSesion=11', { cargar });
    await act(async () => {
      a.resolve(ordenReasignable(5, 11));
    });
    expect(texto('sesion')).toBe('11');

    act(() => {
      navRef.current!('/turnos?agendarEstudio=6&agendarSesion=21');
    });
    // Mientras recarga B no queda expuesta la orden ni la sesión de A.
    expect(texto('orden')).toBe('ninguna');
    expect(texto('sesion')).toBe('ninguna');
    expect(texto('cargando')).toBe('si');
    await act(async () => {
      b.resolve(ordenReasignable(6, 21));
    });
    expect(texto('orden')).toBe('6');
    expect(texto('sesion')).toBe('21');
  });

  it('respuesta vieja que llega tarde (A pendiente, luego B): gana B', async () => {
    const a = deferred<EstudioComplementario>();
    const cargar = jest.fn((id: number) =>
      id === 5 ? a.promise : Promise.resolve(ordenReasignable(6, 21))
    );
    renderHarness('/turnos?agendarEstudio=5&agendarSesion=11', { cargar });
    act(() => {
      navRef.current!('/turnos?agendarEstudio=6&agendarSesion=21');
    });
    await waitFor(() => expect(texto('sesion')).toBe('21'));
    await act(async () => {
      a.resolve(ordenReasignable(5, 11));
    });
    expect(texto('orden')).toBe('6');
    expect(texto('sesion')).toBe('21');
  });

  it('cambio a un enlace inválido con orden cargada: la invalida y limpia ambos parámetros', async () => {
    const cargar = jest.fn().mockResolvedValue(ordenReasignable());
    renderHarness('/turnos?agendarEstudio=5&agendarSesion=11', { cargar });
    await waitFor(() => expect(texto('sesion')).toBe('11'));
    act(() => {
      navRef.current!('/turnos?agendarEstudio=5&agendarSesion=nope');
    });
    expect(texto('orden')).toBe('ninguna');
    await waitFor(() => expect(texto('url')).toBe(''));
    expect(texto('aviso')).toBe(AVISO_ENLACE_REASIGNACION_VENCIDO);
  });

  it('cambio de cuenta: no arrastra la orden; recarga para la nueva y descarta la respuesta vieja', async () => {
    const vieja = deferred<EstudioComplementario>();
    const cargar = jest
      .fn()
      .mockReturnValueOnce(vieja.promise)
      .mockResolvedValue(
        orden(5, [sesion({ sesion_id: 11, reasignable_tras_no_asistencia: false })])
      );
    const { rerenderCon } = renderHarness('/turnos?agendarEstudio=5&agendarSesion=11', { cargar });
    rerenderCon({ usuarioKey: '2|SECRETARIA' });
    await act(async () => {
      vieja.resolve(ordenReasignable());
    });
    // La respuesta pedida por la cuenta anterior no habilita la sesión para la nueva.
    await waitFor(() => expect(texto('aviso')).toBe(AVISO_ENLACE_REASIGNACION_VENCIDO));
    expect(texto('sesion')).toBe('ninguna');
    expect(cargar).toHaveBeenCalledTimes(2);
  });

  it('cuenta sin permiso para agendar estudios: no carga y limpia el enlace', async () => {
    const cargar = jest.fn();
    renderHarness('/turnos?agendarEstudio=5&agendarSesion=11', { cargar, puedeAgendar: false });
    await waitFor(() => expect(texto('url')).toBe(''));
    expect(cargar).not.toHaveBeenCalled();
    expect(texto('orden')).toBe('ninguna');
  });

  it('baja de permiso con la orden cargada: deja de exponerla en el mismo render', async () => {
    const cargar = jest.fn().mockResolvedValue(ordenReasignable());
    const { rerenderCon } = renderHarness('/turnos?agendarEstudio=5&agendarSesion=11', { cargar });
    await waitFor(() => expect(texto('sesion')).toBe('11'));
    rerenderCon({ puedeAgendar: false });
    expect(texto('orden')).toBe('ninguna');
    expect(texto('sesion')).toBe('ninguna');
  });

  it('sin usuario todavía: no decide ni borra el enlace', () => {
    const cargar = jest.fn();
    renderHarness('/turnos?agendarEstudio=5&agendarSesion=11', { cargar, usuarioKey: '' });
    expect(cargar).not.toHaveBeenCalled();
    expect(texto('url')).toBe('?agendarEstudio=5&agendarSesion=11');
  });

  it('Cancelar limpia ambos parámetros y la orden', async () => {
    const cargar = jest.fn().mockResolvedValue(ordenReasignable());
    renderHarness('/turnos?agendarEstudio=5&agendarSesion=11', { cargar });
    await waitFor(() => expect(texto('sesion')).toBe('11'));
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar enlace' }));
    expect(texto('orden')).toBe('ninguna');
    expect(texto('url')).toBe('');
  });
});

// ------------------------------------------------------------------ página Turnos

const NavegadorPagina: React.FC = () => {
  navRef.current = useNavigate();
  return null;
};

function renderTurnos(url: string) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <NavegadorPagina />
      <Routes>
        <Route path="/turnos" element={<Turnos />} />
      </Routes>
    </MemoryRouter>
  );
}

describe('Turnos — M08c panel abierto y cambio de enlace', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockData.currentUser = { id: 1, rol: 'SECRETARIA', is_staff: true };
  });

  it('pasa la sesión real al panel y, si cambia el enlace con el panel abierto, lo cierra sin asociar la otra sesión', async () => {
    const b = deferred<EstudioComplementario>();
    (getEstudioComplementario as jest.Mock).mockImplementation((id: number) =>
      id === 5 ? Promise.resolve(ordenReasignable(5, 11)) : b.promise
    );
    renderTurnos('/turnos?agendarEstudio=5&agendarSesion=11');
    expect(await screen.findByText('Reasignar turno de estudio:')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Franja mock' }));
    expect(screen.getByTestId('panel-turno')).toHaveTextContent('5|11');

    act(() => {
      navRef.current!('/turnos?agendarEstudio=6&agendarSesion=21');
    });
    // Ni un render con el panel abierto para otra orden/sesión.
    expect(screen.queryByTestId('panel-turno')).toBeNull();
    await act(async () => {
      b.resolve(ordenReasignable(6, 21));
    });
    expect(screen.queryByTestId('panel-turno')).toBeNull();
    // Recién al elegir otra franja se abre, ya con la orden y sesión nuevas.
    fireEvent.click(screen.getByRole('button', { name: 'Franja mock' }));
    expect(screen.getByTestId('panel-turno')).toHaveTextContent('6|21');
  });

  it('enlace inválido con el panel abierto: lo cierra, avisa y limpia el enlace', async () => {
    (getEstudioComplementario as jest.Mock).mockResolvedValue(ordenReasignable(5, 11));
    renderTurnos('/turnos?agendarEstudio=5&agendarSesion=11');
    await screen.findByText('Reasignar turno de estudio:');
    fireEvent.click(screen.getByRole('button', { name: 'Franja mock' }));
    expect(screen.getByTestId('panel-turno')).toHaveTextContent('5|11');
    act(() => {
      navRef.current!('/turnos?agendarEstudio=xyz&agendarSesion=11');
    });
    expect(screen.queryByTestId('panel-turno')).toBeNull();
    expect(await screen.findByText(AVISO_ENLACE_ESTUDIO_INVALIDO)).toBeInTheDocument();
    expect(screen.queryByText('Reasignar turno de estudio:')).toBeNull();
  });
});
