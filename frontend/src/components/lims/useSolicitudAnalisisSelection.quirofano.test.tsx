import { act, renderHook } from '@testing-library/react';
import { useSolicitudAnalisisSelection } from './SolicitudAnalisisPapelForm';

const catalog = {
  paneles: [
    { id: 1, codigo: 'PAN_EAB_ART' },
    { id: 2, codigo: 'PAN_EAB_Q_ART' },
    { id: 3, codigo: 'PAN_EAB_Q_VEN' },
    { id: 4, codigo: 'PAN_IONO' },
  ],
  examenes: [
    { id: 10, codigo: 'LACT' },
    { id: 11, codigo: 'CA_ION' },
    { id: 12, codigo: 'GLU' },
    { id: 13, codigo: 'HTO' },
  ],
};

function setup() {
  return renderHook(() => useSolicitudAnalisisSelection(catalog));
}

describe('EAB quirófano: destildar saca glucosa y hematocrito', () => {
  it('tildar quirófano y cambiar a arterial solo deja el EAB estándar', () => {
    const { result } = setup();
    act(() => result.current.togglePanel(2));
    expect(Array.from(result.current.selectedExamenesIds).sort()).toEqual([10, 11, 12, 13]);

    act(() => result.current.togglePanel(1));
    act(() => result.current.togglePanel(2));

    expect(Array.from(result.current.selectedPanelesIds).sort()).toEqual([1, 4]);
    // Lactato y Ca iónico quedan; glucosa y hematocrito no.
    expect(Array.from(result.current.selectedExamenesIds).sort()).toEqual([10, 11]);
  });

  it('con otro panel de quirófano tildado no saca nada', () => {
    const { result } = setup();
    act(() => result.current.togglePanel(2));
    act(() => result.current.togglePanel(3));
    act(() => result.current.togglePanel(2));
    expect(result.current.selectedExamenesIds.has(12)).toBe(true);
    expect(result.current.selectedExamenesIds.has(13)).toBe(true);
  });

  it('respeta la glucosa tildada a mano antes del quirófano', () => {
    const { result } = setup();
    act(() => result.current.toggleExamen(12));
    act(() => result.current.togglePanel(2));
    act(() => result.current.togglePanel(2));
    expect(result.current.selectedExamenesIds.has(12)).toBe(true);
    expect(result.current.selectedExamenesIds.has(13)).toBe(false);
  });

  it('gas arterial solo nunca agrega glucosa ni hematocrito', () => {
    const { result } = setup();
    act(() => result.current.togglePanel(1));
    expect(result.current.selectedExamenesIds.has(12)).toBe(false);
    expect(result.current.selectedExamenesIds.has(13)).toBe(false);
    expect(Array.from(result.current.selectedPanelesIds).sort()).toEqual([1, 4]);
  });
});
